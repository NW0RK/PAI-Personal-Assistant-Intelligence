import ctypes
from ctypes import wintypes as w
import os
import time
import unittest
from unittest.mock import Mock

from global_shortcut import AltQPress, GlobalStopShortcut, WindowsAPI


class PressTests(unittest.TestCase):
    def test_press_repeats_and_both_release_orders(self):
        for alt_at_release in (False, True):
            press = AltQPress()
            self.assertEqual(press.handle(0x51, True, True, False), (True, True))
            self.assertEqual(press.handle(0x51, True, True, False), (True, False))
            self.assertEqual(press.handle(0x51, False, alt_at_release, False), (True, False))
            self.assertEqual(press.handle(0x51, True, True, False), (True, True))

    def test_other_keys_and_modified_q_pass_through(self):
        press = AltQPress()
        for args in ((0x51, True, False, False), (0x51, True, True, True),
                     (0x51, False, True, False), (0x41, True, True, False)):
            self.assertEqual(press.handle(*args), (False, False))


def fake_api(registered=True, hook=123):
    api = Mock()
    api.user.RegisterHotKey.return_value = registered
    api.user.SetWindowsHookExW.return_value = hook
    api.user.GetMessageW.return_value = 0
    api.user.CallNextHookEx.return_value = 42
    api.callback_type = lambda callback: callback
    api.pressed.side_effect = lambda key: key == 0x12
    return api


class ServiceTests(unittest.TestCase):
    def test_alt_a_uses_own_key_and_triggers_toggle_once_per_press(self):
        api = fake_api()
        toggle = Mock()
        service = GlobalStopShortcut(toggle, api_factory=lambda: api, key=0x41)
        service._run()
        api.user.RegisterHotKey.assert_called_once_with(None, 1, 0x4001, 0x41)
        self.assertIn('Alt+A', service.status)
        self.assertIn('hide/show bubble', service.status)
        service.api = api
        key = w.DWORD(0x41)
        for message in (0x104, 0x104, 0x105):
            self.assertEqual(service._hook(0, message, ctypes.addressof(key)), 1)
        toggle.assert_called_once_with()
        key.value = 0x51
        self.assertEqual(service._hook(0, 0x104, ctypes.addressof(key)), 42)
        toggle.assert_called_once()

    def test_success_and_cleanup(self):
        api = fake_api()
        service = GlobalStopShortcut(Mock(), api_factory=lambda: api)
        service._run()
        self.assertIn('global Stop reply', service.status)
        api.user.RegisterHotKey.assert_called_once_with(None, 1, 0x4001, 0x51)
        api.user.UnhookWindowsHookEx.assert_called_once_with(123)
        api.user.UnregisterHotKey.assert_called_once_with(None, 1)

    def test_conflict_keeps_hook_and_hook_failure_keeps_registration(self):
        for registered, hook, status in ((False, 123, 'reservation failed'),
                                         (True, None, 'interception failed'),
                                         (False, None, 'unavailable')):
            api = fake_api(registered, hook)
            service = GlobalStopShortcut(Mock(), api_factory=lambda: api)
            service._run()
            self.assertIn(status, service.status)
            self.assertEqual(api.user.UnhookWindowsHookEx.call_count, bool(hook))
            self.assertEqual(api.user.UnregisterHotKey.call_count, registered)

    def test_startup_exception_releases_partial_resources(self):
        api = fake_api()
        api.user.SetWindowsHookExW.side_effect = OSError('failed')
        service = GlobalStopShortcut(Mock(), api_factory=lambda: api)
        service._run()
        self.assertTrue(service.ready.is_set())
        self.assertIn('startup failed', service.status)
        api.user.UnregisterHotKey.assert_called_once()

    def test_callback_cancels_once_and_suppresses_release(self):
        service = GlobalStopShortcut(Mock())
        service.api = fake_api()
        key = w.DWORD(0x51)
        address = ctypes.addressof(key)
        for message in (0x104, 0x104, 0x105):
            self.assertEqual(service._hook(0, message, address), 1)
        service.cancel.assert_called_once_with()
        self.assertEqual(service._hook(-1, 0x104, address), 42)
        for modifier in (0x10, 0x11, 0x5B, 0x5C):
            service.api.pressed.side_effect = lambda key, mod=modifier: key in (0x12, mod)
            self.assertEqual(service._hook(0, 0x104, address), 42)
        service.cancel.assert_called_once()

    def test_message_loop_failure_releases_resources(self):
        api = fake_api()
        api.user.GetMessageW.return_value = -1
        service = GlobalStopShortcut(Mock(), api_factory=lambda: api)
        service._run()
        self.assertIn('message loop failed', service.status)
        api.user.UnhookWindowsHookEx.assert_called_once()
        api.user.UnregisterHotKey.assert_called_once()

    def test_registration_fallback_and_no_duplicate_hook_dispatch(self):
        for hook, expected in ((None, 1), (123, 0)):
            api = fake_api(hook=hook)
            def message(pointer, *_):
                msg = ctypes.cast(pointer, ctypes.POINTER(w.MSG)).contents
                msg.message, msg.wParam = 0x312, 1
                return 1
            calls = iter((1, 0))
            def get_message(pointer, *args):
                result = next(calls)
                if result:
                    message(pointer)
                return result
            api.user.GetMessageW.side_effect = get_message
            service = GlobalStopShortcut(Mock(), api_factory=lambda: api)
            service._run()
            self.assertEqual(service.cancel.call_count, expected)

    def test_close_posts_quit_and_is_repeatable(self):
        service = GlobalStopShortcut(Mock())
        service.api, service.thread_id, service.thread = fake_api(), 123, Mock()
        service.close()
        service.close()
        self.assertTrue(service.stopping.is_set())
        service.api.user.PostThreadMessageW.assert_called_with(123, 0x12, 0, 0)


@unittest.skipUnless(os.name == 'nt' and os.environ.get('GEMMA_SHORTCUT_NATIVE_TESTS') == '1',
                     'temporarily focuses a test window and sends keyboard input')
class NativeTests(unittest.TestCase):
    def test_native_install_and_cleanup(self):
        service = GlobalStopShortcut(Mock())
        try:
            service.start()
            self.assertTrue(service.ready.is_set())
            self.assertTrue(service.hook)
        finally:
            service.close()
        self.assertFalse(service.thread.is_alive())
        self.assertIsNone(service.hook)
        self.assertFalse(service.registered)

    def test_foreground_background_minimized_conflict_and_release(self):
        import tkinter as tk
        root = tk.Tk()
        root.title('Gemma shortcut verification')
        root.geometry('400x120')
        root.update()
        api = WindowsAPI()
        user = api.user
        user.keybd_event.argtypes = [w.BYTE, w.BYTE, w.DWORD, ctypes.c_size_t]
        user.SetForegroundWindow.argtypes = [w.HWND]
        received = []
        root.bind('<KeyPress-q>', lambda event: received.append(event.state))
        count = []
        hook_events = []
        service = None
        def pump():
            deadline = time.monotonic() + .12
            while time.monotonic() < deadline:
                root.update()
                time.sleep(.005)
        def key(vk, up=False):
            user.keybd_event(vk, 0, 2 if up else 0, 0)
        def chord():
            key(0x12)
            key(0x51)
            key(0x51)
            key(0x12, True)  # Alt released before Q.
            key(0x51, True)
            pump()
        try:
            # Competing owner deliberately holds the reservation first.
            owns_competitor = bool(user.RegisterHotKey(None, 77, 0x4001, 0x51))
            service = GlobalStopShortcut(lambda: count.append(True))
            original_hook = service._hook
            def observe_hook(code, message, address):
                hook_events.append(message)
                return original_hook(code, message, address)
            service._hook = observe_hook
            service.start()
            self.assertIn('reservation failed', service.status)
            self.assertTrue(service.hook)
            root.focus_force()
            user.SetForegroundWindow(root.winfo_id())
            pump()
            chord()
            if not hook_events:
                self.skipTest('This session does not deliver injected keyboard input to the hook')
            self.assertEqual(len(count), 1)
            self.assertEqual(received, [])
            # Stand-in for another foreground app; service owns no window.
            other = tk.Toplevel(root)
            other.title('Other app shortcut verification')
            other.bind('<KeyPress-q>', lambda event: received.append(event.state))
            other.update()
            other.focus_force()
            pump()
            chord()
            self.assertEqual(len(count), 2)
            root.iconify()
            other.focus_force()
            pump()
            chord()
            self.assertEqual(len(count), 3)
            self.assertEqual(received, [])
            key(0x51)
            key(0x51, True)
            pump()
            self.assertTrue(received, 'ordinary Q must reach the focused window')
            service.close()
            self.assertFalse(service.thread.is_alive())
            user.UnregisterHotKey(None, 77)
            if owns_competitor:
                self.assertTrue(user.RegisterHotKey(None, 78, 0x4001, 0x51))
                user.UnregisterHotKey(None, 78)
            # Verify successful reservation path with the actual Windows API too.
            service = GlobalStopShortcut(lambda: count.append(True))
            service.start()
            self.assertEqual(service.registered, owns_competitor)
            self.assertTrue(service.hook)
            chord()
            self.assertEqual(len(count), 4)
        finally:
            key(0x51, True)
            key(0x12, True)
            if service:
                service.close()
            user.UnregisterHotKey(None, 77)
            user.UnregisterHotKey(None, 78)
            root.destroy()


if __name__ == '__main__':
    unittest.main()
