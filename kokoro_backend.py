"""Persistent CPU speech service with cancellable file-backed jobs."""
from collections import deque
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import uuid
import zipfile

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / '.venv-kokoro/Scripts/python.exe'
MODEL = ROOT / 'voices/kokoro-v1.0.onnx'
VOICES = ROOT / 'voices/voices-v1.0.bin'
PROFILE = ROOT / '.kokoro-tuning.json'
PREVIEW_TEXT = 'Hello! I am your local assistant. This is how I sound when reading your replies.'
SPEEDS = tuple(round(.8 + .05 * n, 2) for n in range(11))


def english_voices():
    try:
        with zipfile.ZipFile(VOICES) as archive:
            names = [Path(name).stem for name in archive.namelist()
                     if name[:3] in ('af_', 'am_', 'bf_', 'bm_') and name.endswith('.npy')]
    except (OSError, zipfile.BadZipFile):
        names = ['af_heart']
    return sorted(set(names), key=lambda name: (name != 'af_heart', name))


def voice_label(voice):
    region = 'American' if voice.startswith('a') else 'British'
    gender = 'female' if voice[1:2] == 'f' else 'male'
    return f'{voice[3:].title()} · {region} {gender}'


def validate_voice(voice, speed):
    if voice not in english_voices():
        raise ValueError('Kokoro voice unavailable. Choose an installed English voice, such as Heart.')
    if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not any(abs(speed - v) < .00001 for v in SPEEDS):
        raise ValueError('Choose a speaking speed from 0.8 to 1.3 in steps of 0.05.')


def tuning_key():
    packages = PYTHON.parent.parent / 'Lib/site-packages'
    version = next((d.version for d in importlib.metadata.distributions(path=[str(packages)])
                    if d.metadata['Name'] == 'onnxruntime'), 'unknown')
    stat = MODEL.stat()
    identity = [os.environ.get('PROCESSOR_IDENTIFIER', ''), os.cpu_count(), version,
                str(MODEL), stat.st_size, stat.st_mtime_ns, 'cached-phonemizer-v1']
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def tuned_threads():
    try:
        profile = json.loads(PROFILE.read_text(encoding='utf-8'))
        threads = profile['threads']
        if profile['key'] == tuning_key() and type(threads) is int and 0 <= threads <= (os.cpu_count() or 1):
            return threads
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return 0


class KokoroJob:
    def __init__(self, service, text, path, voice, speed):
        self.service = service
        self.id = uuid.uuid4().hex
        self.path = Path(path)
        self.scratch = self.path.parent / ('.kokoro-' + self.id + '.wav')
        self.deadline = time.monotonic() + 60
        self.done = self.closed = False
        self.error = None
        self.seconds = None
        service.jobs[self.id] = self
        try:
            service.process.stdin.write((json.dumps(dict(id=self.id, text=text,
                path=str(self.scratch), voice=voice, speed=speed)) + '\n').encode('utf-8'))
            service.process.stdin.flush()
        except Exception:
            service.jobs.pop(self.id, None)
            raise

    def poll(self):
        self.service.tick()
        if self.error:
            raise RuntimeError(self.error)
        return self.done

    def close(self):
        self.closed = True
        # The worker may still be writing. Its completion event owns cleanup.
        if self.id not in self.service.jobs:
            self.scratch.unlink(missing_ok=True)


class KokoroService:
    def __init__(self, threads=None):
        self.threads = tuned_threads() if threads is None else threads
        self.process = None
        self.jobs = {}
        self.events = queue.Queue()
        self.notices = deque()
        self.errors = deque(maxlen=12)
        self.ready = False
        self.recovery_budget = 1

    def start(self):
        if self.process is not None:
            return
        self.ready = False
        self.events = queue.Queue()
        self.errors = deque(maxlen=12)
        self.process = subprocess.Popen([str(PYTHON), '-u', str(ROOT / 'kokoro_worker.py'), str(self.threads)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.start_deadline = time.monotonic() + 60
        events, errors = self.events, self.errors
        def read_output(stream):
            try:
                for line in stream:
                    try:
                        events.put(json.loads(line))
                    except (ValueError, UnicodeError):
                        pass
            finally:
                stream.close()
        def read_errors(stream):
            try:
                for line in stream:
                    errors.append(line.decode('utf-8', errors='replace').strip())
            finally:
                stream.close()
        threading.Thread(target=read_output, args=(self.process.stdout,), daemon=True).start()
        threading.Thread(target=read_errors, args=(self.process.stderr,), daemon=True).start()
        self.notices.append(dict(state='warming', detail='Preparing Kokoro'))

    def synthesize(self, text, path, voice='af_heart', speed=1.1):
        validate_voice(voice, speed)
        self.tick()
        self.start()
        return KokoroJob(self, text, path, voice, speed)

    def tick(self):
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            if event.get('event') == 'ready':
                self.ready = True
                self.recovery_budget = 1
                self.notices.append(dict(state='ready', detail='Kokoro ready'))
            elif event.get('event') == 'fatal':
                self._fail(event.get('error', 'Kokoro could not start'))
                return
            else:
                job = self.jobs.pop(event.get('id'), None)
                if job:
                    if not job.closed and not event.get('error'):
                        try:
                            os.replace(job.scratch, job.path)
                            job.seconds = event.get('seconds')
                            job.done = True
                        except OSError as exc:
                            job.error = str(exc)
                    elif event.get('error'):
                        job.error = event['error']
                    job.scratch.unlink(missing_ok=True)
        if self.process and (self.process.poll() is not None
                or not self.ready and time.monotonic() > self.start_deadline
                or any(time.monotonic() > job.deadline for job in self.jobs.values())):
            self._fail('Kokoro stopped or timed out. Restarting voice output; retry the reply if needed. ' + ' '.join(self.errors)[-600:])

    def _fail(self, detail):
        for job in self.jobs.values():
            job.error = detail
        self.notices.append(dict(state='error', detail=detail))
        self.close(graceful=False)
        if self.recovery_budget:
            self.recovery_budget -= 1
            try:
                self.start()
            except OSError as exc:
                self.notices.append(dict(state='error', detail=str(exc)))

    def close(self, graceful=True):
        if self.process:
            process, self.process = self.process, None
            if not graceful and process.poll() is None:
                process.terminate()
            try:
                process.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        for job in self.jobs.values():
            job.error = job.error or 'Kokoro was stopped'
            job.scratch.unlink(missing_ok=True)
        self.jobs.clear()
        self.events = queue.Queue()
        self.ready = False


class VoicePreview:
    """No conversation state: synthesize, play, and remove a single preview."""
    def __init__(self, service, voice, speed, audio_factory):
        self.path = ROOT / 'media' / ('preview-' + uuid.uuid4().hex + '.wav')
        self.path.parent.mkdir(exist_ok=True)
        self.synthesis = service.synthesize(PREVIEW_TEXT, self.path, voice, speed)
        self.playback = None
        self.audio_factory = audio_factory

    def tick(self):
        if self.synthesis and self.synthesis.poll():
            self.synthesis.close()
            self.synthesis = None
            self.playback = self.audio_factory(['ffplay', '-nodisp', '-autoexit', '-loglevel', 'error', str(self.path)], 60)
        if self.playback and self.playback.poll():
            self.close()
            return True
        return False

    def close(self):
        if self.synthesis:
            self.synthesis.close()
            self.synthesis = None
        if self.playback:
            self.playback.close()
            self.playback = None
        self.path.unlink(missing_ok=True)
