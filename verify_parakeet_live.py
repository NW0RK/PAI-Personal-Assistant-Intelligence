"""Opt-in microphone check and three recorded turns with real Parakeet/Gemma/Kokoro.

Runs only when explicitly invoked. Plays replies and briefly opens the microphone.
Reports timings, never saves microphone audio or recognized user speech.
"""
import json
from pathlib import Path
import subprocess
import time
import wave

import launch_gemma as launch
import live_gemma as live


def main():
    supervisor = launch.Supervisor(launch.parse_args(['--no-overlay']))
    supervisor.launch_assistant = lambda: setattr(supervisor, 'phase', 'Verified ready')
    controller = None
    report = dict(turns=[])
    try:
        supervisor.start()
        deadline = time.monotonic() + 180
        while supervisor.phase == 'Loading' and time.monotonic() < deadline:
            supervisor.tick()
            time.sleep(.1)
        if supervisor.phase != 'Verified ready':
            raise RuntimeError(supervisor.notice)
        args = launch.parse_args(['--no-overlay'])
        args.server_url = supervisor.url
        args.screen_sharing = False
        args.test = False
        live.configure_voice(args)
        assert not args.no_tts, 'Kokoro unavailable'
        controller = live.LiveController(args)
        controller.warm_voice()
        controller.listen()
        assert controller.state == 'Listening', controller.notice
        time.sleep(3)
        controller.mic.check_alive()
        captured = controller.mic.read_pending()
        report['microphone_bytes_received'] = len(captured)
        assert captured, 'Microphone returned no audio'
        controller.mic.stop()
        controller.start_preview('bf_emma', 1.25)
        deadline = time.monotonic() + 60
        while controller.preview and time.monotonic() < deadline:
            assert controller.mic.process is None
            controller.tick()
            time.sleep(.01)
        assert controller.preview is None and controller.state == 'Listening'
        assert controller.mic.process is not None and len(controller.messages) == 1
        report['preview_restored_microphone_without_history'] = True
        controller.mic.stop()
        playback_commands = []
        original_audio_factory = controller.audio_factory
        def track_audio(command, *values):
            playback_commands.append(command)
            return original_audio_factory(command, *values)
        controller.audio_factory = track_audio
        controller.start_preview('af_bella', 1.1)
        controller.control(dict(action='stop_preview'))
        deadline = time.monotonic() + 60
        while controller.kokoro.jobs and time.monotonic() < deadline:
            controller.kokoro.tick()
            time.sleep(.01)
        assert not playback_commands and not controller.kokoro.jobs
        report['cancelled_preview_did_not_play'] = True
        controller.audio_factory = original_audio_factory
        controller.mic.stop()
        output = Path(live.MEDIA_DIR) / 'parakeet-test.wav'
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i',
            str(Path(live.MEDIA_DIR) / 'test_speech.wav'), '-ar', '16000', '-ac', '1', str(output)],
            check=True, capture_output=True, timeout=10)
        with wave.open(str(output)) as source:
            pcm = source.readframes(source.getnframes())
        # Include trailing silence to exercise automatic end-of-utterance detection.
        for index, (voice, speed) in enumerate((('af_heart', 1.1), ('af_bella', 1.0), ('bf_emma', 1.25))):
            args.kokoro_voice, args.kokoro_speed = voice, speed
            detector = live.SpeechDetector(args.silence, args.threshold)
            utterances = detector.feed(pcm + b'\0\0' * int(live.SAMPLE_RATE * (args.silence + .2)))
            assert utterances, 'Speech detector failed to segment the test recording'
            controller.start_turn(utterances[0])
            turn = controller.active
            deadline = time.monotonic() + 120
            while controller.active and time.monotonic() < deadline:
                assert controller.mic.process is None, 'Microphone opened during a turn'
                controller.tick()
                time.sleep(.03)
            assert controller.active is None and controller.last_success, controller.notice
            assert controller.state == 'Listening' and controller.mic.process is not None
            stages = {event['stage']: event['at'] for event in turn.timings}
            report['turns'].append(dict(voice=voice, speed=speed,
                worker_pid=controller.kokoro.process.pid,
                transcription_seconds=round(stages['transcription_complete'] - stages['transcription_start'], 3),
                to_first_text_seconds=round(stages['first_text'] - stages['transcription_complete'], 3),
                total_seconds=round(stages['turn_complete'] - stages['utterance_detected'], 3),
                microphone_resumed=True))
            print(json.dumps(dict(verified_turn=index + 1, **report['turns'][-1])), flush=True)
            controller.mic.stop()
        assert len(controller.messages) == 7
        assert len({turn['worker_pid'] for turn in report['turns']}) == 1
        destination = Path('.verification/parakeet-live.json')
        destination.parent.mkdir(exist_ok=True)
        destination.write_text(json.dumps(report, indent=2), encoding='utf-8')
    finally:
        if controller:
            controller.close()
        supervisor.close()


if __name__ == '__main__':
    main()
