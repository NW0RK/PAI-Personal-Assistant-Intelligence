import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import app_settings
import live_gemma
import voice_backends


class VoiceBackendTests(unittest.TestCase):
    def test_old_preferences_gain_new_defaults(self):
        values = app_settings.validate_preferences(dict(device='Existing', voice=False))
        self.assertEqual(values['input_source'], 'parakeet')
        self.assertEqual(values['tts_engine'], 'kokoro')
        self.assertFalse(values['voice'])
        with self.assertRaises(ValueError):
            app_settings.validate_preferences(dict(tts_engine='unknown'))

    def test_handy_never_opens_assistant_microphone_even_on_resume(self):
        args = SimpleNamespace(device='test', silence=1, threshold=.01, input_source='handy', test=False)
        controller = live_gemma.LiveController(args)
        controller.mic = Mock()
        with patch('builtins.print'):
            controller.listen()
            controller.control('resume')
        controller.mic.start.assert_not_called()
        self.assertEqual(controller.state, 'Paused')

    def test_kokoro_and_piper_commands_are_selected(self):
        args = SimpleNamespace(tts_engine='kokoro', piper_path='piper')
        command = voice_backends.synthesis_command(args, 'test.wav')
        self.assertEqual(command[-1], 'test.wav')
        self.assertTrue(command[1].endswith('kokoro_speak.py'))
        args.tts_engine = 'piper'
        self.assertEqual(voice_backends.synthesis_command(args, 'test.wav')[0], 'piper')

    def test_missing_kokoro_disables_voice_with_recovery(self):
        args = SimpleNamespace(tts_engine='kokoro', no_tts=False)
        with patch.object(live_gemma, 'kokoro_ready', return_value=False):
            warning = live_gemma.configure_voice(args)
        self.assertTrue(args.no_tts)
        self.assertIn('Piper', warning)


if __name__ == '__main__':
    unittest.main()
