import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import live_gemma as live
from app_settings import load_preferences, save_preferences
from desktop_app import Conversation, initial_preferences
from launch_gemma import parse_args
import windows_shell as shell


class ShellRoutingTests(unittest.TestCase):
    def test_preference_defaults_saves_and_can_be_overridden(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / "settings.json"
            path.write_text('{"version":2,"preferences":{}}', encoding="utf-8")
            self.assertFalse(load_preferences(path)[0]["windows_shell"])
            save_preferences({"windows_shell": True}, path)
            self.assertTrue(initial_preferences(parse_args(["--settings-file", str(path)]))[0]["windows_shell"])
            args = parse_args(["--settings-file", str(path), "--no-windows-shell"])
            self.assertFalse(initial_preferences(args)[0]["windows_shell"])

    def test_router_sends_current_text_or_audio_and_excludes_image(self):
        image = {"type": "image_url", "image_url": {"url": "file://ignored.jpg"}}
        for part in ({"type": "text", "text": "Show my IP"},
                     {"type": "input_audio", "input_audio": {"url": "file://request.wav"}}):
            with self.subTest(part=part), patch.object(shell, "build_opener") as opener:
                response = opener.return_value.open.return_value.__enter__.return_value
                response.read.return_value = json.dumps({"choices": [{
                    "finish_reason": "stop", "message": {"content": '{"shell":"powershell","command":"ipconfig"}'},
                }]}).encode()
                self.assertEqual(shell.plan_command([part, image], live.SERVER_URL)["command"], "ipconfig")
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(json.loads(request.data)["messages"][-1]["content"], [part])

    def test_split_action_treats_filename_as_data(self):
        plan = shell.validate_plan({"shell": "ffmpeg_split", "command": "Downloads\\Sam's [clip].mp4"})
        self.assertEqual(plan["shell"], "powershell")
        self.assertEqual(plan["timeout"], shell.VIDEO_SPLIT_TIMEOUT)
        self.assertIn("Sam''s [clip].mp4'", plan["command"])
        self.assertIn("Get-Item -LiteralPath", plan["command"])
        self.assertIsNone(shell.validate_plan({"shell": "powershell", "command": "none"}))

    def test_invalid_or_no_plan_preserves_ordinary_reply(self):
        messages = [{"role": "system", "content": live.SYSTEM_PROMPT},
                    {"role": "user", "content": [{"type": "text", "text": "How do I check my IP?"}]}]
        for decision in (None, ValueError("malformed")):
            with self.subTest(decision=decision), patch.multiple(
                shell, plan_command=Mock(return_value=None, side_effect=decision), run_command=Mock(),
            ), patch.object(live, "chat_completion", return_value=("Use ipconfig.", "")):
                live.inference_worker(Mock(), "turn", messages, None, (), live.SERVER_URL, shell_enabled=True)
                shell.run_command.assert_not_called()

    def test_result_reaches_reply_and_survives_reply_failure_in_conversation(self):
        messages = [{"role": "system", "content": live.SYSTEM_PROMPT},
                    {"role": "user", "content": [{"type": "text", "text": "Check my IP"}]}]
        connection = Mock()
        plan = {"shell": "powershell", "command": "ipconfig"}
        result = {"outcome": "success", "exit_code": 0, "stdout": "192.0.2.1", "stderr": ""}
        with patch.object(shell, "plan_command", return_value=plan), \
                patch.object(shell, "run_command", return_value=result) as run, \
                patch.object(live.google_search, "plan_search") as search, \
                patch.object(live, "chat_completion", side_effect=RuntimeError("reply failed")) as reply:
            live.inference_worker(connection, "turn", messages, None, (), live.SERVER_URL, True, True)
        run.assert_called_once()
        search.assert_not_called()
        self.assertIn("192.0.2.1", reply.call_args.args[0][0]["content"])
        conversation = Conversation()
        conversation.handle(dict(event="turn_started", turn_id="turn"))
        for call in connection.send.call_args_list:
            turn_id, kind, payload = call.args[0]
            if kind == "shell":
                conversation.handle(dict(event="shell", turn_id=turn_id, **payload))
        conversation.handle(dict(event="turn_finished", turn_id="turn", complete=False))
        self.assertEqual(conversation.turns["turn"]["shell"], {**plan, **result})

    def test_failed_command_returns_actual_outcome_without_model_claim(self):
        messages = [{"role": "system", "content": live.SYSTEM_PROMPT},
                    {"role": "user", "content": [{"type": "text", "text": "Split the video"}]}]
        plan = {"shell": "powershell", "command": "ffmpeg -bad-option"}
        result = {"outcome": "failed", "exit_code": 1, "stderr": "Invalid option"}
        connection = Mock()
        with patch.object(shell, "plan_command", return_value=plan), \
                patch.object(shell, "run_command", return_value=result), \
                patch.object(live, "chat_completion") as reply:
            live.inference_worker(connection, "turn", messages, None, (), live.SERVER_URL, shell_enabled=True)
        reply.assert_not_called()
        connection.send.assert_any_call(("turn", "shell", {**plan, **result}))
        connection.send.assert_called_with(("turn", "complete", "The command failed with exit code 1. See the terminal details above."))

    def test_video_split_uses_extended_timeout_for_runner_and_watchdog(self):
        messages = [{"role": "system", "content": live.SYSTEM_PROMPT},
                    {"role": "user", "content": [{"type": "text", "text": "Split clip.mp4 in half"}]}]
        plan = shell.validate_plan({"shell": "ffmpeg_split", "command": "clip.mp4"})
        connection = Mock()
        def run(command, started, *, timeout, on_output):
            self.assertEqual(set(command), {"shell", "command"})
            self.assertEqual(timeout, shell.VIDEO_SPLIT_TIMEOUT)
            started()
            on_output({"stdout": "Encoding part 2 of 2"})
            return {"outcome": "timed_out"}
        with patch.object(shell, "plan_command", return_value=plan), patch.object(shell, "run_command", side_effect=run):
            live.inference_worker(connection, "turn", messages, None, (), live.SERVER_URL, shell_enabled=True)
        events = [call.args[0] for call in connection.send.call_args_list if call.args[0][1] == "shell"]
        job = live.InferenceJob.__new__(live.InferenceJob)
        job.turn_id, job.ended, job.shell_timeout = "turn", False, None
        job.connection = Mock()
        job.connection.poll.side_effect = [True, True, False, False]
        job.connection.recv.side_effect = events[:2]
        with patch.object(live.time, "monotonic", return_value=0):
            self.assertEqual(job.poll(), events[:2])
        with patch.object(live.time, "monotonic", return_value=shell.COMMAND_TIMEOUT + 11):
            self.assertEqual(job.poll(), [])


@unittest.skipUnless(os.name == "nt", "Requires Windows")
class WindowsRunnerTests(unittest.TestCase):
    def run_shell(self, name, command, **options):
        return shell.run_command({"shell": name, "command": command}, lambda: None, **options)

    def test_cmd_quoting_pipe_stderr_and_exit(self):
        result = self.run_shell("cmd", 'echo "quoted value" | findstr value & echo error 1>&2 & exit /b 7')
        self.assertEqual(result["exit_code"], 7)
        self.assertIn('"quoted value"', result["stdout"])
        self.assertIn("error", result["stderr"])

    def test_powershell_home_and_output_cap(self):
        result = self.run_shell("powershell", "[Console]::WriteLine((Get-Location).Path); 'a' * 9000")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(Path(result["stdout"].splitlines()[0]), Path.home())
        self.assertEqual(len(result["stdout"]), shell.OUTPUT_LIMIT)
        self.assertTrue(result["stdout_truncated"])

    def test_output_is_available_while_command_runs(self):
        updates = []
        result = self.run_shell("powershell",
            "[Console]::WriteLine('first'); [Console]::Error.WriteLine('warning'); "
            "Start-Sleep -Milliseconds 1000; [Console]::WriteLine('last')",
            on_output=updates.append)
        self.assertEqual(result["exit_code"], 0)
        self.assertTrue(any("first" in update["stdout"] and "last" not in update["stdout"]
                            and "warning" in update["stderr"] for update in updates))
        self.assertIn("last", result["stdout"])

    def test_timeout_terminates_child_process(self):
        result = self.run_shell("powershell",
            "$child = Start-Process powershell.exe '-NoProfile -Command Start-Sleep -Seconds 30' -NoNewWindow -PassThru; "
            "[Console]::WriteLine($child.Id); Wait-Process -Id $child.Id", timeout=3)
        self.assertEqual(result["outcome"], "timed_out")
        pid = int(result["stdout"].splitlines()[0])
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        process = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if process:
            try:
                self.assertEqual(kernel.WaitForSingleObject(process, 1000), 0)
            finally:
                kernel.CloseHandle(process)
        else:
            self.assertEqual(ctypes.get_last_error(), 87)  # The PID no longer exists.
