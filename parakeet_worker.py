"""Version-matched recognition runtime. Stdout carries JSON events only."""
import base64
import json
import sys


def emit(**event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


def main():
    import numpy as np
    import transcribe_cpp
    with transcribe_cpp.Model(sys.argv[1], backend='cpu') as model:
        with model.session() as session:
            emit(kind='ready')
            for line in sys.stdin:
                request = json.loads(line)
                turn_id = request['turn_id']
                try:
                    pcm = np.frombuffer(base64.b64decode(request['pcm']), dtype='<i2').astype(np.float32) / 32768.0
                    text = session.run(pcm).text.strip()
                    emit(kind='transcript', turn_id=turn_id, text=text)
                except Exception as exc:
                    emit(kind='failure', turn_id=turn_id, text=str(exc))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        emit(kind='failure', turn_id=None, text=str(exc))
        sys.exit(1)
