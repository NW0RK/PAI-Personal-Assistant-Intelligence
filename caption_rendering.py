"""Bounded, supersampled caption layout and cancellable page scheduling."""
import math
import copy
import os
import re
import time

from PIL import Image, ImageDraw, ImageFont, ImageEnhance

# Floating captions have their own palette; the application theme is independent.
CAPTION_COLORS = dict(background='#000000', text='#F5F5F5')
CAPTION_OPACITY = 0.80


class CaptionRenderer:
    def __init__(self, area, pixels_per_point=96 / 72):
        left, top, right, bottom = area
        self.width = max(1, min(640, right - left - 48))
        self.available_width = max(1, right - left - 48)
        self.available_height = max(1, bottom - top - 48)
        self.max_height = max(1, (bottom - top) // 3)
        self.scale = 3
        dpi_scale = pixels_per_point / (96 / 72)
        self.padding = max(1, round(20 * dpi_scale))
        self.radius = max(1, round(16 * dpi_scale))
        size = max(1, round(18 * pixels_per_point * self.scale))
        fonts = [os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts', 'segoeui.ttf'),
                 'segoeui.ttf', 'DejaVuSans.ttf']
        for font in fonts:
            try:
                self.font = ImageFont.truetype(font, size)
                break
            except OSError:
                continue
        else:
            self.font = ImageFont.load_default(size=size)
        ascent, descent = self.font.getmetrics()
        self.line_height = math.ceil((ascent + descent) / self.scale + 5 * dpi_scale)
        self.text_width = max(1, self.width - 2 * self.padding)
        self.lines_per_page = max(1, (self.max_height - 2 * self.padding) // self.line_height)
        self.photo = None

    def with_photo(self, photo, full_reply=False, *, has_text=True):
        layout = copy.copy(self)
        caption_space = self.padding + self.line_height if has_text else 0
        width = max(1, min(1120, self.available_width * 2 // 3) - 2 * self.padding)
        height = max(1, min(720, self.available_height * 2 // 3,
                            self.available_height - 2 * self.padding - caption_space))
        scale = min(width / photo.width, height / photo.height)
        size = tuple(max(1, round(dimension * scale)) for dimension in photo.size)
        layout.photo = photo.resize(size, Image.Resampling.LANCZOS)
        photo_width = layout.photo.width + 2 * self.padding
        layout.width = min(self.available_width, max(self.width, photo_width) if has_text else photo_width)
        layout.text_width = max(1, layout.width - 2 * self.padding)
        layout.max_height = self.available_height if full_reply else min(self.available_height, self.max_height + layout.photo.height)
        layout.lines_per_page = max(1, (layout.max_height - 3 * self.padding - layout.photo.height) // self.line_height)
        return layout

    def fits(self, text):
        return self.font.getlength(text) <= self.text_width * self.scale

    def expanded(self, text):
        """Widen first, then grow vertically, keeping readable overflow pages."""
        layout = copy.copy(self)
        if len(layout.pages(text)) == 1:
            return layout
        # Find the narrowest width that holds the answer at normal caption height.
        low, high = self.width, self.available_width
        while low < high:
            middle = (low + high) // 2
            layout.width = middle
            layout.text_width = max(1, middle - 2 * layout.padding)
            if len(layout.pages(text)) == 1:
                high = middle
            else:
                low = middle + 1
        layout.width = low
        layout.text_width = max(1, low - 2 * layout.padding)
        if len(layout.pages(text)) > 1:
            layout.max_height = self.available_height
            layout.lines_per_page = max(1, (layout.max_height - 2 * layout.padding) // layout.line_height)
        return layout

    def pages(self, text):
        lines = []
        for paragraph in text.strip().split('\n'):
            line = ''
            for word in paragraph.split():
                if line and not self.fits(line + ' ' + word):
                    lines.append(line)
                    line = ''
                # Wrap even URLs and other unbroken tokens without losing text.
                if self.fits(word):
                    line = (line + ' ' + word).strip()
                else:
                    if line:
                        lines.append(line)
                        line = ''
                    for char in word:
                        if line and not self.fits(line + char):
                            lines.append(line)
                            line = ''
                        line += char
            lines.append(line)
        return ['\n'.join(lines[i:i + self.lines_per_page])
                for i in range(0, len(lines), self.lines_per_page)]

    def render(self, page):
        lines = page.split('\n') if page or self.photo is None else []
        offset = self.photo.height + (self.padding if lines else 0) if self.photo else 0
        height = min(self.max_height, 2 * self.padding + offset + self.line_height * len(lines))
        s = self.scale
        image = Image.new('RGB', (self.width * s, height * s), CAPTION_COLORS['background'])
        draw = ImageDraw.Draw(image)
        for index, line in enumerate(lines):
            draw.text((self.padding * s, (self.padding + offset + index * self.line_height) * s),
                      line, font=self.font, fill=CAPTION_COLORS['text'], anchor='lt')
        image = image.resize((self.width, height), Image.Resampling.LANCZOS).convert('RGBA')
        if self.photo:
            image.paste(self.photo, ((self.width - self.photo.width) // 2, self.padding))
        image.putalpha(self.corner_mask(height))
        return image

    def corner_mask(self, height, width=None):
        width = self.width if width is None else width
        s = self.scale
        mask = Image.new('L', (width * s, height * s))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1),
                                              radius=min(self.radius, height / 2) * s, fill=255)
        return mask.resize((width, height), Image.Resampling.LANCZOS)

    def transition_frame(self, source, height, brightness, width=None):
        width = self.width if width is None else width
        frame = Image.new('RGB', (width, height), CAPTION_COLORS['background'])
        frame.paste(ImageEnhance.Brightness(source.convert('RGB')).enhance(brightness), (0, 0))
        frame = frame.convert('RGBA')
        frame.putalpha(self.corner_mask(height, width))
        return frame


class CaptionVisibility:
    """User visibility is independent of speech, paging, and caption lifetime."""
    def __init__(self, display, withdraw):
        self.display_surface, self.withdraw_surface = display, withdraw
        self.image = None
        self.hidden = False
        self.active = False

    def display(self, image):
        self.image, self.active = image, True
        if not self.hidden:
            self.display_surface(image)

    def withdraw(self):
        self.active = False
        self.withdraw_surface()

    def clear(self):
        self.image = None
        self.withdraw()

    def toggle(self):
        if self.active and not self.hidden:
            self.hidden = True
            self.withdraw_surface()
        else:
            self.hidden = False
            if self.image is not None:
                self.active = True
                self.display_surface(self.image)


class CaptionAnimator:
    """Fade text through black while the rounded panel resizes smoothly."""
    duration = .180

    def __init__(self, scheduler, renderer, display, withdraw, clock=time.monotonic):
        self.scheduler, self.renderer = scheduler, renderer
        self.display, self.withdraw, self.clock = display, withdraw, clock
        self.current = self.source = self.target = None
        self.started = 0
        self.timer = None

    @staticmethod
    def ease(value):
        return value * value * (3 - 2 * value)

    def sample(self, progress):
        progress = max(0, min(1, progress))
        height = round(self.source.height + (self.target.height - self.source.height) * self.ease(progress))
        width = round(self.source.width + (self.target.width - self.source.width) * self.ease(progress))
        if progress < .5:
            source, brightness = self.source, 1 - self.ease(progress * 2)
        else:
            source, brightness = self.target, self.ease((progress - .5) * 2)
        return self.renderer.transition_frame(source, height, brightness, width=width)

    def cancel(self):
        if self.timer is not None:
            self.scheduler.after_cancel(self.timer)
            self.timer = None

    def show(self, image):
        now = self.clock()
        if self.timer is not None:
            self.current = self.sample((now - self.started) / self.duration)
        self.cancel()
        if self.current is None:
            self.current = image
            self.display(image)
            return
        self.source, self.target = self.current, image
        self.started = now
        self.tick()

    def tick(self):
        self.timer = None
        progress = (self.clock() - self.started) / self.duration
        self.current = self.target if progress >= 1 else self.sample(progress)
        self.display(self.current)
        if progress < 1:
            self.timer = self.scheduler.after(min(16, max(1, math.ceil((1 - progress) * self.duration * 1000))), self.tick)

    def hide(self):
        self.cancel()
        self.current = self.source = self.target = None
        self.withdraw()


def page_durations(pages, duration=None):
    weights = [max(1, len(re.findall(r'\S+', page))) for page in pages]
    total = sum(weights)
    if duration is None or not math.isfinite(duration) or duration <= 0:
        duration = max(3.0, total / 2.5)
    return [duration * weight / total for weight in weights]


class CaptionPages:
    """A new reply or hide cancels every outstanding page callback."""
    def __init__(self, scheduler, renderer, display, withdraw):
        self.scheduler, self.renderer = scheduler, renderer
        self.display, self.withdraw = display, withdraw
        self.timer = None
        self.photo = None

    def cancel(self):
        if self.timer is not None:
            self.scheduler.after_cancel(self.timer)
            self.timer = None

    def hide(self):
        self.cancel()
        self.photo = None
        self.withdraw()

    def expire(self):
        self.timer = None
        self.withdraw()

    def show(self, text, duration=None, page_duration=None, full_reply=False):
        self.cancel()
        if not text.strip() and self.photo is None:
            self.withdraw()
            return
        if self.photo is not None:
            renderer = self.renderer.with_photo(self.photo, full_reply, has_text=bool(text.strip()))
        else:
            renderer = self.renderer.expanded(text) if full_reply else self.renderer
        pages = renderer.pages(text)
        times = page_durations(pages, page_duration if page_duration is not None else duration)

        def advance(index):
            self.timer = None
            self.display(renderer.render(pages[index]))
            if index + 1 < len(pages):
                self.timer = self.scheduler.after(max(1, round(times[index] * 1000)),
                                                 lambda: advance(index + 1))
            elif duration is not None:
                self.timer = self.scheduler.after(max(1, round(times[index] * 1000)), self.expire)
        advance(0)

    def linger(self, duration):
        self.cancel()
        self.timer = self.scheduler.after(round(duration * 1000), self.expire)
