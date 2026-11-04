"""Windows caption surface: premultiplied alpha, no activation or hit testing.

Tk owns the thread/message loop, but never paints this native layered popup.
"""
import ctypes as c
from ctypes import wintypes as w

from caption_rendering import CAPTION_OPACITY
from desktop_helpers import caption_geometry


class BitmapInfo(c.Structure):
    _fields_ = [('size', w.DWORD), ('width', w.LONG), ('height', w.LONG),
                ('planes', w.WORD), ('bits', w.WORD), ('compression', w.DWORD),
                ('image_size', w.DWORD), ('xppm', w.LONG), ('yppm', w.LONG),
                ('used', w.DWORD), ('important', w.DWORD)]


class Blend(c.Structure):
    _fields_ = [('op', w.BYTE), ('flags', w.BYTE), ('opacity', w.BYTE), ('alpha', w.BYTE)]


class CaptionWindow:
    def __init__(self, position, area, exclude_capture=True):
        self.position, self.area = position, area
        self.user = c.WinDLL('user32', use_last_error=True)
        self.gdi = c.WinDLL('gdi32', use_last_error=True)
        signatures = [
            (self.user.CreateWindowExW, w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
             c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p]),
            (self.user.UpdateLayeredWindow, w.BOOL, [w.HWND, w.HDC, c.POINTER(w.POINT),
             c.POINTER(w.SIZE), w.HDC, c.POINTER(w.POINT), w.DWORD, c.POINTER(Blend), w.DWORD]),
            (self.user.ShowWindow, w.BOOL, [w.HWND, c.c_int]),
            (self.user.SetWindowPos, w.BOOL, [w.HWND, w.HWND, c.c_int, c.c_int,
                                             c.c_int, c.c_int, w.UINT]),
            (self.user.DestroyWindow, w.BOOL, [w.HWND]),
            (self.user.SetWindowDisplayAffinity, w.BOOL, [w.HWND, w.DWORD]),
            (self.gdi.CreateCompatibleDC, w.HDC, [w.HDC]),
            (self.gdi.CreateDIBSection, w.HBITMAP, [w.HDC, c.POINTER(BitmapInfo), w.UINT,
             c.POINTER(c.c_void_p), w.HANDLE, w.DWORD]),
            (self.gdi.SelectObject, w.HANDLE, [w.HDC, w.HANDLE]),
            (self.gdi.DeleteObject, w.BOOL, [w.HANDLE]),
            (self.gdi.DeleteDC, w.BOOL, [w.HDC]),
        ]
        for function, result, arguments in signatures:
            function.restype, function.argtypes = result, arguments
        # LAYERED | TOPMOST | NOACTIVATE | TRANSPARENT | TOOLWINDOW.
        self.hwnd = self.user.CreateWindowExW(0x080800A8, 'STATIC', 'Gemma Live captions',
            0x80000000, 0, 0, 1, 1, None, None, None, None)
        if not self.hwnd:
            raise c.WinError(c.get_last_error())
        self.dc = self.bitmap = self.original = None
        self.bits = c.c_void_p()
        self.size = None
        self.image = None
        self.visible = False
        if exclude_capture:
            self.user.SetWindowDisplayAffinity(self.hwnd, 0x11)

    def release_buffer(self):
        if self.dc:
            if self.original:
                self.gdi.SelectObject(self.dc, self.original)
            if self.bitmap:
                self.gdi.DeleteObject(self.bitmap)
            self.gdi.DeleteDC(self.dc)
        self.dc = self.bitmap = self.original = None
        self.size = None

    def display(self, image):
        if image.size != self.size:
            self.release_buffer()
            self.dc = self.gdi.CreateCompatibleDC(None)
            if not self.dc:
                raise c.WinError(c.get_last_error())
            info = BitmapInfo(c.sizeof(BitmapInfo), image.width, -image.height, 1, 32)
            self.bitmap = self.gdi.CreateDIBSection(self.dc, c.byref(info), 0,
                                                  c.byref(self.bits), None, 0)
            if not self.bitmap:
                self.release_buffer()
                raise c.WinError(c.get_last_error())
            self.original = self.gdi.SelectObject(self.dc, self.bitmap)
            self.size = image.size
        pixels = image.convert('RGBa').tobytes('raw', 'BGRa')
        c.memmove(self.bits, pixels, len(pixels))
        x, y, width, height = caption_geometry(self.position, *image.size, self.area())
        destination, size, origin = w.POINT(x, y), w.SIZE(width, height), w.POINT(0, 0)
        blend = Blend(0, 0, round(255 * CAPTION_OPACITY), 1)
        if not self.user.UpdateLayeredWindow(self.hwnd, None, c.byref(destination), c.byref(size),
                self.dc, c.byref(origin), 0, c.byref(blend), 2):
            raise c.WinError(c.get_last_error())
        self.image = image
        if not self.visible:
            # Raise above other topmost surfaces without taking keyboard focus.
            if not self.user.SetWindowPos(self.hwnd, w.HWND(-1), 0, 0, 0, 0, 0x53):
                raise c.WinError(c.get_last_error())
            self.visible = True

    def reposition(self, position):
        self.position = position
        if self.visible:
            self.display(self.image)

    def hide(self):
        self.user.ShowWindow(self.hwnd, 0)
        self.visible = False

    def close(self):
        if self.hwnd:
            self.user.DestroyWindow(self.hwnd)
            self.hwnd = None
        self.release_buffer()
