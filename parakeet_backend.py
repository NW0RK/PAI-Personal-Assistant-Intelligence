"""Persistent, cancellable local Parakeet process, independent of Handy."""
import base64
import json
from pathlib import Path
import queue
import subprocess
import threading
import time

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / '.venv-kokoro/Scripts/python.exe'
MODELS = {
    'Parakeet Unified English 0.6B': ('parakeet-unified-en-0.6b-gguf', 'parakeet-unified-en-0.6b-Q8_0.gguf'),
    'Parakeet TDT v2 0.6B': ('parakeet-tdt-0.6b-v2-gguf', 'parakeet-tdt-0.6b-v2-Q8_0.gguf'),
}
DEFAULT_MODEL = 'Parakeet Unified English 0.6B'


def resolve_model(explicit=''):
    if explicit:
        if explicit.startswith('handy:'):
            repository, filename = MODELS.get(explicit.removeprefix('handy:'), MODELS[DEFAULT_MODEL])
            cache = Path.home() / f'.cache/huggingface/hub/models--handy-computer--{repository}/snapshots'
            return next((str(p) for p in sorted(cache.glob('*/' + filename)) if p.is_file()), '')
        path = Path(explicit)
        return str(path) if path.is_file() else ''
    for repository, filename in MODELS.values():
        cache = Path.home() / f'.cache/huggingface/hub/models--handy-computer--{repository}/snapshots'
        found = next((p for p in sorted(cache.glob('*/' + filename)) if p.is_file()), None)
        if found:
            return str(found)
    return ''


def resolve_model_choice(choice=DEFAULT_MODEL, explicit=''):
    if explicit:
        return resolve_model(explicit)
    repository, filename = MODELS.get(choice, MODELS[DEFAULT_MODEL])
    cache = Path.home() / f'.cache/huggingface/hub/models--handy-computer--{repository}/snapshots'
    return next((str(p) for p in sorted(cache.glob('*/' + filename)) if p.is_file()), '')


def check_ready(model='', choice=DEFAULT_MODEL):
    if not resolve_model_choice(choice, model):
        raise ValueError('Parakeet model missing. Select its GGUF file in Settings, or use typed messages.')
    packages = PYTHON.parent.parent / 'Lib/site-packages'
    if not PYTHON.is_file() or not (packages / 'transcribe_cpp').is_dir() or not (packages / 'transcribe_cpp_native').is_dir():
        raise ValueError('Parakeet runtime missing. Install transcribe-cpp==0.4.1 in .venv-kokoro, or use typed messages.')


class ParakeetWorker:
    def __init__(self, model='', choice=DEFAULT_MODEL):
        check_ready(model, choice)
        self.model = resolve_model_choice(choice, model)
        self.process = None
        self.pending = None
        self.events = queue.Queue()

    def start(self):
        if self.process is not None:
            return
        self.process = subprocess.Popen([str(PYTHON), '-u', str(ROOT / 'parakeet_worker.py'), self.model],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        events = self.events
        def read_output(stream):
            try:
                for line in stream:
                    try:
                        events.put(json.loads(line))
                    except (ValueError, UnicodeError):
                        continue
            finally:
                stream.close()
        def drain_errors(stream):
            for _ in stream:
                pass
            stream.close()
        threading.Thread(target=read_output, args=(self.process.stdout,), daemon=True).start()
        threading.Thread(target=drain_errors, args=(self.process.stderr,), daemon=True).start()

    def transcribe(self, turn_id, pcm):
        if self.pending:
            raise RuntimeError('Recognition is already busy')
        self.start()
        self.pending = turn_id
        self.deadline = time.monotonic() + 90
        self.process.stdin.write((json.dumps(dict(turn_id=turn_id,
            pcm=base64.b64encode(pcm).decode('ascii'))) + '\n').encode('utf-8'))
        self.process.stdin.flush()

    def poll(self):
        result = []
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            if event.get('kind') == 'failure' and event.get('turn_id') is None:
                event['turn_id'] = self.pending
            if self.pending and event.get('turn_id') == self.pending:
                result.append(event)
                self.pending = None
        if self.pending and (self.process.poll() is not None or time.monotonic() > self.deadline):
            result.append(dict(kind='failure', turn_id=self.pending,
                               text='Parakeet stopped or timed out. Resume listening to retry, or send a typed message.'))
            self.close()
        return result

    def close(self):
        self.pending = None
        if self.process:
            process, self.process = self.process, None
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            process.stdin.close()
        self.events = queue.Queue()
