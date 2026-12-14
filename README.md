# Gemma Live

Double-click **Start Gemma.cmd** to open the desktop app without keeping a terminal
open. On the first launch, open **Settings**, choose a microphone, click **Apply changes**,
then **Start assistant**. **Start text session** works without a microphone. Later
launches reuse your selected microphone and start automatically. The app checks
dependencies and model files, starts the local server if needed, and waits for it
to be ready before listening.

The window includes **Pause listening / Resume listening**, **Stop reply**, **Clear conversation**,
and **Quit**. It shows streamed replies, Copy reply buttons, server health, and a
microphone level meter. The microphone stops while Gemma thinks or speaks. Interrupted
answers are marked incomplete. Gemma direct audio mode has no speech transcript; its input appears
as **Voice message**. Parakeet mode shows the recognized words. Typed messages show the text you sent. Shortcuts: **Ctrl+Enter** starts/retries, **Ctrl+Space**
pauses/resumes, and **Esc** cancels a reply. Closing the window quits the app.

**Alt+Q** globally stops generation and speech while the Windows desktop app is
open, including when minimized or another app is focused. Gemma attempts to reserve
the shortcut with Windows and uses a keyboard hook to suppress Alt+Q in ordinary
apps, even if another app already reserved it. The status below the conversation
reports reservation or interception failures. Blocking is best effort: other
keyboard hooks, raw-input apps, and protected Windows surfaces can bypass it.
Alt+Q remains reserved while idle and is released when Gemma closes. Holding it
stops only once per press. Ctrl+Alt+Q (including AltGr), Shift+Alt+Q, and Win+Alt+Q
are left alone. Esc and the Stop reply button remain available.

Stopping a reply shows all text generated so far in the floating caption bubble,
including text that has not been spoken yet. The left bubble widens toward the
right when necessary, then grows taller within the screen. It stays visible until
another caption replaces it or the conversation is cleared. Answers too large for
the entire screen still use readable pages without dropping text. Stopping during
generation shows the available text, marked incomplete.

**Alt+A** globally hides or shows the floating caption bubble. It preserves the
latest text and does not stop speech, generation, or listening. Captions continue
updating while hidden; press Alt+A again to show the latest text. Clearing the
conversation removes the retained bubble. Like Alt+Q, it attempts to reserve and
intercept the shortcut while the desktop app runs; blocking other apps is best
effort. Ctrl/Shift/Win+Alt+A are left alone.

**Screen sharing starts off every time you open the app.** Enable **Share screen** to include a screenshot with subsequent voice or typed messages. Changing
the toggle does not alter a turn already in progress. Earlier screenshots remain in
the conversation context until its ten-turn limit expires or you click **Clear
conversation**. Clearing also cancels the current reply and removes retained session
media. Your paused/listening state is preserved.

Open **Settings** to choose a microphone, speech output, or floating captions, then click **Apply changes**.
Floating captions show the reply in readable pages on an 80%-opaque black panel
with soft, rounded corners and no outline. Text fades gently between sentences
over 180 ms while the background stays steady; the panel eases to fit each passage.
During playback,
each phrase stays visible for its audio duration. Without speech, replies page using
the supplied display duration or an estimated reading duration. Caption position is
set below.

The Apply changes button stays visible while you scroll through settings. **Unsaved changes**
marks drafts, and **Discard changes** restores applied values. Navigating back keeps drafts;
Pause, Resume, Retry, and Reconnect use applied settings without saving unfinished edits.
Changes become applied after acknowledgment; save failures indicate session-only changes.
Applying microphone and reply preferences stops any active reply.
Server edits have their own Apply and Discard controls and remain session-only. **Rescan microphones**
rescans microphones; a missing saved device requires selecting another one. Speech
sensitivity and silence duration are in the expandable **Speech detection** section in Settings.
Preferences are saved in `%LOCALAPPDATA%\GemmaLive\settings.json`; command-line
options override saved preferences. Invalid settings restore defaults with a warning.

The expandable **Resources and diagnostics** section also shows dependency checks, free RAM, disk space, and recent
activity. Under **Server configuration**, server paths, port, context size, GPU layers, and the draft model can be
changed before starting services. These advanced server changes apply to the current
session; use command-line options for a repeatable custom launch. To change an
already loaded server, quit and relaunch it with those options. Server diagnostics
are in `launcher-server.log`. Existing servers are reused and left running when you
quit; servers started by this app are stopped. No services are installed and no
downloads are performed automatically.
If the server becomes unavailable during use, **Reconnect** reconnects services
and resets conversation context. A busy external server is left running.

The main window keeps conversation, microphone activity, session controls, and screen sharing visible.
**Settings** replaces the conversation area; **Back to conversation** returns to replies.
The dark slate and teal interface uses static, cached button images with no animation loop.

Type in the composer and click **Send**, or press **Enter**. **Shift+Enter** adds a line.
Typed requests use the same speech-output and screen-sharing toggles as voice requests.
They work while listening is paused, including after a microphone failure, and leave
listening paused afterward. Sending is unavailable while starting, disconnected, applying
settings, testing a microphone, or replying; unsent text remains in the composer.
Only one message is handled at a time; messages are not queued automatically.

### Google Search and images

Get a [SerpApi key](https://serpapi.com/pricing), then add it to your Windows user
environment variables as `SERPAPI_API_KEY`. Reopen Gemma Live, enable **Google
Search** under **Settings / Web and images**, and click **Apply changes**.
Gemma decides locally when a request needs Google and sends the search query to
SerpApi. Typed and spoken requests use the same search behavior.

Try “What's the latest news about space telescopes?” or “Show me an image of a
printer.” Keep **Floating captions** enabled to see the image in the bubble.
Requests that only ask for a picture display it silently.
The image stays visible through the reply and until the next message or
**Clear conversation**. **Alt+A** hides or restores it with the captions. Source
links appear below the answer in the conversation and in Markdown exports.

### Windows shell access

To let Gemma act on typed or spoken requests, enable **Automatic Windows shell
access** under **Settings / Windows shell** and click **Apply changes**. The
setting starts off and your choice is saved across restarts. When enabled,
Gemma runs commands automatically with your Windows account's permissions.
Try “check my IP address” or “use Command Prompt to show the Windows version.”

Each command starts in your Windows home folder. The conversation shows the
command in teal, its output in green, and errors in red as they arrive.
Markdown exports include these terminal details as text. **Stop reply** stops the running
process tree. General commands time out after 60 seconds. Built-in FFmpeg
splits can run for up to 30 minutes and publish both clips after verification.
Use `--windows-shell` or
`--no-windows-shell` to override the setting for a command-line launch.

**Test microphone** measures three seconds of background noise, then five seconds of
speech. It temporarily pauses listening and restores its previous state when finished or
cancelled. The test does not start the model, send audio to it, or save recordings.
Its sensitivity recommendation enters the settings draft. Choose a **Quick** (0.5 s),
**Natural** (1 s), or **Unhurried** (1.5 s) silence preset, then apply changes.
Tests are unavailable during a reply or service startup. Poor samples show guidance.

While reading older messages, **Jump to latest** returns to the bottom. Streamed updates
change only the active reply, preserving completed Copy buttons and reading position.
**Export** saves the displayed conversation as Markdown, including typed messages,
voice-message placeholders, screen-sharing markers, and incomplete-reply markers.
Exports contain no audio, screenshots, or hidden model context. Nothing is exported automatically.

Errors offer relevant recovery controls such as opening microphone or server settings,
rescanning microphones, reconnecting, or opening diagnostics. Opening Settings does not
apply drafts or restart services.

Window size, position, maximized state, and the **Caption position** preset are saved
alongside preferences. Caption presets use the primary display's available area and keep
captions click-through. Restored windows are clamped to connected displays. Old settings
files remain compatible, and invalid appearance fields do not reset audio preferences.
For a preview that uses no model or microphone, run
`python test_desktop_visuals.py --preview 1` (or add `--settings`).

## Requirements

Windows, Python with Pillow and Tk, llama-server and the Gemma
model files. FFmpeg is required for microphone capture, and ffplay for spoken playback.
Piper and its voice model enable speech; missing voice dependencies
fall back to captions. The supplied defaults match this machine's existing setup.
Install Python dependencies with `python -m pip install -r requirements.txt` if needed.

## Options

- `python launch_gemma.py --check`: inspect the system without starting services.
- `python launch_gemma.py --wait`: open the app without automatically starting services.
- `python launch_gemma.py --terminal`: use the original terminal dashboard. Shortcuts:
  **Enter** starts/retries, **P** pauses/resumes, **C** cancels, and **Q** quits.
  The terminal must remain open while using this mode.
- `python launch_gemma.py --text-only`: start services with listening paused; no microphone required.
- `python launch_gemma.py --port 9090`: use another port for both services.
- `python launch_gemma.py --device "Microphone name"`: select a microphone.
- `python launch_gemma.py --no-overlay`: disable floating captions.
- `python launch_gemma.py --no-tts`: disable speech; replies remain in the window.
- `--overlay`, `--tts`: explicitly enable captions or speech over saved preferences.
- `--silence 0.6`, `--threshold 0.02`: override speech detection settings.
- `--settings-file path`: use a different settings file.
- `python launch_gemma.py --speech-mode full`: wait for the complete answer before
  synthesizing speech. The default, `streamed`, speaks completed phrases while
  the model continues generating. Direct client use accepts the same option.
- `--server`, `--model`, `--mmproj`, `--mtp`, `--piper-path`: override local paths.
- `--ctx`, `--gpu-layers`, `--no-mtp`: tune the existing server configuration.

Direct use remains supported: run `run_server.ps1`, then `python live_gemma.py`.
The client also accepts `--server-url` and `--piper-path`. Direct client and terminal
mode use voice only unless you pass `--screen-sharing`. Desktop mode always starts
with screen sharing off; enable it using the visible toggle. `--captions-only` on
the direct client suppresses the separate floating control panel.

Both launchers explicitly use `--load-mode mmap` without memory locking (the
equivalent of disabling Keep Model in Memory). Windows can still cache model files
in RAM during loading; this setting does not guarantee zero RAM usage. Existing
servers must be restarted to apply the setting.

The microphone stops during generation and playback. Stop reply returns to the previous listening or paused state;
Pause cancels and stays paused. Partial captions are marked incomplete on interruption.
Only completed replies enter conversation history. Current-session media is removed
when its turn expires or the app exits normally; forcibly closing the terminal can
leave files behind. Model conversation history retains at most ten completed turns;
the desktop view retains up to 100 voice and typed messages for reading and copying.
The desktop conversation view is not saved between sessions.

In streamed mode, one phrase can play while the next is synthesized. At most two
completed audio chunks wait for playback; remaining text is retained in order.
Speech splits at sentence boundaries or newlines, with a 180-character target for
long phrases (whole words are preserved). These limits live in `SpeechConfig`.
Short answers without a phrase boundary wait until generation completes.
Cancel/Pause stops both generation and all speech jobs. If generation fails after
speech has started, queued speech stops and captions are marked incomplete; words
already spoken cannot be retracted. An audio failure leaves generation running
and falls back to captions for the rest of that turn.

The controller owns conversation history and turn state. `speech_pipeline.py`
owns segmentation, bounded audio scheduling, and chunk cleanup through injectable
job factories. Generation and playback have independent states; Speaking takes
display priority while both run. The launcher reads JSON events for status,
microphone activity, screen sharing, reply progress, completion, failures, and
clearing. Service supervision and device discovery run outside Tk's main thread,
keeping window controls responsive. Floating captions run in their own process
without a second desktop control panel. Timing events contain only a turn ID,
monotonic timestamp, stage, and optional chunk/outcome fields.

To compare speech scheduling with the installed Piper/ffplay, run
`python benchmark_speech.py --runs 3`. This plays a fixed three-sentence replay in
both modes, excludes one warm-up per mode, and writes `speech-benchmark.json`.
For the full model path, start the local server and use
`python benchmark_speech.py --audio media/test.wav --runs 5`.
This sends the recording and current screen to the local model; it does not open
the microphone. Reports contain timing numbers only. They include median/p95
time to playback launch, total turn time, and the largest gap between playback
processes. Playback launch is not acoustic onset; listen for actual onset and
phrase naturalness, and use more runs for meaningful p95 comparisons. Keep the
model settings and desktop scene stable when comparing model runs.

Run checks with `python -m unittest discover -v`.
Optional desktop window checks, without starting the model or microphone:
`$env:GEMMA_DESKTOP_TESTS='1'; python -m unittest test_desktop_app.WindowTests -v`.
Simulated interface checks, including 100%, 150%, and 200% scaling:
`$env:GEMMA_DESKTOP_TESTS='1'; python -m unittest test_desktop_visuals test_pai_features -v`.
Local model checks (start an owned server if needed and release it afterward):
`$env:GEMMA_MODEL_TESTS='1'; python -m unittest test_desktop_model -v`.
These resample the existing `media/test_speech.wav` recording and test voice-only
and screen-shared requests; the latter captures your current primary screen.
Set `GEMMA_PLAYBACK_TESTS=1` as well to test actual streamed speech playback, or
`GEMMA_DESKTOP_SESSION_TESTS=1` to open the app and briefly test your microphone,
pause/resume, screen controls, and external-server ownership.
Optional desktop/model integration checks (with the server already running):
`$env:GEMMA_INTEGRATION='1'; python -m unittest test_integration -v` in PowerShell.
These briefly open the control panel and send the existing `media/test.wav` plus
a current screenshot to the local model.


### Automatic Parakeet speech recognition with Kokoro replies

The desktop defaults to **Parakeet automatic input** and **Kokoro-82M** replies
(`af_heart`, American English). Select your microphone in Settings, apply changes,
and start the assistant. Speak naturally: the configured silence interval ends
an utterance, Parakeet recognizes it locally, and the transcript is sent to Gemma
automatically. No Ctrl+Space or Enter is needed. Recognized speech appears in the
conversation and Markdown exports. Listening resumes after the spoken reply.

The microphone pauses during transcription, generation, and playback. **Stop reply**,
**Pause listening**, **Clear conversation**, and changing settings cancel pending
recognition; late transcripts cannot be sent. Empty transcripts resume listening
without a model request. Recognition errors leave typed input available. Use
Resume to retry or choose the model file in Settings.

**Settings / Microphone and replies / Voice input** offers:
- `parakeet`: automatic detection with the existing sensitivity, silence, and
  microphone calibration controls.
- `handy`: Handy dictation into the focused message box using its Ctrl+Space
  shortcut; Enter sends. Handy retains its own model and settings.
- `gemma`: the original direct audio workflow without a separate transcript.

Previous version-1 Handy preferences migrate to automatic Parakeet. Other
preferences and window appearance are preserved. Version-2 saves retain explicit
Handy selections. Kokoro and Piper remain selectable for reply voice.

Parakeet defaults to Handy's English-only `parakeet-unified-en-0.6b-Q8_0.gguf`
model (Q8_0, about 731 MB), already cached in this installation's Hugging Face
cache. The settings selector switches between Unified English 0.6B and Parakeet
TDT v2 0.6B; **Choose GGUF file** selects a custom model. The existing TDT v2
model stays available. An explicit missing path produces a recovery message.
The model provides punctuated, capitalized English transcription. See the [Handy model card](https://huggingface.co/handy-computer/parakeet-unified-en-0.6b-gguf).
The local CPU runtime stays loaded in a separate process across normal turns;
cancelling transcription stops that process and the next utterance reloads it.
Handy is not launched or controlled in automatic mode.

The previous `parakeet-tdt-0.6b-v2-Q8_0.gguf` can still be selected manually.
Face cache, without copying or downloading another model. Use **Choose model**
if it moves or is deleted. An explicit missing path produces a recovery message.
The local CPU runtime stays loaded in a separate process across normal turns;
cancelling transcription stops that process and the next utterance reloads it.
Handy is not launched or controlled in automatic mode.

The isolated `.venv-kokoro` environment contains `transcribe-cpp==0.4.1` and its
matching `transcribe-cpp-native==0.4.1` Windows runtime, plus
`kokoro-onnx==0.4.7` and `soundfile==0.14.0`. For a fresh installation, create it
with `python -m venv .venv-kokoro`, then install those pinned packages with its
`Scripts/python -m pip install`. Kokoro needs `kokoro-v1.0.onnx` and
`voices-v1.0.bin` in `voices`, from
https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0.
Missing dependencies produce visible recovery messages; typed input remains
available. Kokoro stays loaded in a dedicated CPU worker across phrases and replies,
including its pronunciation backends. It warms silently when services start or
speech output is enabled. Voice readiness is shown in Settings.

CLI overrides: `--input-source parakeet|handy|gemma`, `--parakeet-model path`,
`--tts-engine kokoro|piper`. Direct-client and terminal defaults remain Gemma/Piper;
the desktop uses Parakeet/Kokoro.

Run `python -m unittest discover` for automated checks. Set
`GEMMA_DESKTOP_TESTS=1` to include simulated desktop checks.
`python verify_parakeet_live.py` explicitly opens the microphone for a brief
capture check and plays three recorded test turns through Parakeet, Gemma and
Kokoro. It records timing measurements in `.verification/parakeet-live.json`,
checks that microphone capture stays stopped during replies, and closes any
server it owns. It does not save microphone audio. The recording replay checks
the full pipeline but does not replace trying spontaneous speech yourself.


### Kokoro voices, previews, and performance

Open **Settings / Microphone and replies** to choose **Kokoro voice** and
**Speaking speed**. The selector lists installed American and British voices,
with Heart first and selected by default. Pace defaults to **1.10**; choices run
from **0.80** to **1.30** in 0.05 steps. British voices use British pronunciation.
Use **Apply changes** to save a voice and speed for replies. Missing saved voices
restore Heart with a notice while preserving your other preferences.

**Preview** plays a fixed sentence using the current voice and speed without
saving them, even before starting the assistant. **Stop preview** cancels it.
Previews are unavailable during replies, calibration, or settings application.
Listening pauses for a preview and returns to its previous state afterward;
preview text never enters conversation history. While running, previews reuse
the assistant's Kokoro worker. Before starting services, the desktop owns a
separate preview worker and closes it before the assistant starts.

The model and pronunciation backends are reused across replies. Synthesis uses
request IDs and temporary output files: cancelled work can finish internally
but cannot publish audio for playback. Timeout/crash recovery retries warm-up
once, then waits for another voice request if initialization keeps failing.
Pipeline queue bounds and Piper remain unchanged. `kokoro_speak.py` remains as
the original one-shot runner for benchmark comparisons.

CLI overrides: `--kokoro-voice af_heart` and `--kokoro-speed 1.10`.
Voice IDs include `af_bella`, `am_michael`, `bf_emma`, and `bm_george`.

Run `python benchmark_kokoro.py` explicitly to benchmark the current CPU with
Gemma. This starts an owned Gemma server if needed, does not open the microphone,
and plays brief old/new timing replays. It tests automatic, 1, 2, 4, and 8 threads
(capped by available logical processors), with one inter-operation thread,
warm-up and at least five samples for each of three phrase lengths, both alone
and during Gemma generation. The fastest eligible configuration must keep median
Gemma generation throughput within 10% of its baseline; otherwise automatic
threading is retained. The result is saved in `.kokoro-tuning.json`, keyed to the
CPU, ONNX Runtime, model identity, and pronunciation implementation. Stale profiles
are ignored. Normal launches do not run benchmarks. The detailed timing report is
`.verification/kokoro-benchmark.json`. Playback timings describe process launch,
not acoustic onset; the small sample p95 is indicative only. Speaking pace is
reported separately from synthesis preparation improvements.


Speech synthesis removes common Markdown formatting from reply phrases, including
bold/italic/strikethrough markers, headings, list markers, link destinations, and
code delimiters. For example, `*Twin Peaks*` is spoken as "Twin Peaks". Chat,
conversation history, exports, and playback captions retain the original reply.
Explicitly escaped symbols, inline code content, filenames, and arithmetic are
preserved. Formatting-only phrases do not create audio jobs. This applies to both
Kokoro and Piper and works with streamed and full-answer speech.
