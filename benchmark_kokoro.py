"""Explicit CPU tuning and old/new comparison. Does not open the microphone.

Starts an owned Gemma server if needed, runs concurrent load, plays short timing
replays, and saves a machine-specific tuning profile. Never runs automatically.
"""
import json
import math
from pathlib import Path
import statistics
import subprocess
import threading
import time
import urllib.request

from kokoro_backend import KokoroService, PROFILE, PYTHON, ROOT, tuning_key
import launch_gemma as launch
import live_gemma as live
from speech_pipeline import SpeechConfig, SpeechPipeline

TEXTS = ['Hello there.', 'This is a local voice timing check with Kokoro.',
         'Your assistant can now keep the voice model ready between replies. This longer sentence checks how quickly it prepares natural speech while the language model is also working.']


def summary(values):
    values = sorted(values)
    return dict(median=round(statistics.median(values), 4), p95=round(values[math.ceil(.95 * len(values)) - 1], 4))


def wait_ready(service):
    start = time.perf_counter()
    service.start()
    deadline = time.monotonic() + 60
    while not service.ready:
        service.tick()
        if not service.process or time.monotonic() > deadline:
            raise RuntimeError('Kokoro warmup failed: ' + str(list(service.notices)))
        time.sleep(.005)
    return time.perf_counter() - start


def synthesize(service, text, name='bench', speed=1.0):
    path = ROOT / 'media' / (name + '.wav')
    start = time.perf_counter()
    job = service.synthesize(text, path, speed=speed)
    try:
        while not job.poll():
            time.sleep(.002)
        return time.perf_counter() - start
    finally:
        job.close()
        path.unlink(missing_ok=True)


def gemma_samples(url, samples, errors, count=5):
    try:
        for index in range(count):
            payload = dict(prompt='Explain how a bicycle works in clear detail. Include mechanisms and examples. ' + str(index),
                           n_predict=256, ignore_eos=True, temperature=0, seed=42, cache_prompt=False)
            request = urllib.request.Request(url + '/completion', json.dumps(payload).encode(),
                                             {'Content-Type': 'application/json'})
            with urllib.request.urlopen(request, timeout=90) as response:
                result = json.load(response)
            samples.append(result['timings']['predicted_per_second'])
    except Exception as exc:
        errors.append(str(exc))


def playback_trial(service=None, speed=1.0):
    paths = []
    events = []
    start = time.monotonic()
    def path_for(index):
        path = str(ROOT / 'media' / f'kokoro-benchmark-{index}.wav')
        paths.append(path)
        return path
    def remove(items):
        for item in items:
            Path(item).unlink(missing_ok=True)
    def mark(stage, **fields):
        events.append(dict(stage=stage, at=time.monotonic() - start, **fields))
    def legacy(text, path):
        return live.AudioJob([str(PYTHON), str(ROOT / 'kokoro_speak.py'), path], 60, text)
    pipeline = SpeechPipeline(SpeechConfig(),
        (lambda text, path: service.synthesize(text, path, speed=speed)) if service else legacy,
        lambda path: live.AudioJob(['ffplay', '-nodisp', '-autoexit', '-loglevel', 'error', path], 60),
        path_for, remove, mark)
    try:
        pipeline.feed('Hello there. This is a local voice timing check. Your assistant is ready to help.')
        pipeline.finish()
        deadline = time.monotonic() + 120
        while not pipeline.drained:
            pipeline.tick()
            if time.monotonic() > deadline:
                raise RuntimeError('Playback benchmark timed out')
            time.sleep(.005)
        starts = [e['at'] for e in events if e['stage'] == 'playback_start']
        ends = [e['at'] for e in events if e['stage'] == 'playback_end']
        return dict(first_playback_s=round(starts[0], 4),
                    max_gap_s=round(max([max(0, a - b) for a, b in zip(starts[1:], ends)] or [0]), 4),
                    total_s=round(time.monotonic() - start, 4))
    finally:
        pipeline.close()
        remove(paths)


def main():
    supervisor = launch.Supervisor(launch.parse_args(['--no-overlay', '--no-tts']))
    supervisor.launch_assistant = lambda: setattr(supervisor, 'phase', 'Verified ready')
    report = dict(runs_per_text=5, warmups_per_configuration=1, candidates={},
                  note='Playback timestamps measure process launch, not acoustic onset; p95 uses a small sample.')
    service = None
    try:
        supervisor.start()
        deadline = time.monotonic() + 180
        while supervisor.phase == 'Loading' and time.monotonic() < deadline:
            supervisor.tick()
            time.sleep(.1)
        if supervisor.phase != 'Verified ready':
            raise RuntimeError(supervisor.notice)
        samples, errors = [], []
        gemma_samples(supervisor.url, samples, errors)
        if errors:
            raise RuntimeError(errors[0])
        report['gemma_baseline_tokens_s'] = statistics.median(samples)
        print('Gemma baseline: ' + str(round(report['gemma_baseline_tokens_s'], 2)), flush=True)
        legacy_rows = []
        for text in TEXTS:
            rows = []
            for iteration in range(6):
                path = ROOT / 'media/kokoro-legacy-bench.wav'
                start = time.perf_counter()
                subprocess.run([str(PYTHON), str(ROOT / 'kokoro_speak.py'), str(path)],
                    input=text.encode(), check=True, capture_output=True, timeout=60)
                elapsed = time.perf_counter() - start
                path.unlink(missing_ok=True)
                if iteration:
                    rows.append(elapsed)
            legacy_rows.extend(rows)
        report['legacy_per_phrase_s'] = summary(legacy_rows)
        import os
        candidates = [0] + [n for n in (1, 2, 4, 8) if n <= (os.cpu_count() or 1)]
        for threads in candidates:
            service = KokoroService(threads)
            cold = wait_ready(service)
            warm = []
            for iteration in range(5):
                for text in TEXTS:
                    warm.append(synthesize(service, text))
            samples, errors = [], []
            runner = threading.Thread(target=gemma_samples, args=(supervisor.url, samples, errors), daemon=True)
            runner.start()
            concurrent = []
            iteration = 0
            deadline = time.monotonic() + 180
            while runner.is_alive() or iteration < 5:
                for text in TEXTS:
                    concurrent.append(synthesize(service, text))
                iteration += 1
                if time.monotonic() > deadline:
                    raise RuntimeError('Concurrent benchmark timed out')
            runner.join()
            if errors:
                raise RuntimeError(errors[0])
            throughput = statistics.median(samples)
            result = dict(startup_to_warm_s=round(cold, 4), warm_s=summary(warm),
                          concurrent_s=summary(concurrent), gemma_tokens_s=round(throughput, 3),
                          eligible=throughput >= .9 * report['gemma_baseline_tokens_s'])
            report['candidates'][str(threads)] = result
            print(json.dumps(dict(threads=threads, **result)), flush=True)
            service.close()
            service = None
        eligible = [int(n) for n, r in report['candidates'].items() if r['eligible']]
        winner = min(eligible, key=lambda n: report['candidates'][str(n)]['concurrent_s']['median']) if eligible else 0
        PROFILE.write_text(json.dumps(dict(key=tuning_key(), threads=winner), indent=2), encoding='utf-8')
        report['selected_threads'] = winner
        print('Playing old/new timing replays', flush=True)
        report['legacy_playback_1x'] = playback_trial()
        service = KokoroService(winner)
        report['selected_cold_start_s'] = round(wait_ready(service), 4)
        report['persistent_playback_1x'] = playback_trial(service)
        report['persistent_playback_1_1x'] = playback_trial(service, 1.1)
        destination = ROOT / '.verification/kokoro-benchmark.json'
        destination.parent.mkdir(exist_ok=True)
        destination.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report), flush=True)
    finally:
        if service:
            service.close()
        supervisor.close()


if __name__ == '__main__':
    main()
