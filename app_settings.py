"""User preferences and microphone discovery, independent of the display."""
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

DEFAULTS = dict(device="", silence=1.0, threshold=0.01, voice=True, captions=True,
                input_source='parakeet', tts_engine='kokoro', parakeet_model='',
                kokoro_voice='af_heart', kokoro_speed=1.1, google_search=False, windows_shell=False)


def settings_path():
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "GemmaLive/settings.json"


def validate_preferences(values):
    if not isinstance(values, dict):
        raise ValueError("Settings must be an object.")
    result = dict(DEFAULTS)
    for key in DEFAULTS:
        if key in values:
            result[key] = values[key]
    if not isinstance(result["device"], str) or any(c in result["device"] for c in "\r\n\x00"):
        raise ValueError("Select a valid microphone.")
    if result['input_source'] not in ('parakeet', 'handy', 'gemma'):
        raise ValueError('Choose Parakeet, Handy, or Gemma for voice input.')
    if not isinstance(result['parakeet_model'], str) or any(c in result['parakeet_model'] for c in '\r\n\x00'):
        raise ValueError('Select a valid Parakeet model path.')
    if result['tts_engine'] not in ('kokoro', 'piper'):
        raise ValueError('Choose Kokoro or Piper for replies.')
    from kokoro_backend import validate_voice
    validate_voice(result['kokoro_voice'], result['kokoro_speed'])
    for key in ("voice", "captions", "google_search", "windows_shell"):
        if not isinstance(result[key], bool):
            raise ValueError(f"{key} must be enabled or disabled.")
    for key, lower, upper in (("silence", 0.1, 10), ("threshold", 0.0001, 0.5)):
        value = result[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not lower <= value <= upper:
            raise ValueError(f"{key.capitalize()} must be between {lower} and {upper}.")
    return result


def load_preferences(path=None):
    path = Path(path or settings_path())
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("version") not in (1, 2):
            raise ValueError("Unsupported settings version")
        values = payload.get('preferences')
        if payload.get('version') == 1 and isinstance(values, dict) and values.get('input_source') == 'handy':
            values = dict(values, input_source='parakeet')
        from kokoro_backend import english_voices
        warning = ''
        if isinstance(values, dict) and values.get('kokoro_voice', 'af_heart') not in english_voices():
            values = dict(values, kokoro_voice='af_heart')
            warning = 'Saved Kokoro voice is unavailable; Heart restored. Choose another voice in Settings.'
        return validate_preferences(values), warning
    except FileNotFoundError:
        return dict(DEFAULTS), ""
    except (OSError, ValueError, TypeError) as exc:
        return dict(DEFAULTS), f"Saved settings could not be read; defaults restored. {exc}"


def save_preferences(values, path=None):
    values = validate_preferences(values)
    path = Path(path or settings_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        old = json.loads(path.read_text(encoding='utf-8'))
        appearance = old.get('appearance', {}) if isinstance(old, dict) else {}
    except (OSError, ValueError):
        appearance = {}
    # Atomic replacement avoids losing good settings on an interrupted write.
    fd, temporary = tempfile.mkstemp(prefix="settings-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(dict(version=2, preferences=values, appearance=appearance), output, indent=2)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


POSITIONS = ('Top left', 'Top right', 'Bottom left', 'Bottom right')
UI_DEFAULTS = dict(geometry=None, maximized=False, caption_position='Top left')


def validate_appearance(values):
    result = dict(UI_DEFAULTS)
    if not isinstance(values, dict):
        return result
    rectangle = values.get('geometry')
    if (isinstance(rectangle, list) and len(rectangle) == 4
            and all(type(n) is int for n in rectangle) and rectangle[2] >= 100 and rectangle[3] >= 100):
        result['geometry'] = rectangle
    if type(values.get('maximized')) is bool:
        result['maximized'] = values['maximized']
    if values.get('caption_position') in POSITIONS:
        result['caption_position'] = values['caption_position']
    return result


def load_appearance(path=None):
    try:
        payload = json.loads(Path(path or settings_path()).read_text(encoding='utf-8'))
        return validate_appearance(payload.get('appearance', {}))
    except (OSError, ValueError, AttributeError):
        return dict(UI_DEFAULTS)


def save_appearance(values, path=None):
    """Called by the same worker as preference writes; preserve applied audio settings."""
    path = Path(path or settings_path())
    preferences, _ = load_preferences(path)
    appearance = validate_appearance(values)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='settings-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            json.dump(dict(version=2, preferences=preferences, appearance=appearance), output, indent=2)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def parse_microphones(output):
    devices = []
    for line in output.splitlines():
        match = re.search(r'"(.*)"\s+\(audio\)', line)
        if match and match[1] not in devices:
            devices.append(match[1])
    return devices


def discover_microphones():
    try:
        result = subprocess.run(["ffmpeg", "-hide_banner", "-list_devices", "true",
                                 "-f", "dshow", "-i", "dummy"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except FileNotFoundError:
        return [], "FFmpeg is missing. Install it on PATH, then rescan microphones."
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], f"Could not list microphones. Click Rescan microphones to retry. {exc}"
    # FFmpeg intentionally returns a nonzero exit code for device listing.
    devices = parse_microphones(result.stderr + "\n" + result.stdout)
    return devices, "" if devices else "No microphones found. Connect a microphone, then click Rescan microphones."
