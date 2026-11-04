"""One CPU model and pronunciation engine shared by all synthesis requests."""
import json
import sys
import time


class CachedPhonemizer:
    def __init__(self, tokenizer):
        self.tokenizer = tokenizer
        self.backends = {}

    def __call__(self, text, lang='en-us', norm=True):
        from phonemizer.backend import EspeakBackend
        from phonemizer.separator import Separator
        from phonemizer.phonemize import _phonemize
        if norm:
            text = self.tokenizer.normalize_text(text)
        if lang not in self.backends:
            self.backends[lang] = EspeakBackend(lang, preserve_punctuation=True, with_stress=True)
        # Preserve the pinned phonemizer-fork 3.3.1 formatting behavior exactly.
        phonemes = _phonemize(self.backends[lang], text,
            separator=Separator(phone='', word=' ', syllable=''), strip=False, njobs=1,
            prepend_text=False, preserve_empty_lines=False)
        return ''.join(p for p in phonemes if p in self.tokenizer.vocab).strip()


def create_engine(threads):
    import onnxruntime as ort
    from kokoro_onnx import Kokoro
    from kokoro_backend import MODEL, VOICES
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(MODEL), sess_options=options, providers=['CPUExecutionProvider'])
    engine = Kokoro.from_session(session, str(VOICES))
    engine.tokenizer.phonemize = CachedPhonemizer(engine.tokenizer)
    return engine


def emit(**event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


def main():
    import soundfile as sf
    engine = create_engine(int(sys.argv[1]))
    engine.create('Ready to help.', voice='af_heart', speed=1.1, lang='en-us')
    emit(event='ready')
    for line in sys.stdin:
        request = json.loads(line)
        start = time.perf_counter()
        try:
            voice = request['voice']
            audio, rate = engine.create(request['text'], voice=voice, speed=request['speed'],
                                        lang='en-gb' if voice.startswith('b') else 'en-us')
            sf.write(request['path'], audio, rate, subtype='PCM_16')
            emit(event='done', id=request['id'], seconds=time.perf_counter() - start)
        except Exception as exc:
            emit(event='done', id=request['id'], error=str(exc))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        emit(event='fatal', error=str(exc))
        sys.exit(1)
