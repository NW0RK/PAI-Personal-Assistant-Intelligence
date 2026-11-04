import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import app_settings
import desktop_app
from desktop_helpers import markdown_conversation
import live_gemma as live
from parakeet_backend import resolve_model, resolve_model_choice, MODELS, DEFAULT_MODEL


class ParakeetControllerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.directory.cleanup)
        self.printing = patch('builtins.print')
        self.printing.start()
        self.addCleanup(self.printing.stop)
        self.media = patch.object(live, 'MEDIA_DIR', self.directory.name)
        self.media.start()
        self.addCleanup(self.media.stop)
        self.args = SimpleNamespace(device='mic', silence=.3, threshold=.01, test=True,
            no_tts=True, input_source='parakeet', parakeet_model='', screen_sharing=False,
            server_url='unused')
        self.inference = Mock()
        self.controller = live.LiveController(self.args, inference_factory=self.inference)
        self.controller.state = 'Listening'
        self.controller.mic = Mock()
        self.controller.recognizer = Mock()
        self.events = []
        self.controller.emit = lambda event, **fields: self.events.append(dict(event=event, **fields))
        self.addCleanup(self.controller.close)

    def begin(self):
        self.controller.start_turn(b'\x01\x00' * 16000)
        return self.controller.active.id

    def result(self, turn_id, text='Hello', kind='transcript'):
        self.controller.handle_transcript(dict(turn_id=turn_id, kind=kind, text=text))

    def test_transcript_sent_once_as_text_and_mic_remains_stopped(self):
        turn_id = self.begin()
        self.assertEqual(self.controller.state, 'Transcribing')
        self.inference.assert_not_called()
        self.controller.update_speech()
        self.assertEqual(self.controller.state, 'Transcribing')
        self.result(turn_id)
        self.result(turn_id, 'Duplicate')
        self.inference.assert_called_once()
        _, messages, pcm, _, _ = self.inference.call_args.args
        self.assertIsNone(pcm)
        self.assertEqual(messages[-1]['content'], [dict(type='text', text='Hello')])
        self.controller.mic.start.assert_not_called()
        self.assertEqual(len([e for e in self.events if e['event'] == 'transcript']), 1)

    def test_cancel_and_pause_drop_late_transcript(self):
        for action in ('cancel', 'pause', 'clear'):
            with self.subTest(action=action):
                self.controller.state = 'Listening'
                recognizer = self.controller.recognizer = Mock()
                turn_id = self.begin()
                self.controller.control(action)
                self.result(turn_id, 'Cancelled')
                recognizer.close.assert_called_once()
                self.assertIsNone(self.controller.active)
                self.assertEqual(self.controller.state, 'Paused' if action == 'pause' else 'Listening')
        self.inference.assert_not_called()

    def test_empty_result_resumes_without_request(self):
        turn_id = self.begin()
        self.result(turn_id, '  ')
        self.assertIsNone(self.controller.active)
        self.assertEqual(self.controller.state, 'Listening')
        self.inference.assert_not_called()
        self.assertEqual(self.events[-1]['outcome'], 'empty')

    def test_failure_allows_typed_recovery(self):
        self.result(self.begin(), 'Model failed', 'failure')
        self.assertEqual(self.controller.state, 'Error')
        self.controller.start_text_turn('Typed recovery')
        self.inference.assert_called_once()
        self.assertEqual(self.controller.active.resume_state, 'Paused')

    def test_screen_is_preserved_without_audio_attachment(self):
        self.controller.screen_sharing = True
        self.result(self.begin())
        content = self.inference.call_args.args[1][-1]['content']
        self.assertEqual([item['type'] for item in content], ['text', 'image_url'])

    def test_missing_explicit_model_does_not_fall_back(self):
        self.assertEqual(resolve_model(os.path.join(self.directory.name, 'gone.gguf')), '')


class TranscriptAndSettingsTests(unittest.TestCase):
    def test_model_choices_resolve_to_their_matching_hand_y_cache(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            home = Path(directory)
            for label, (repository, filename) in MODELS.items():
                model = home / '.cache/huggingface/hub' / f'models--handy-computer--{repository}' / 'snapshots/revision' / filename
                model.parent.mkdir(parents=True)
                model.touch()
                with patch('parakeet_backend.Path.home', return_value=home):
                    self.assertEqual(resolve_model_choice(label), str(model))
                    self.assertEqual(resolve_model('handy:' + label), str(model))
            with patch('parakeet_backend.Path.home', return_value=home):
                self.assertEqual(Path(resolve_model()).name, MODELS[DEFAULT_MODEL][1])

    def test_custom_model_path_still_overrides_selected_variant(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            model = Path(directory) / 'custom.gguf'
            model.touch()
            self.assertEqual(resolve_model_choice('Parakeet TDT v2 0.6B', str(model)), str(model))

    def test_migrate_handy_once_preserving_other_preferences(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / 'settings.json'
            path.write_text(json.dumps(dict(version=1, preferences=dict(input_source='handy', silence=.7, tts_engine='piper'))))
            values, warning = app_settings.load_preferences(path)
            self.assertEqual(warning, '')
            self.assertEqual((values['input_source'], values['silence'], values['tts_engine']), ('parakeet', .7, 'piper'))
            values['input_source'] = 'handy'
            app_settings.save_preferences(values, path)
            self.assertEqual(app_settings.load_preferences(path)[0]['input_source'], 'handy')

    def test_transcript_display_export_and_late_events(self):
        conversation = desktop_app.Conversation()
        conversation.handle(dict(event='turn_started', turn_id='one', input_kind='voice'))
        conversation.handle(dict(event='transcript', turn_id='one', text='Recognized words'))
        self.assertIn('Recognized words', markdown_conversation(conversation.turns))
        conversation.handle(dict(event='turn_finished', turn_id='one', text='Reply', complete=True))
        conversation.handle(dict(event='transcript', turn_id='one', text='Late'))
        self.assertEqual(conversation.turns['one']['input_text'], 'Recognized words')
        conversation.handle(dict(event='turn_started', turn_id='empty'))
        conversation.handle(dict(event='turn_finished', turn_id='empty', outcome='empty'))
        self.assertNotIn('empty', conversation.turns)


if __name__ == '__main__':
    unittest.main()
