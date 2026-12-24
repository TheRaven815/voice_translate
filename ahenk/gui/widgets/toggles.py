"""Çizilen denetimler: tema anahtarı, onay kutusu ve seviye kaydırıcısı."""

from __future__ import annotations

import contextlib
import functools
import math
import tkinter as tk

from ahenk.gui.theme import C, px, ui_scale
from ahenk.gui.widgets.controls import (
    _blend_rgb,
    _capsule_coverage,
    _circle_coverage,
    _encode_rgb_png_b64,
    _hex_rgb,
    _rounded_rect_coverage,
    _segment_distance,
    bind_activation,
    mix,
)

_SUN_RAYS = tuple(
    (4.1 * math.cos(a), 4.1 * math.sin(a), 6.1 * math.cos(a), 6.1 * math.sin(a))
    for a in (math.radians(i * 45) for i in range(8))
)


@functools.lru_cache(maxsize=2048)
def _sun_coverage(x: float, y: float, cx: float, cy: float, s: float) -> float:
    sun = _circle_coverage(x, y, cx, cy, 2.35 * s)
    for x1, y1, x2, y2 in _SUN_RAYS:
        sun = max(sun, _capsule_coverage(x, y, cx + x1 * s, cy + y1 * s, cx + x2 * s, cy + y2 * s, 0.6 * s))
    return sun


@functools.lru_cache(maxsize=4)
def _switch_track(w, h, s, bg, line, track):
    pixels = []
    for py in range(h):
        for col in range(w):
            x, y = col + 0.5, py + 0.5
            outer = _rounded_rect_coverage(x, y, s, s, w - s, h - s, 11 * s)
            inner = _rounded_rect_coverage(x, y, s + 1, s + 1, w - s - 1, h - s - 1, 11 * s - 1)
            pixels.append(_blend_rgb(_blend_rgb(bg, line, outer), track, inner))
    return pixels


class ThemeSwitch(tk.Canvas):
    """Kenar yumuşatmalı güneş/ay tema anahtarı."""

    W, H = 44, 24
    _STEPS = 6
    _DELAY_MS = 16

    def __init__(self, master, command, *, bg: str | None = None):
        self._bg = bg or C.rail
        super().__init__(
            master,
            width=px(self.W),
            height=px(self.H),
            bg=self._bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self._focused = False
        self._command = command
        self._anim_after: str | None = None
        self._image: tk.PhotoImage | None = None
        self._frames: dict[tuple, tk.PhotoImage] = {}
        self._image_id = self.create_image(0, 0, anchor=tk.NW)
        # 0.0 = koyu (top solda), 1.0 = açık (top sağda)
        self._pos = 1.0 if C.current == "light" else 0.0
        self.bind("<Button-1>", lambda _e: self._command())
        self.bind("<Enter>", lambda _e: self._draw(hover=True))
        self.bind("<Leave>", lambda _e: self._draw(hover=False))
        self.bind("<FocusIn>", lambda _e: self._set_focused(True))
        self.bind("<FocusOut>", lambda _e: self._set_focused(False))
        bind_activation(self, lambda: self._command())
        self._draw()

    def _set_focused(self, focused: bool) -> None:
        self._focused = focused
        self._draw()

    def rescale(self) -> None:
        super().configure(width=px(self.W), height=px(self.H))
        self._frames.clear()
        self._draw()

    def configure(self, cnf=None, **kw):  # noqa: A003
        bg = kw.pop("bg", None)
        if isinstance(cnf, dict):
            bg = cnf.pop("bg", bg)
            kw = {**cnf, **kw}
        if bg is not None:
            self._bg = bg
            super().configure(bg=bg)
            self._draw()
        if kw:
            super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "bg":
            return self._bg
        return super().cget(key)

    def _target(self) -> float:
        return 1.0 if C.current == "light" else 0.0

    def sync(self, animate: bool = True) -> None:
        """Mevcut tema konumuna getirir; tema değişiminde animasyonla kayar."""
        target = self._target()
        if self._anim_after is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._anim_after)
            self._anim_after = None
        if not animate or abs(target - self._pos) < 1e-6:
            self._pos = target
            self._draw()
            return
        step = (target - self._pos) / self._STEPS

        def _tick(remaining: int) -> None:
            self._anim_after = None
            if remaining <= 1:
                self._pos = self._target()
                self._draw()
                return
            self._pos += step
            self._draw()
            self._anim_after = self.after(self._DELAY_MS, lambda: _tick(remaining - 1))

        self._anim_after = self.after(self._DELAY_MS, lambda: _tick(self._STEPS))

    def update_theme(self) -> None:
        super().configure(bg=self._bg)
        self._draw()

    def destroy(self):
        if self._anim_after is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(self._anim_after)
            self._anim_after = None
        self._image = None
        self._frames.clear()
        super().destroy()

    def _draw(self, hover: bool = False) -> None:
        key = (C.current, self._bg, round(self._pos, 6), hover, self._focused)
        image = self._frames.get(key)
        if image is None:
            image = self._render(hover)
            # Hızlı yön değişiminde ara karelerin sınırsız birikmesini önle.
            if len(self._frames) >= 32:
                self._frames.pop(next(iter(self._frames)))
            self._frames[key] = image
        if image is not self._image:
            self.itemconfigure(self._image_id, image=image)
            self._image = image

    def _render(self, hover: bool) -> tk.PhotoImage:
        w, h, s = px(self.W), px(self.H), ui_scale()
        track = mix(C.hover, C.text, 0.10 if hover else 0.03)
        colors = {
            "bg": _hex_rgb(self._bg),
            "line": _hex_rgb(C.accent if self._focused else C.line),
            "track": _hex_rgb(track),
            "shadow": _hex_rgb("#000000"),
            "knob": _hex_rgb(C.panel if C.current == "light" else C.fill),
            "glyph": _hex_rgb(C.accent if C.current == "light" else "#202226"),
        }
        knob_r = 8.5 * s
        x_min, x_max = 12.0 * s, w - 12.0 * s
        cx = x_min + (x_max - x_min) * self._pos
        cy = h / 2
        moon_alpha, sun_alpha = 1.0 - self._pos, self._pos
        base = _switch_track(w, h, s, colors["bg"], colors["line"], colors["track"])
        rows = bytearray()

        for py in range(h):
            rows.append(0)
            y = py + 0.5
            for col in range(w):
                x = col + 0.5
                color = base[py * w + col]
                dx, dy = abs(x - cx), abs(y - cy)
                if dx <= 8.9 * s + 0.5 and dy <= 9.7 * s + 0.5:
                    shadow = _circle_coverage(x, y, cx, cy + 0.8 * s, knob_r + 0.4 * s)
                    color = _blend_rgb(color, colors["shadow"], shadow * (0.12 if C.current == "light" else 0.22))
                    color = _blend_rgb(color, colors["knob"], _circle_coverage(x, y, cx, cy, knob_r))
                if moon_alpha and dx < 6 * s and dy < 6 * s:
                    outer = _circle_coverage(x, y, cx - 0.4 * s, cy, 5.0 * s)
                    bite = _circle_coverage(x, y, cx + 2.1 * s, cy - 1.4 * s, 4.5 * s)
                    color = _blend_rgb(color, colors["glyph"], outer * (1.0 - bite) * moon_alpha)
                if sun_alpha and dx < 7.2 * s and dy < 7.2 * s:
                    sun = _sun_coverage(x, y, cx, cy, s)
                    color = _blend_rgb(color, colors["glyph"], sun * sun_alpha)
                rows.extend(color)
        return tk.PhotoImage(master=self, data=_encode_rgb_png_b64(w, h, bytes(rows)))


@functools.lru_cache(maxsize=64)
def _render_check_toggle_png(
    size: int, s: float, checked: bool, bg_hex: str, fill_hex: str, outline_hex: str, ink_hex: str
) -> str:
    bg_rgb = _hex_rgb(bg_hex)
    fill_rgb = _hex_rgb(fill_hex)
    outline_rgb = _hex_rgb(outline_hex)
    ink_rgb = _hex_rgb(ink_hex)
    cx = cy = size / 2.0
    rows = bytearray()
    for py in range(size):
        rows.append(0)
        y = py + 0.5
        for col in range(size):
            x = col + 0.5
            outer = _rounded_rect_coverage(x, y, 2 * s, 2 * s, size - 2 * s, size - 2 * s, 3 * s)
            if checked:
                color = _blend_rgb(bg_rgb, fill_rgb, outer)
                d = min(
                    _segment_distance(x, y, cx - 3.7 * s, cy + 0.2 * s, cx - 1.2 * s, cy + 2.7 * s),
                    _segment_distance(x, y, cx - 1.2 * s, cy + 2.7 * s, cx + 3.7 * s, cy - 2.7 * s),
                )
                check = max(0.0, min(1.0, 0.92 * s + 0.5 - d))
                color = _blend_rgb(color, ink_rgb, check * outer)
            else:
                edge = 3.25 * s
                inner = _rounded_rect_coverage(x, y, edge, edge, size - edge, size - edge, 1.75 * s)
                color = _blend_rgb(bg_rgb, outline_rgb, outer)
                color = _blend_rgb(color, bg_rgb, inner)
            rows.extend(color)
    return _encode_rgb_png_b64(size, size, bytes(rows))


def _merge_ranges(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    valid = sorted((a, b) for a, b in intervals if a < b)
    if not valid:
        return []
    merged = [valid[0]]
    for a, b in valid[1:]:
        prev_a, prev_b = merged[-1]
        if a <= prev_b:
            merged[-1] = (prev_a, max(prev_b, b))
        else:
            merged.append((a, b))
    return merged


@functools.lru_cache(maxsize=256)
def _render_level_slider_png(
    width: int,
    height: int,
    left: float,
    right: float,
    knob_x: float,
    bg_hex: str,
    track_hex: str,
    fill_hex: str,
    knob_fill_hex: str,
    enabled: bool,
    hover: bool,
    light: bool,
    s: float = 1.0,
) -> str:
    bg_rgb = _hex_rgb(bg_hex)
    track_rgb = _hex_rgb(track_hex)
    fill_rgb = _hex_rgb(fill_hex)
    knob_fill_rgb = _hex_rgb(knob_fill_hex)
    bg_px = bytes(bg_rgb)
    track_px = bytes(track_rgb)
    fill_px = bytes(fill_rgb)

    cy = height / 2.0
    track_r = 2.0 * s
    knob_r = ((7.0 if hover else 6.5) if enabled else 6.0) * s
    inner_r = knob_r - 1.75 * s
    shadow_a = (0.12 if light else 0.24) if enabled else 0.08
    has_fill = knob_x > left + 0.5

    sdf_ranges = _merge_ranges([
        (0, min(width, math.ceil(left + track_r + 1.0))),
        (max(0, math.floor(right - track_r - 1.0)), width),
        (max(0, math.floor(knob_x - knob_r - 2 * s)), min(width, math.ceil(knob_x + knob_r + 2 * s))),
    ])

    y_top = cy - knob_r - 2 * s
    y_bot = cy + knob_r + 2.5 * s
    full_bg_row = b"\x00" + bg_px * width
    rows = bytearray()

    for py in range(height):
        y = py + 0.5
        if y < y_top or y > y_bot:
            rows.extend(full_bg_row)
            continue

        rows.append(0)
        on_straight_track = abs(y - cy) <= track_r - 0.5
        row_track_cov = max(0.0, min(1.0, track_r + 0.5 - abs(y - cy)))
        cursor = 0

        for seg_start, seg_end in sdf_ranges:
            if cursor < seg_start:
                span_len = seg_start - cursor
                if on_straight_track:
                    px_bytes = fill_px if (has_fill and (cursor + 0.5) < knob_x) else track_px
                    rows.extend(px_bytes * span_len)
                elif row_track_cov > 0.0:
                    c = _blend_rgb(bg_rgb, track_rgb, row_track_cov)
                    if has_fill and (cursor + 0.5) < knob_x:
                        c = _blend_rgb(c, fill_rgb, row_track_cov)
                    rows.extend(bytes(c) * span_len)
                else:
                    rows.extend(bg_px * span_len)

            for col in range(seg_start, seg_end):
                x = col + 0.5
                color = bg_rgb
                track_cov = _capsule_coverage(x, y, left, cy, right, cy, track_r)
                if track_cov > 0.0:
                    color = _blend_rgb(color, track_rgb, track_cov)
                if has_fill:
                    fill_cov = _capsule_coverage(x, y, left, cy, knob_x, cy, track_r)
                    if fill_cov > 0.0:
                        color = _blend_rgb(color, fill_rgb, fill_cov)
                shadow_cov = _circle_coverage(x, y, knob_x, cy + 0.8 * s, knob_r + 0.4 * s)
                if shadow_cov > 0.0:
                    color = _blend_rgb(color, (0, 0, 0), shadow_cov * shadow_a)
                knob_cov = _circle_coverage(x, y, knob_x, cy, knob_r)
                if knob_cov > 0.0:
                    color = _blend_rgb(color, fill_rgb, knob_cov)
                inner_cov = _circle_coverage(x, y, knob_x, cy, inner_r)
                if inner_cov > 0.0:
                    color = _blend_rgb(color, knob_fill_rgb, inner_cov)
                rows.extend(color)
            cursor = seg_end

        if cursor < width:
            span_len = width - cursor
            if on_straight_track:
                px_bytes = fill_px if (has_fill and (cursor + 0.5) < knob_x) else track_px
                rows.extend(px_bytes * span_len)
            elif row_track_cov > 0.0:
                c = _blend_rgb(bg_rgb, track_rgb, row_track_cov)
                if has_fill and (cursor + 0.5) < knob_x:
                    c = _blend_rgb(c, fill_rgb, row_track_cov)
                rows.extend(bytes(c) * span_len)
            else:
                rows.extend(bg_px * span_len)

    return _encode_rgb_png_b64(width, height, bytes(rows))


class CheckToggle(tk.Frame):
    """Kutu her zaman görünür.

    Windows temalı Checkbutton, özel zeminde normal halde kutuyu çizmez;
    kare yalnız hover'da çıkar. Tik de sistemin siyah boyasıyla koyu selectcolor'da kaybolur.
    """

    BOX = 14

    def __init__(self, master, text, variable, command, *, font, bg, fg):
        super().__init__(
            master, bg=bg, highlightthickness=1, highlightbackground=bg, highlightcolor=C.accent,
            bd=0, cursor="hand2", takefocus=1,
        )
        self._text = text
        self._var = variable
        self._command = command
        self._fg = fg
        self._bg = bg
        self._hover = False
        self._image: tk.PhotoImage | None = None
        self._render_key: tuple | None = None
        self._box = tk.Canvas(
            self,
            width=px(self.BOX + 4),
            height=px(self.BOX + 4),
            bg=bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._box.pack(side=tk.LEFT, padx=px((0, 8)), pady=px(3))
        self._label = tk.Label(
            self, text=text, font=font, fg=fg, bg=bg, anchor="w", justify="left", cursor="hand2",
        )
        self._label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        for widget in (self, self._box, self._label):
            widget.bind("<Button-1>", self._on_click)
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
        bind_activation(self, self.invoke)
        self.bind("<FocusOut>", lambda _e: super(CheckToggle, self).configure(highlightcolor=C.accent))
        self._trace = variable.trace_add("write", self._on_var)
        self._draw()

    def destroy(self):
        with contextlib.suppress(tk.TclError, ValueError):
            self._var.trace_remove("write", self._trace)
        self._image = None
        self._render_key = None
        self._var = None
        super().destroy()

    def invoke(self):
        self._var.set(not bool(self._var.get()))
        if self._command:
            self._command()

    def indicator_outline(self) -> str:
        return self._outline_color()

    def indicator_fill(self) -> str:
        return C.accent if self._checked() else self._bg

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "bg":
            return self._bg
        if key == "fg":
            return self._fg
        return super().cget(key)

    def configure(self, cnf=None, **kw):  # noqa: A003
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        text = kw.pop("text", None)
        fg = kw.pop("fg", None)
        bg = kw.pop("bg", None)
        if text is not None:
            self._text = text
            self._label.configure(text=text)
        if fg is not None:
            self._fg = fg
        if bg is not None:
            self._bg = bg
            if fg is None:
                self._fg = C.text
            super().configure(bg=bg, highlightbackground=bg, highlightcolor=C.accent)
            self._box.configure(bg=bg)
            self._label.configure(bg=bg)
        if text is not None or fg is not None or bg is not None:
            self._draw()
        if kw:
            super().configure(**kw)

    config = configure

    def _checked(self) -> bool:
        try:
            return bool(self._var.get())
        except tk.TclError:
            return False

    def _outline_color(self) -> str:
        # Hover yalnız koyulaştırır. Kutu dinlenirken de panelden ayrılır.
        return mix(self._bg, C.text, 0.78 if self._hover else 0.55)

    def rescale(self) -> None:
        self._box.configure(width=px(self.BOX + 4), height=px(self.BOX + 4))
        self._draw()

    def _on_click(self, _event=None):
        try:
            super().configure(highlightcolor=self._bg)  # Halka yalnız klavyeyle gelen odakta.
            self.focus_set()
        except tk.TclError:
            pass
        self.invoke()
        return "break"

    def _on_enter(self, _event=None):
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None):
        if self._pointer_inside():
            return
        self._hover = False
        self._draw()

    def _pointer_inside(self) -> bool:
        try:
            widget = self.winfo_containing(*self.winfo_pointerxy())
        except tk.TclError:
            return False
        while widget is not None:
            if widget == self:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _on_var(self, *_args):
        try:
            if self.winfo_exists():
                self._draw()
        except tk.TclError:
            pass

    def _draw(self) -> None:
        box = self._box
        box.configure(bg=self._bg)
        self._label.configure(fg=self._fg, bg=self._bg)
        checked = self._checked()
        fill = mix(C.accent, C.fill_hover, 0.14) if (checked and self._hover) else C.accent
        outline = self._outline_color()
        ink = C.fill_fg
        size = px(self.BOX + 4)
        key = (size, checked, self._bg, fill, outline, ink)
        if key != self._render_key or self._image is None:
            data = _render_check_toggle_png(size, ui_scale(), checked, self._bg, fill, outline, ink)
            image = tk.PhotoImage(master=box, data=data)
            self._image = image
            self._render_key = key
            box.delete("all")
            box.create_image(0, 0, image=image, anchor=tk.NW)


class LevelSlider(tk.Canvas):
    """İnce yuvarlak yüzde kaydırıcı. Windows Scale oluğu temayı ezer."""

    H = 22

    def __init__(self, master, variable, command, *, from_=0, to=100, bg=None):
        self._bg = bg or C.panel
        self._var = variable
        self._command = command
        self._from = int(from_)
        self._to = int(to)
        self._state = tk.NORMAL
        self._hover = False
        self._focused = self._clicked = False
        self._image: tk.PhotoImage | None = None
        self._render_key: tuple | None = None
        super().__init__(
            master,
            width=px(160),
            height=px(self.H),
            bg=self._bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self._trace = variable.trace_add("write", self._on_var)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", lambda _e: self._release_drag())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Left>", lambda _e: self._nudge(-1))
        self.bind("<Right>", lambda _e: self._nudge(1))
        self.bind("<FocusIn>", lambda _e: self._set_focused(not self._clicked))
        self.bind("<FocusOut>", lambda _e: self._set_focused(False))
        self._draw()

    def _set_focused(self, focused: bool) -> None:
        self._focused, self._clicked = focused, False
        self._draw_focus()

    def _draw_focus(self) -> None:
        self.delete("focus")
        if self._focused:
            width, _left, _right = self._span()
            self.create_rectangle(0, 0, width - 1, px(self.H) - 1, outline=C.accent, tags="focus")

    def rescale(self) -> None:
        super().configure(width=px(160), height=px(self.H))
        self._draw()

    def destroy(self):
        with contextlib.suppress(tk.TclError, ValueError):
            self._var.trace_remove("write", self._trace)
        self._image = None
        self._render_key = None
        self._var = None
        super().destroy()

    def track_color(self) -> str:
        return self._track_color()

    def cget(self, key):
        if key == "state":
            return self._state
        if key == "bg":
            return self._bg
        return super().cget(key)

    def configure(self, cnf=None, **kw):  # noqa: A003
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        state = kw.pop("state", None)
        bg = kw.pop("bg", None)
        if state is not None:
            self._state = tk.DISABLED if str(state) == str(tk.DISABLED) else tk.NORMAL
            super().configure(cursor="hand2" if self._enabled() else "arrow")
        if bg is not None:
            self._bg = bg
            super().configure(bg=bg)
        if kw:
            super().configure(**kw)
        if state is not None or bg is not None:
            self._draw()

    config = configure

    def _enabled(self) -> bool:
        return str(self._state) != str(tk.DISABLED)

    def _value(self) -> int:
        try:
            value = int(round(float(self._var.get())))
        except (tk.TclError, TypeError, ValueError):
            value = self._from
        return max(self._from, min(self._to, value))

    def _span(self) -> tuple[int, float, float]:
        width = self.winfo_width()
        if width <= 1:
            try:
                width = int(float(super().cget("width")))
            except (tk.TclError, TypeError, ValueError):
                width = px(160)
        pad = 10.0 * ui_scale()
        return int(width), pad, max(pad + 1.0, float(width) - pad)

    def _x_for(self, value: int) -> float:
        _width, left, right = self._span()
        span = self._to - self._from
        t = 0.0 if span == 0 else (value - self._from) / span
        return left + max(0.0, min(1.0, t)) * (right - left)

    def _value_for(self, x: float) -> int:
        _width, left, right = self._span()
        t = 0.0 if right <= left else (x - left) / (right - left)
        t = max(0.0, min(1.0, t))
        return int(round(self._from + t * (self._to - self._from)))

    def _track_color(self) -> str:
        amount = 0.12 if not self._enabled() else (0.34 if self._hover else 0.26)
        return mix(self._bg, C.text, amount)

    def _fill_color(self) -> str:
        if not self._enabled():
            return mix(C.accent, self._bg, 0.62)
        return C.accent

    def _knob_fill(self) -> str:
        if not self._enabled():
            return mix(self._bg, C.text, 0.28)
        return C.panel if C.current == "light" else C.fill

    def _apply(self, value: int, *, notify: bool) -> None:
        value = max(self._from, min(self._to, int(value)))
        if self._value() != value:
            self._var.set(value)
        else:
            self._draw()
        if notify and self._command is not None:
            self._command(value)

    def _on_press(self, event):
        if not self._enabled():
            return "break"
        try:
            self._clicked = self.focus_get() is not self
            self.focus_set()
        except (KeyError, tk.TclError):
            pass
        self._apply(self._value_for(event.x), notify=True)
        return "break"

    def _on_drag(self, event):
        if not self._enabled():
            return "break"
        self._apply(self._value_for(event.x), notify=True)
        return "break"

    def _release_drag(self) -> None:
        self._draw()

    def _nudge(self, delta: int):
        if not self._enabled():
            return "break"
        self._apply(self._value() + delta, notify=True)
        return "break"

    def _set_hover(self, hover: bool) -> None:
        if self._hover == hover:
            return
        self._hover = hover
        self._draw()

    def _on_configure(self, event):
        if event.width > 1:
            self._draw()

    def _on_var(self, *_args):
        try:
            if self.winfo_exists():
                self._draw()
        except tk.TclError:
            pass

    def _draw(self) -> None:
        width, left, right = self._span()
        if width <= 1 or right <= left:
            return
        knob_x = round(self._x_for(self._value()), 2)
        track = self._track_color()
        fill = self._fill_color()
        knob_fill = self._knob_fill()
        enabled = self._enabled()
        light = C.current == "light"
        height = px(self.H)
        key = (width, height, left, right, knob_x, self._bg, track, fill, knob_fill, enabled, self._hover, light)
        if key == self._render_key and self._image is not None:
            return
        data = _render_level_slider_png(
            width, height, left, right, knob_x, self._bg, track, fill, knob_fill, enabled, self._hover, light,
            ui_scale(),
        )
        image = tk.PhotoImage(master=self, data=data)
        self._image = image
        self._render_key = key
        self.delete("all")
        self.create_image(0, 0, image=image, anchor=tk.NW)
        self._draw_focus()
