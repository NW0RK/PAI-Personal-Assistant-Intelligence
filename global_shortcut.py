"""Best-effort Windows Alt shortcut interception. No Tk calls on hook threads."""
import ctypes
from ctypes import wintypes as w
import os
import threading


class AltQPress:
    """Track an intercepted letter through repeat and either release order."""
    def __init__(self, key=0x51):
        self.captured = False
        self.key = key

    def handle(self, key, down, alt, other_modifier):
        if key != self.key:
            return False, False
        if self.captured:
            if not down:
                self.captured = False
            return True, False
        if down and alt and not other_modifier:
            self.captured = True
            return True, True
        return False, False


class WindowsAPI:
    def __init__(self):
        self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, w.WPARAM, w.LPARAM)
        self.user.SetWindowsHookExW.argtypes = [ctypes.c_int, self.callback_type, w.HINSTANCE, w.DWORD]
        self.user.SetWindowsHookExW.restype = w.HANDLE
        self.user.CallNextHookEx.argtypes = [w.HANDLE, ctypes.c_int, w.WPARAM, w.LPARAM]
        self.user.CallNextHookEx.restype = ctypes.c_ssize_t
        self.user.UnhookWindowsHookEx.argtypes = [w.HANDLE]
        self.user.RegisterHotKey.argtypes = [w.HWND, ctypes.c_int, w.UINT, w.UINT]
        self.user.UnregisterHotKey.argtypes = [w.HWND, ctypes.c_int]
        self.user.GetMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
        self.user.GetMessageW.restype = w.BOOL
        self.user.PeekMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]
        self.user.PostThreadMessageW.argtypes = [w.DWORD, w.UINT, w.WPARAM, w.LPARAM]
        self.user.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.user.GetAsyncKeyState.restype = ctypes.c_short
        self.kernel.GetModuleHandleW.argtypes = [w.LPCWSTR]
        self.kernel.GetModuleHandleW.restype = w.HMODULE
        self.kernel.GetCurrentThreadId.restype = w.DWORD

    def pressed(self, key):
        return bool(self.user.GetAsyncKeyState(key) & 0x8000)


class GlobalStopShortcut:
    def __init__(self, cancel, *, api_factory=WindowsAPI, key=0x51):
        self.cancel = cancel
        self.key = key
        self.api_factory = api_factory
        self.ready = threading.Event()
        self.stopping = threading.Event()
        self.thread = None
        self.thread_id = None
        self.api = None
        self.status = ''
        self.press = AltQPress(key)
        self.hook = None
        self.registered = False

    @property
    def status(self):
        if self.key == 0x41:
            return self._status.replace('Alt+Q', 'Alt+A').replace('Use Stop reply or Esc.',
                'Use Captions in Settings.').replace('Stop reply', 'hide/show bubble')
        return self._status

    @status.setter
    def status(self, value):
        self._status = value

    def start(self):
        if os.name != 'nt':
            self.status = 'Global Alt+Q is available on Windows only.'
            return
        self.thread = threading.Thread(target=self._run, name=f'Alt+{chr(self.key)} shortcut', daemon=True)
        self.thread.start()
        self.ready.wait(2)
        if not self.ready.is_set():
            self.status = 'Alt+Q shortcut startup is delayed.'

    def _hook(self, code, message, address):
        if code >= 0 and message in (0x100, 0x101, 0x104, 0x105):
            try:
                key = ctypes.cast(address, ctypes.POINTER(w.DWORD)).contents.value
                suppress, trigger = self.press.handle(
                    key, message in (0x100, 0x104), self.api.pressed(0x12),
                    any(self.api.pressed(k) for k in (0x10, 0x11, 0x5B, 0x5C)))
                if trigger and not self.stopping.is_set():
                    self.cancel()
                if suppress:
                    return 1
            except Exception:
                # Never let a Python callback exception corrupt keyboard delivery.
                pass
        return self.api.user.CallNextHookEx(self.hook, code, message, address)

    def _run(self):
        try:
            self.api = self.api_factory()
            user = self.api.user
            self.thread_id = self.api.kernel.GetCurrentThreadId()
            msg = w.MSG()
            user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # Create thread queue.
            self.registered = bool(user.RegisterHotKey(None, 1, 0x0001 | 0x4000, self.key))
            self.callback = self.api.callback_type(self._hook)  # Retain for hook lifetime.
            self.hook = user.SetWindowsHookExW(13, self.callback, self.api.kernel.GetModuleHandleW(None), 0)
            if self.hook and self.registered:
                self.status = 'Alt+Q: global Stop reply; blocking other apps is best effort.'
            elif self.hook:
                self.status = 'Alt+Q: interception active; Windows reservation failed. Blocking is best effort.'
            elif self.registered:
                self.status = 'Alt+Q: reserved, but stronger interception failed. Other apps may still react.'
            else:
                self.status = 'Alt+Q unavailable: reservation and keyboard interception failed. Use Stop reply or Esc.'
            self.ready.set()
            while not self.stopping.is_set():
                result = user.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result == -1:
                    self.status = 'Alt+Q stopped: Windows message loop failed. Use Stop reply or Esc.'
                    break
                if result == 0:
                    break
                # A captured Q never reaches hotkey translation. Ignore any stale
                # WM_HOTKEY while hooking, so a press cannot cancel twice.
                if msg.message == 0x312 and msg.wParam == 1 and not self.hook:
                    self.cancel()
        except Exception:
            self.status = 'Alt+Q unavailable: shortcut startup failed. Use Stop reply or Esc.'
        finally:
            if self.api:
                if self.hook:
                    self.api.user.UnhookWindowsHookEx(self.hook)
                    self.hook = None
                if self.registered:
                    self.api.user.UnregisterHotKey(None, 1)
                    self.registered = False
            self.ready.set()

    def close(self):
        self.stopping.set()
        if self.api and self.thread_id and self.thread and self.thread.is_alive():
            self.api.user.PostThreadMessageW(self.thread_id, 0x12, 0, 0)
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=2)
