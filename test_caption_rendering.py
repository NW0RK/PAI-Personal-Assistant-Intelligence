import os
import unittest
from unittest.mock import Mock, patch

from caption_rendering import CaptionAnimator, CaptionPages, CaptionRenderer, CaptionVisibility, page_durations


class VisibilityTests(unittest.TestCase):
    def test_toggle_hides_and_restores_latest_caption_without_stopping_updates(self):
        display, withdraw = Mock(), Mock()
        visibility = CaptionVisibility(display, withdraw)
        visibility.display('Full answer')
        visibility.toggle()
        self.assertTrue(visibility.hidden)
        withdraw.assert_called_once()
        display.reset_mock()
        visibility.display('Updated answer')
        display.assert_not_called()
        visibility.toggle()
        display.assert_called_once_with('Updated answer')
        self.assertFalse(visibility.hidden)

    def test_expiry_retains_text_for_toggle_but_clear_removes_it(self):
        display, withdraw = Mock(), Mock()
        visibility = CaptionVisibility(display, withdraw)
        visibility.display('Answer')
        visibility.toggle()
        visibility.withdraw()
        visibility.toggle()
        display.assert_called_with('Answer')
        visibility.clear()
        display.reset_mock()
        visibility.toggle()
        display.assert_not_called()

    def test_toggle_command_is_sent_to_overlay(self):
        from desktop_overlay import SpeechOverlay
        overlay = SpeechOverlay.__new__(SpeechOverlay)
        overlay._send = Mock()
        overlay.toggle()
        overlay._send.assert_called_once_with(dict(action='toggle'))
from desktop_helpers import caption_geometry


class CaptionLayoutTests(unittest.TestCase):
    def test_full_reply_flag_reaches_overlay_process(self):
        from desktop_overlay import SpeechOverlay
        overlay = SpeechOverlay.__new__(SpeechOverlay)
        overlay._send = Mock()
        overlay.show('Full answer', full_reply=True)
        overlay._send.assert_called_once_with(dict(action='show', text='Full answer',
                                                    duration=None, full_reply=True))

    def test_stopped_reply_widens_to_right_without_losing_text(self):
        area = (0, 0, 1920, 1040)
        renderer = CaptionRenderer(area)
        text = 'A complete answer with enough words to require a wider bubble. ' * 12
        self.assertGreater(len(renderer.pages(text)), 1)
        expanded = renderer.expanded(text)
        self.assertGreater(expanded.width, renderer.width)
        self.assertEqual(len(expanded.pages(text)), 1)
        self.assertEqual(' '.join(expanded.pages(text)[0].split()), ' '.join(text.split()))
        image = expanded.render(expanded.pages(text)[0])
        x, y, width, height = caption_geometry('Top left', *image.size, area)
        self.assertEqual(x, 24)
        self.assertLessEqual(x + width, area[2] - 24)
        self.assertEqual(renderer.width, 640)  # Later spoken captions stay compact.

    def test_expanded_reply_grows_height_and_keeps_screen_overflow_readable(self):
        renderer = CaptionRenderer((0, 0, 1280, 800))
        text = '\n'.join('Line ' + str(n) for n in range(18))
        expanded = renderer.expanded(text)
        self.assertEqual(len(expanded.pages(text)), 1)
        self.assertGreater(expanded.render(expanded.pages(text)[0]).height, renderer.max_height)
        text = 'ExtraordinarilyLongToken' * 500
        expanded = renderer.expanded(text)
        pages = expanded.pages(text)
        self.assertEqual(''.join(''.join(pages).split()), text)
        for page in pages:
            image = expanded.render(page)
            self.assertLessEqual(image.width, 1280 - 48)
            self.assertLessEqual(image.height, 800 - 48)

    def test_rounded_corners_are_transparent_and_antialiased(self):
        for scale in (1, 1.5, 2):
            renderer = CaptionRenderer((0, 0, 1920, 1040), scale * 96 / 72)
            image = renderer.render('Soft corners')
            alpha = image.getchannel('A')
            self.assertEqual(alpha.getpixel((0, 0)), 0)
            self.assertEqual(alpha.getpixel((image.width - 1, image.height - 1)), 0)
            self.assertEqual(alpha.getpixel((image.width // 2, 0)), 255)
            histogram = alpha.crop((0, 0, renderer.radius, renderer.radius)).histogram()
            self.assertTrue(any(histogram[1:255]))
            self.assertEqual(image.getpixel((image.width // 2, 0)), (0, 0, 0, 255))

    def test_scaling_wrapping_and_height_bounds(self):
        samples = ['A short reply.', 'First line.\nSecond line with descenders: gyjp.',
                   'A long reply with readable spacing. ' * 150, 'https://' + 'x' * 400]
        for scale in (1, 1.5, 2):
            renderer = CaptionRenderer((0, 0, 1920, 1040), scale * 96 / 72)
            for text in samples:
                with self.subTest(scale=scale, text=text[:30]):
                    pages = renderer.pages(text)
                    self.assertEqual(''.join(''.join(pages).split()), ''.join(text.split()))
                    for page in pages:
                        image = renderer.render(page)
                        self.assertEqual(image.width, 640)
                        self.assertLessEqual(image.height, 1040 // 3)
                        for line in page.split('\n'):
                            self.assertTrue(renderer.fits(line))

    def test_small_desktop_and_all_positions(self):
        area = (-800, 20, -400, 620)
        renderer = CaptionRenderer(area)
        image = renderer.render(renderer.pages('Long text. ' * 70)[0])
        for position in ('Top left', 'Top right', 'Bottom left', 'Bottom right'):
            x, y, w, h = caption_geometry(position, image.width, image.height, area)
            self.assertGreaterEqual(x, area[0] + 24)
            self.assertGreaterEqual(y, area[1] + 24)
            self.assertLessEqual(x + w, area[2] - 24)
            self.assertLessEqual(y + h, area[3] - 24)

    def test_duration_distributes_audio_time_by_page_word_count(self):
        self.assertEqual(page_durations(['one two', 'three'], 9), [6, 3])
        self.assertEqual(sum(page_durations(['one two', 'three'])), 3)
        self.assertGreater(page_durations(['word'] * 20)[0], 0)


class PageSchedulingTests(unittest.TestCase):
    def test_full_reply_replaces_spoken_pages_and_stays_until_replaced(self):
        renderer = CaptionRenderer((0, 0, 1920, 1040))
        pages = CaptionPages(self.scheduler, renderer, self.display, self.withdraw)
        pages.show('Old caption', duration=8)
        old_timer = pages.timer
        text = 'The full stopped reply appears here. ' * 20
        pages.show(text, full_reply=True)
        self.assertNotIn(old_timer, self.pending)
        self.assertGreater(self.display.call_args.args[0].width, renderer.width)
        self.assertFalse(self.pending)
        pages.show('Next sentence.')
        self.assertEqual(self.display.call_args.args[0].width, renderer.width)

    def setUp(self):
        self.pending = {}
        self.next_id = 0
        self.scheduler = Mock()
        def after(delay, callback):
            self.next_id += 1
            self.pending[self.next_id] = (delay, callback)
            return self.next_id
        self.scheduler.after.side_effect = after
        self.scheduler.after_cancel.side_effect = self.pending.pop
        self.renderer = Mock()
        self.renderer.pages.return_value = ['one two', 'three']
        self.renderer.render.side_effect = lambda page: page
        self.display, self.withdraw = Mock(), Mock()
        self.pages = CaptionPages(self.scheduler, self.renderer, self.display, self.withdraw)

    def fire(self):
        timer = min(self.pending)
        delay, callback = self.pending.pop(timer)
        callback()
        return delay

    def test_spoken_pages_replace_without_withdrawing_and_last_page_stays(self):
        self.pages.show('chunk', page_duration=9)
        self.display.assert_called_with('one two')
        self.assertEqual(self.fire(), 6000)
        self.display.assert_called_with('three')
        self.assertFalse(self.pending)
        self.withdraw.assert_not_called()
        self.pages.linger(8)
        self.assertEqual(self.fire(), 8000)
        self.withdraw.assert_called_once()

    def test_new_chunk_hide_and_empty_text_cancel_old_pages(self):
        for replacement in ('new chunk', ''):
            self.pages.show('old chunk', page_duration=12)
            old_timer = self.pages.timer
            self.pages.show(replacement)
            self.assertNotIn(old_timer, self.pending)
            self.pages.hide()
            self.assertFalse(self.pending)

    def test_explicit_duration_pages_then_hides(self):
        self.pages.show('fallback', duration=9)
        self.assertEqual(self.fire(), 6000)
        self.assertEqual(self.fire(), 3000)
        self.withdraw.assert_called_once()


class AnimationTests(unittest.TestCase):
    def test_width_expands_and_returns_to_normal(self):
        expanded = self.renderer.expanded('A longer answer to show in full. ' * 25)
        wide = expanded.render(expanded.pages('A longer answer to show in full. ' * 25)[0])
        self.animator.show(self.old)
        self.animator.show(wide)
        self.step(.09)
        self.assertGreater(self.animator.current.width, self.old.width)
        self.assertLess(self.animator.current.width, wide.width)
        self.step(.18)
        self.assertIs(self.animator.current, wide)
        self.animator.show(self.old)
        self.step(.36)
        self.assertIs(self.animator.current, self.old)

    def setUp(self):
        self.now = 0
        self.pending = {}
        self.sequence = 0
        self.scheduler = Mock()
        def after(delay, callback):
            self.sequence += 1
            self.pending[self.sequence] = (delay, callback)
            return self.sequence
        self.scheduler.after.side_effect = after
        self.scheduler.after_cancel.side_effect = self.pending.pop
        self.renderer = CaptionRenderer((0, 0, 1920, 1040))
        self.display, self.withdraw = Mock(), Mock()
        self.animator = CaptionAnimator(self.scheduler, self.renderer, self.display,
                                        self.withdraw, clock=lambda: self.now)
        self.old = self.renderer.render('First sentence.')
        self.new = self.renderer.render('Next sentence.\nAnother line.')

    def step(self, elapsed):
        self.now = elapsed
        timer = self.animator.timer
        _, callback = self.pending.pop(timer)
        callback()

    def test_fades_only_text_and_eases_height_with_no_blank_window(self):
        self.animator.show(self.old)
        self.assertIs(self.display.call_args.args[0], self.old)
        self.animator.show(self.new)
        self.step(.09)
        midpoint = self.animator.current
        self.assertEqual(midpoint.height, round((self.old.height + self.new.height) / 2))
        self.assertEqual(midpoint.convert('RGB').getbbox(), None)
        self.assertEqual(midpoint.getpixel((320, 0)), (0, 0, 0, 255))
        self.step(.18)
        self.assertIs(self.animator.current, self.new)
        self.assertFalse(self.pending)
        self.withdraw.assert_not_called()

    def test_rapid_updates_restart_from_current_frame(self):
        self.animator.show(self.old)
        self.animator.show(self.new)
        self.step(.045)
        current = self.animator.current.copy()
        stale = self.animator.timer
        latest = self.renderer.render('Latest sentence.')
        self.animator.show(latest)
        self.assertNotIn(stale, self.pending)
        self.assertEqual(current.tobytes(), self.animator.current.tobytes())
        self.step(.225)
        self.assertEqual(latest.tobytes(), self.animator.current.tobytes())

    def test_hide_cancels_animation_and_next_show_is_immediate(self):
        self.animator.show(self.old)
        self.animator.show(self.new)
        self.animator.hide()
        self.assertFalse(self.pending)
        self.withdraw.assert_called_once()
        self.animator.show(self.new)
        self.assertIs(self.animator.current, self.new)
        self.assertFalse(self.pending)

    def test_page_timing_includes_animation_and_expiry_cancels_both_timers(self):
        pages = CaptionPages(self.scheduler, self.renderer, self.animator.show, self.animator.hide)
        pages.show('First sentence.')
        pages.show('Second sentence.', duration=.1)
        self.assertEqual(sorted(delay for delay, _ in self.pending.values()), [16, 100])
        _, expire = self.pending.pop(pages.timer)
        expire()
        self.assertFalse(self.pending)
        self.assertIsNone(self.animator.current)


@unittest.skipUnless(os.environ.get('GEMMA_DESKTOP_TESTS') == '1', 'opens caption previews')
class CaptionWindowTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows layered popup')
    def test_resizing_and_close_release_native_drawing_resources(self):
        import ctypes
        from ctypes import wintypes as w
        from caption_window import CaptionWindow
        kernel = ctypes.WinDLL('kernel32')
        kernel.GetCurrentProcess.restype = w.HANDLE
        user = ctypes.WinDLL('user32')
        user.GetGuiResources.argtypes = [w.HANDLE, w.DWORD]
        user.GetGuiResources.restype = w.DWORD
        process = kernel.GetCurrentProcess()
        renderer = CaptionRenderer((0, 0, 1920, 1040))
        before = user.GetGuiResources(process, 0)
        surface = CaptionWindow('Top left', lambda: (0, 0, 1920, 1040), exclude_capture=False)
        try:
            for index in range(30):
                surface.display(renderer.render('Caption\n' * (index % 5 + 1)))
            self.assertLessEqual(user.GetGuiResources(process, 0), before + 2)
        finally:
            surface.close()
        self.assertEqual(user.GetGuiResources(process, 0), before)
        surface.close()  # Shutdown cleanup is intentionally idempotent.

    def test_real_window_scaling_bounds_and_click_through(self):
        import ctypes
        import desktop_overlay as overlay
        original = overlay.tk.Tk
        for scale in (1, 1.5, 2):
            errors = []
            def factory():
                root = original()
                root.tk.call('tk', 'scaling', scale * 96 / 72)
                def check():
                    try:
                        area = overlay.work_areas(root)[0]
                        if os.name == 'nt':
                            from ctypes import wintypes as w
                            surface = root.caption_surface
                            user = surface.user
                            user.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
                            user.IsWindowVisible.argtypes = [w.HWND]
                            user.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
                            user.GetForegroundWindow.restype = w.HWND
                            foreground = user.GetForegroundWindow()
                            self.assertTrue(user.IsWindowVisible(surface.hwnd))
                            self.assertFalse(root.winfo_ismapped())
                            style = user.GetWindowLongW(surface.hwnd, -20)
                            self.assertEqual(style & 0x080800A0, 0x080800A0)
                            for position in ('Top left', 'Top right', 'Bottom left', 'Bottom right'):
                                surface.reposition(position)
                                rect = w.RECT()
                                self.assertTrue(user.GetWindowRect(surface.hwnd, ctypes.byref(rect)))
                                expected = caption_geometry(position, *surface.image.size, area)
                                self.assertEqual((rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top), tuple(expected))
                            self.assertLessEqual(surface.image.height, (area[3] - area[1]) // 3)
                            self.assertLessEqual(surface.image.width, 640)
                            surface.hide()
                            self.assertFalse(user.IsWindowVisible(surface.hwnd))
                            surface.display(surface.image)
                            self.assertTrue(user.IsWindowVisible(surface.hwnd))
                            self.assertEqual(user.GetForegroundWindow(), foreground)
                        else:
                            self.assertTrue(root.winfo_ismapped())
                    except Exception as exc:
                        errors.append(exc)
                    finally:
                        root.destroy()
                root.after(150, check)
                return root
            with patch.object(overlay.tk, 'Tk', side_effect=factory):
                overlay.run_overlay(demo=True, captions_only=True)
            if errors:
                raise errors[0]
