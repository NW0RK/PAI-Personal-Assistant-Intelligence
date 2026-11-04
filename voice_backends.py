"""Local speech backends; Handy owns dictation and pastes into the composer."""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
KOKORO_PYTHON = ROOT / '.venv-kokoro/Scripts/python.exe'
KOKORO_MODEL = ROOT / 'voices/kokoro-v1.0.onnx'
KOKORO_VOICES = ROOT / 'voices/voices-v1.0.bin'


def kokoro_ready():
    return all(path.is_file() for path in (KOKORO_PYTHON, KOKORO_MODEL, KOKORO_VOICES))


def synthesis_command(args, output):
    if getattr(args, 'tts_engine', 'piper') == 'kokoro':
        return [str(KOKORO_PYTHON), str(ROOT / 'kokoro_speak.py'), str(output)]
    from live_gemma import PIPER_MODEL, PIPER_VOICE_DIR
    return [args.piper_path, '--model', PIPER_MODEL, '--data-dir', PIPER_VOICE_DIR,
            '--output_file', str(output)]


def start_handy():
    candidates = [Path(os.environ.get('LOCALAPPDATA', '')) / 'Handy/handy.exe',
                  Path.home() / 'AppData/Local/Handy/handy.exe']
    executable = next((path for path in candidates if path.is_file()), None)
    if executable is None:
        raise ValueError('Handy was not found. Open Handy manually before dictating.')
    subprocess.Popen([str(executable), '--start-hidden'],
                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
