"""Synthesize UTF-8 stdin using the project's isolated Kokoro runtime."""
import sys
from pathlib import Path


def main():
    from kokoro_onnx import Kokoro
    import soundfile as sf
    root = Path(__file__).resolve().parent
    text = sys.stdin.buffer.read().decode('utf-8').strip()
    if not text:
        raise ValueError('No text to speak')
    engine = Kokoro(str(root / 'voices/kokoro-v1.0.onnx'),
                    str(root / 'voices/voices-v1.0.bin'))
    audio, rate = engine.create(text, voice='af_heart', speed=1.0, lang='en-us')
    sf.write(sys.argv[1], audio, rate, subtype='PCM_16')


if __name__ == '__main__':
    main()
