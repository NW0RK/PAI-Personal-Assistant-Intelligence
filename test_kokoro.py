import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import app_settings
import desktop_app
from kokoro_backend import (KokoroService, KokoroJob, VoicePreview, english_voices,
                            validate_voice, voice_label, tuned_threads)
import live_gemma as live


class VoiceSettingsTests(unittest.TestCase):
    def test_defaults_round_trip_cli_and_accents(self):
        from launch_gemma import parse_args
        values = app_settings.validate_preferences({})
        self.assertEqual((values['kokoro_voice'], values['kokoro_speed']), ('af_heart', 1.1))
        self.assertEqual(english_voices()[0], 'af_heart')
        self.assertIn('British', voice_label('bf_emma'))
        args = parse_args(['--kokoro-voice', 'bf_emma', '--kokoro-speed', '1.25'])
        self.assertIn('kokoro_voice', args.preference_overrides)
        self.assertIn('kokoro_speed', args.preference_overrides)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / 'settings.json'
            app_settings.save_preferences(dict(values, kokoro_voice='bf_emma', kokoro_speed=1.25), path)
            result, _ = app_settings.load_preferences(path)
            self.assertEqual((result['kokoro_voice'], result['kokoro_speed']), ('bf_emma', 1.25))

    def test_invalid_speed_and_voice_recovery_preserve_other_settings(self):
        for speed in (0.5, 1.12, 2, True, float('nan')):
            with self.assertRaises(ValueError):
                validate_voice('af_heart', speed)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / 'settings.json'
            path.write_text(json.dumps(dict(version=2, preferences=dict(kokoro_voice='missing', silence=.6))))
            values, warning = app_settings.load_preferences(path)
            self.assertEqual(values['kokoro_voice'], 'af_heart')
            self.assertEqual(values['silence'], .6)
            self.assertIn('Heart restored', warning)

    def test_stale_tuning_profile_is_ignored(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / 'profile.json'
            path.write_text(json.dumps(dict(key='old', threads=4)))
            with patch('kokoro_backend.PROFILE', path), patch('kokoro_backend.tuning_key', return_value='new'):
                self.assertEqual(tuned_threads(), 0)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.directory.cleanup)
        self.service = KokoroService(threads=2)
        self.service.process = Mock()
        self.service.process.poll.return_value = None
        self.service.ready = True
        self.service.start_deadline = float('inf')
        self.addCleanup(self.service.close)

    def job(self):
        return KokoroJob(self.service, 'Hello', Path(self.directory.name) / 'reply.wav', 'af_heart', 1.1)

    def complete(self, job):
        job.scratch.write_bytes(b'wave data')
        self.service.events.put(dict(event='done', id=job.id, seconds=.1))

    def test_normal_jobs_reuse_process_and_transfer_only_completed_outputs(self):
        process = self.service.process
        first = self.job()
        self.assertFalse(first.path.exists())
        self.complete(first)
        self.assertTrue(first.poll())
        self.assertTrue(first.path.exists())
        first.close()
        second = self.job()
        self.assertNotEqual(first.id, second.id)
        self.complete(second)
        self.assertTrue(second.poll())
        self.assertIs(self.service.process, process)

    def test_cancelled_late_output_is_removed_without_playback(self):
        job = self.job()
        job.close()
        self.complete(job)
        self.service.tick()
        self.assertFalse(job.path.exists())
        self.assertFalse(job.scratch.exists())
        self.assertFalse(job.done)
        self.assertNotIn(job.id, self.service.jobs)

    def test_timeout_fails_jobs_and_next_request_can_restart(self):
        job = self.job()
        job.deadline = 0
        with patch.object(self.service, 'start') as restart:
            self.service.tick()
            restart.assert_called_once()
        with self.assertRaisesRegex(RuntimeError, 'timed out'):
            job.poll()
        self.assertIsNone(self.service.process)
        self.assertFalse(job.scratch.exists())

    def test_repeated_startup_failures_do_not_loop_restarts(self):
        with patch.object(self.service, 'start') as restart:
            self.service._fail('startup error')
            self.service._fail('startup error again')
            restart.assert_called_once()


class PreviewControllerTests(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(device='test', silence=1, threshold=.01, no_tts=True,
                                    test=True, input_source='gemma')
        self.controller = live.LiveController(self.args)
        self.controller.mic = Mock()
        self.controller.emit = Mock()
        self.controller.status = Mock(side_effect=lambda state, notice=None: setattr(self.controller, 'state', state))
        self.controller.kokoro = Mock()
        self.preview = Mock()
        self.preview.tick.return_value = False
        self.patch = patch('kokoro_backend.VoicePreview', return_value=self.preview)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(self.controller.close)

    def test_preview_restores_listening_without_creating_turn_or_history(self):
        self.controller.state = 'Listening'
        self.controller.start_preview('bf_emma', 1.25)
        self.controller.mic.stop.assert_called_once()
        self.assertIsNone(self.controller.active)
        self.assertEqual(len(self.controller.messages), 1)
        self.assertEqual(self.controller.state, 'Paused')
        self.controller.stop_preview()
        self.assertEqual(self.controller.state, 'Listening')
        self.preview.close.assert_called_once()
        self.assertFalse(hasattr(self.args, 'kokoro_voice'))

    def test_preview_preserves_pause_and_busy_reply_is_rejected(self):
        self.controller.state = 'Paused'
        self.controller.start_preview('af_bella', 1.1)
        self.controller.stop_preview()
        self.assertEqual(self.controller.state, 'Paused')
        self.controller.active = Mock()
        self.controller.start_preview('af_heart', 1.1)
        self.controller.emit.assert_called_with('preview', state='error', detail='Finish the current reply before previewing a voice.')
        self.controller.active = None

    def test_preview_failure_restores_microphone_and_leaves_text_usable(self):
        self.controller.state = 'Listening'
        self.controller.start_preview('af_heart', 1.1)
        self.controller.stop_preview('Synthesis failed')
        self.assertEqual(self.controller.state, 'Listening')
        self.assertIsNone(self.controller.preview)


class PreviewOwnershipTests(unittest.TestCase):
    def setUp(self):
        from launch_gemma import parse_args
        self.worker = desktop_app.SupervisorWorker(parse_args(['--wait']), app_settings.DEFAULTS)
        self.worker.supervisor.send = Mock(return_value=True)

    def test_enabling_voice_warms_without_blocking_or_starting_gemma(self):
        self.worker.args.no_tts = True
        service = Mock()
        with patch('kokoro_backend.KokoroService', return_value=service), patch.object(desktop_app, 'save_preferences'):
            self.worker.commit_preferences(app_settings.DEFAULTS)
        service.start.assert_called_once()
        self.assertEqual(self.worker.supervisor.phase, 'Stopped')

    def test_stopped_preview_worker_is_closed_before_assistant_starts(self):
        service, preview = Mock(), Mock()
        self.worker.supervisor.start = Mock()
        with patch('kokoro_backend.KokoroService', return_value=service), patch('kokoro_backend.VoicePreview', return_value=preview):
            self.worker.handle(dict(action='preview_voice', voice='af_heart', speed=1.1))
            self.assertIs(self.worker.preview_service, service)
            self.worker.handle(dict(action='stop_preview'))
            preview.close.assert_called_once()
            self.worker.handle(dict(action='start', mode='text'))
            service.close.assert_called_once()
            self.assertIsNone(self.worker.preview_service)
            self.worker.supervisor.start.assert_called_once()

    def test_running_preview_is_forwarded_to_assistant_and_blocks_calibration(self):
        self.worker.supervisor.phase = 'Running'
        self.worker.supervisor.state = 'Listening'
        command = dict(action='preview_voice', voice='bf_emma', speed=1.25)
        with patch('kokoro_backend.KokoroService') as create:
            self.worker.handle(command)
            create.assert_not_called()
        self.worker.supervisor.send.assert_called_once_with(command)
        with self.assertRaisesRegex(ValueError, 'Stop the voice preview'):
            self.worker.handle(dict(action='calibrate', device='test'))
        self.worker.handle(dict(action='stop_preview'))
        self.worker.supervisor.send.assert_called_with(dict(action='stop_preview'))


if __name__ == '__main__':
    unittest.main()
