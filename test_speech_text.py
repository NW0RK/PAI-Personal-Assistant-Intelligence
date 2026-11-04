import unittest
from unittest.mock import Mock

from speech_text import spoken_text
from speech_pipeline import SpeechConfig, SpeechPipeline


class SpeechTextTests(unittest.TestCase):
    def test_emphasis_and_common_markdown_are_not_spoken(self):
        cases = {
            'I recommend *Twin Peaks*.': 'I recommend Twin Peaks.',
            'Try **Twin Peaks**, or ***Dark***.': 'Try Twin Peaks, or Dark.',
            '_Twin Peaks_ and __Dark__.': 'Twin Peaks and Dark.',
            '~~old~~ new': 'old new',
            '# Recommendations\n- **Twin Peaks**\n2. Dark': 'Recommendations Twin Peaks Dark',
            '> A quote\n- [x] Completed': 'A quote Completed',
            '[Twin Peaks](https://example.com/wiki/Twin_Peaks)': 'Twin Peaks',
            '[A show](https://example.com/a_(b))': 'A show',
            '![A mountain](image.png)': 'A mountain',
            '[Read more][source]': 'Read more',
            'Great show.[1]': 'Great show.',
            '<strong>Twin Peaks</strong> &amp; Dark': 'Twin Peaks & Dark',
            '```python\nprint("Hello")\n```': 'print("Hello")',
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(spoken_text(source), expected)

    def test_literal_symbols_and_code_content_are_preserved(self):
        for source, expected in (
                ('2 * 3 = 6, and 2*3 = 6.', '2 * 3 = 6, and 2*3 = 6.'),
                ('file_name.py and -3 degrees', 'file_name.py and -3 degrees'),
                ('Use `__init__.py` and `a * b`.', 'Use __init__.py and a * b.'),
                (r'An escaped \*asterisk\*.', 'An escaped *asterisk*.'),
                ('C# and C++', 'C# and C++')):
            with self.subTest(source=source):
                self.assertEqual(spoken_text(source), expected)

    def test_delimiters_split_across_streamed_phrases(self):
        self.assertEqual(spoken_text('**First sentence.'), 'First sentence.')
        self.assertEqual(spoken_text('Second sentence.**'), 'Second sentence.')

    def test_pipeline_cleans_synthesis_but_retains_original_caption_text(self):
        synthesize = Mock()
        pipeline = SpeechPipeline(SpeechConfig(), synthesize, Mock(),
                                  lambda n: f'{n}.wav', Mock(), Mock())
        try:
            pipeline.feed('Try **Twin ')
            pipeline.schedule()
            synthesize.assert_not_called()
            pipeline.feed('Peaks**. ')
            pipeline.schedule()
            synthesize.assert_called_once_with('Try Twin Peaks.', '1.wav')
            self.assertEqual(pipeline.synthesis_text, 'Try **Twin Peaks**.')
        finally:
            pipeline.close()

    def test_formatting_only_phrases_do_not_create_audio_jobs(self):
        synthesize = Mock()
        pipeline = SpeechPipeline(SpeechConfig(), synthesize, Mock(),
                                  lambda n: f'{n}.wav', Mock(), Mock())
        pipeline.feed('---\n```\n***\n')
        pipeline.finish()
        pipeline.schedule()
        self.assertTrue(pipeline.drained)
        synthesize.assert_not_called()
        pipeline.close()


if __name__ == '__main__':
    unittest.main()
