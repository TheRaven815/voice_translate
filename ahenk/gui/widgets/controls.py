"""Ortak çizim yardımcıları, düğmeler, ipucu ve kaydırma çubuğu."""

from __future__ import annotations

import base64
import contextlib
import math
import re
import tkinter as tk
import tkinter.font as tkfont

from ahenk.gui.paint import reveal
from ahenk.gui.png import encode_png
from ahenk.gui.theme import C, px, ui_scale
from ahenk.gui.win32 import _clamp_to_bounds, _monitor_work_area, _virtual_screen_bounds


def _hex_rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def mix(a: str, b: str, t: float) -> str:
    """İki hex rengi karıştırır (t=0 -> a, t=1 -> b)."""
    ar, ag, ab = _hex_rgb(a)
    br, bg, bb = _hex_rgb(b)
    r = round(ar + (br - ar) * t)
    g = round(ag + (bg - ag) * t)
    bl = round(ab + (bb - ab) * t)
    return f"#{r:02x}{g:02x}{bl:02x}"


def _blend_rgb(base: tuple[int, int, int], color: tuple[int, int, int], alpha: float) -> tuple[int, int, int]:
    alpha = max(0.0, min(1.0, alpha))
    return (
        round(base[0] + (color[0] - base[0]) * alpha),
        round(base[1] + (color[1] - base[1]) * alpha),
        round(base[2] + (color[2] - base[2]) * alpha),
    )


def _circle_coverage(x: float, y: float, cx: float, cy: float, radius: float) -> float:
    return max(0.0, min(1.0, radius + 0.5 - math.hypot(x - cx, y - cy)))


def _rounded_rect_coverage(
    x: float, y: float, x1: float, y1: float, x2: float, y2: float, radius: float
) -> float:
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    qx = abs(x - cx) - (x2 - x1) / 2 + radius
    qy = abs(y - cy) - (y2 - y1) / 2 + radius
    distance = math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - radius
    return max(0.0, min(1.0, 0.5 - distance))


def _segment_distance(x: float, y: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    t = 0.0 if length_sq == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length_sq))
    return math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))


def _capsule_coverage(
    x: float, y: float, x1: float, y1: float, x2: float, y2: float, radius: float
) -> float:
    return max(0.0, min(1.0, radius + 0.5 - _segment_distance(x, y, x1, y1, x2, y2)))


def _encode_rgb_png_b64(width: int, height: int, filtered_rows: bytes) -> str:
    return base64.b64encode(encode_png(width, height, filtered_rows)).decode("ascii")


_ICON_FAMILY: str | None = None
_ICON_FAMILY_PROBED = False


def _icon_family(root: tk.Misc) -> str | None:
    """En iyi yerel Windows ikon fontunu bir kez seçer."""
    global _ICON_FAMILY, _ICON_FAMILY_PROBED
    if not _ICON_FAMILY_PROBED:
        families = {name.casefold(): name for name in tkfont.families(root)}
        for candidate in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
            if match := families.get(candidate.casefold()):
                _ICON_FAMILY = match
                break
        _ICON_FAMILY_PROBED = True
    return _ICON_FAMILY


def _rounded_rect_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    """Saat yönünde yumuşatılmış köşe noktaları (smooth polygon için)."""
    pts: list[float] = []
    corners = (
        (x2 - r, y1 + r, -90.0),   # ust sag
        (x2 - r, y2 - r, 0.0),     # alt sag
        (x1 + r, y2 - r, 90.0),    # alt sol
        (x1 + r, y1 + r, 180.0),   # ust sol
    )
    for cx, cy, start in corners:
        for i in range(5):
            ang = math.radians(start + i * 22.5)
            pts.extend((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def bind_activation(widget: tk.Misc, command) -> None:
    """Odaktaki denetimi Enter ve Space ile çalıştırır; tuş pencereye geçmez."""

    def activate(_event):
        command()
        return "break"

    for key in ("<Return>", "<KP_Enter>", "<space>"):
        widget.bind(key, activate)


class _FocusRing:
    """Klavye odağında vurgu renkli çerçeve çizer; dinlenirken zeminle aynıdır.

    Rengi odak olayları değiştirir: Windows, düğmede bu çerçeveyi yalnız
    ``default="active"`` iken ve odaktan bağımsız olarak çizer.
    """

    _ring_on = False

    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        self.configure(bg=self.cget("bg"))
        self.bind("<FocusIn>", lambda _e: self._show_ring(True))
        self.bind("<FocusOut>", lambda _e: self._show_ring(False))

    def _show_ring(self, on: bool) -> None:
        self._ring_on = on
        self.configure(bg=self.cget("bg"))

    def configure(self, cnf=None, **kw):  # noqa: A003
        if isinstance(cnf, dict):
            cnf, kw = None, {**cnf, **kw}
        if "bg" in kw:
            kw["highlightbackground"] = kw["highlightcolor"] = C.accent if self._ring_on else kw["bg"]
        return super().configure(cnf, **kw)

    config = configure


class _Tooltip:
    """Fare üzerinde bekleyince açılan açıklama baloncuğu."""

    tooltip = ""
    _tip_after: str | None = None
    _tip_win: tk.Toplevel | None = None
    _TIP_DELAY_MS = 450

    def _schedule_tip(self) -> None:
        self._hide_tip()
        if not (self.tooltip or "").strip():
            return
        try:
            self._tip_after = self.after(self._TIP_DELAY_MS, self._show_tip)
        except (tk.TclError, RuntimeError):
            self._tip_after = None

    def _show_tip(self) -> None:
        self._tip_after = None
        text = (self.tooltip or "").strip()
        if not text:
            return
        try:
            if not self.winfo_exists():
                return
            # Fare hızlıca geçip gittiyse baloncuğu gösterme.
            x0, y0 = self.winfo_rootx(), self.winfo_rooty()
            mx, my = self.winfo_pointerx(), self.winfo_pointery()
            if not (x0 <= mx <= x0 + self.winfo_width() and y0 <= my <= y0 + self.winfo_height()):
                return
        except tk.TclError:
            return
        try:
            win = tk.Toplevel(self)
            win.withdraw()
            win.wm_overrideredirect(True)
            with contextlib.suppress(tk.TclError):
                win.attributes("-topmost", True)
            win.configure(bg=C.line)
            lbl = tk.Label(
                win, text=text, bg=C.panel, fg=C.text,
                font=("Segoe UI", 8), padx=px(8), pady=px(3), justify="left",
            )
            lbl.pack(padx=1, pady=1)
            self._tip_win = win
            tx, ty = mx + px(12), my + px(16)
            win.update_idletasks()
            tw, th = win.winfo_reqwidth(), win.winfo_reqheight()
            area = _monitor_work_area(mx, my) or _virtual_screen_bounds(self)
            if ty + th > area[1] + area[3]:
                ty = my - th - px(12)
            tx, ty = _clamp_to_bounds(tx, ty, tw, th, area)
            win.geometry(f"+{tx}+{ty}")
            reveal(win)
        except (tk.TclError, RuntimeError):
            self._tip_win = None

    def _hide_tip(self) -> None:
        if self._tip_after is not None:
            with contextlib.suppress(tk.TclError, RuntimeError):
                self.after_cancel(self._tip_after)
            self._tip_after = None
        win, self._tip_win = self._tip_win, None
        if win is not None:
            with contextlib.suppress(tk.TclError):
                win.destroy()

    def set_tooltip(self, text: str) -> None:
        """Baloncuk metnini günceller (boşsa baloncuk gösterilmez)."""
        self.tooltip = text or ""
        if not self.tooltip:
            self._hide_tip()

    def destroy(self):
        self._hide_tip()
        super().destroy()


class FlatButton(_FocusRing, tk.Button):
    """Düz düğme: odak halkası gösterir, Space gibi Enter ile de çalışır."""

    def __init__(self, master, **kw):
        # Halka iç boşluktan alınır; düğme büyümez.
        ring = px(2)
        for pad in ("padx", "pady"):
            kw[pad] = max(0, int(kw.get(pad, 0)) - ring)
        super().__init__(master, relief="flat", bd=0, default="active", highlightthickness=ring, **kw)
        bind_activation(self, self.invoke)


class TipButton(_Tooltip, FlatButton):
    """Baloncuklu düz düğme."""

    def __init__(self, master, *, tooltip: str = "", **kw):
        super().__init__(master, **kw)
        self.tooltip = tooltip
        self.bind("<Enter>", lambda _e: self._schedule_tip(), add="+")
        for sequence in ("<Leave>", "<Button-1>"):
            self.bind(sequence, lambda _e: self._hide_tip(), add="+")


class TextButton(_FocusRing, tk.Label):
    """Yazı görünümlü düğme (Kopyala, Yenile, bağlantı)."""

    def __init__(self, master, *, command, **kw):
        super().__init__(
            master, highlightthickness=1, takefocus=1, cursor="hand2", **kw,
        )
        self.bind("<Button-1>", lambda _e: command())
        bind_activation(self, command)


def tab_order(*widgets: tk.Misc) -> None:
    """Tab sırasını verilen sıraya getirir (Tk, oluşturulma sırasını izler)."""
    for widget in widgets:
        tk.Misc.lift(widget)


class IconButton(_Tooltip, tk.Canvas):
    """Font bağımsız yedek çizimli, net sistem ikonlu düğme."""

    SIZE = 28
    GLYPH_SIZE = 16
    _GLYPHS = {
        "pin": "\ue718",
        "close": "\ue8bb",
        "eye": "\ue890",
        "eye_off": "\ued1a",
        "target": "\uf272",
        "cursor": "\ue7c9",
        "gear": "\ue713",
        "info": "\ue946",
        "swap": "\ue8ab",
        "subtitle": "\ue8ba",
    }

    def __init__(self, master, kind: str, command, *, tooltip: str = "", bg: str | None = None):
        self._bg = bg or C.rail
        super().__init__(
            master,
            width=px(self.SIZE),
            height=px(self.SIZE),
            bg=self._bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self.kind = kind
        self._icon_font = _icon_family(self)
        self._command = command
        self._enabled = True
        self._hover = False
        self._focused = False
        self._accent = False
        self.tooltip = tooltip
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<FocusIn>", lambda _e: self._set_focused(True))
        self.bind("<FocusOut>", lambda _e: self._set_focused(False))
        bind_activation(self, lambda: self._on_click(None))
        self.redraw()

    def _set_focused(self, focused: bool) -> None:
        self._focused = focused
        self.redraw()

    def rescale(self) -> None:
        super().configure(width=px(self.SIZE), height=px(self.SIZE))
        self.redraw()

    def configure(self, cnf=None, **kw):  # noqa: A003
        bg = kw.pop("bg", None)
        if isinstance(cnf, dict):
            bg = cnf.pop("bg", bg)
            kw = {**cnf, **kw}
        if bg is not None:
            self._bg = bg
            super().configure(bg=bg)
            self.redraw()
        if kw:
            super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "bg":
            return self._bg
        return super().cget(key)

    def set_accent(self, accent: bool) -> None:
        """Aktif/etkin durum göstergesi (ör. sabitlenmiş pencere)."""
        self._accent = accent
        self.redraw()

    def _on_click(self, _e):
        self._hide_tip()
        if self._enabled:
            self._command()

    def _on_enter(self, _e):
        self._hover = True
        self.redraw()
        self._schedule_tip()

    def _on_leave(self, _e):
        self._hover = False
        self.redraw()
        self._hide_tip()

    def redraw(self) -> None:
        self.delete("all")
        if not self._enabled:
            fg = C.dim
        elif self._accent:
            fg = C.accent if not self._hover else mix(C.accent, C.text, 0.3)
        elif self._hover:
            fg = C.text
        else:
            fg = C.muted
        self._draw_icon(fg)
        if self._focused:
            edge = px(self.SIZE) - 1
            self.create_rectangle(0, 0, edge, edge, outline=C.accent)

    def update_theme(self) -> None:
        self.configure(bg=self._bg)

    def _draw_icon(self, fg: str) -> None:
        if self._icon_font and (glyph := self._GLYPHS.get(self.kind)):
            self.create_text(
                px(self.SIZE) / 2,
                px(self.SIZE) / 2,
                text=glyph,
                fill=fg,
                font=(self._icon_font, -px(self.GLYPH_SIZE)),
            )
            return
        getattr(self, f"_glyph_{self.kind}", self._glyph_info)(fg)
        offset = (self.SIZE - 24) / 2
        self.move("all", offset, offset)
        self.scale("all", 0, 0, ui_scale(), ui_scale())

    # -- 24x24 yedek çizimler (IconButton içinde otomatik ortalanır) ------

    def _glyph_pin(self, fg: str) -> None:
        # Harita pini: yuvarlak bas + sivri alt uc + ic delik
        cx, cy, r = 12.0, 9.6, 5.0
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=fg, outline="")
        self.create_polygon(
            cx - 3.4, cy + r * 0.72, cx + 3.4, cy + r * 0.72, cx, 20.0,
            fill=fg, outline="",
        )
        hole = mix(fg, self._bg, 0.85)
        self.create_oval(cx - 1.8, cy - 1.8, cx + 1.8, cy + 1.8, fill=hole, outline="")

    def _glyph_close(self, fg: str) -> None:
        self.create_line(7.5, 7.5, 16.5, 16.5, fill=fg, width=1.7, capstyle=tk.ROUND)
        self.create_line(16.5, 7.5, 7.5, 16.5, fill=fg, width=1.7, capstyle=tk.ROUND)

    def _glyph_eye(self, fg: str) -> None:
        # Badem formu: kapalı eğri + iris. (İki ayrı yay köşelerde açık
        # kalıp bozuk görünüyordu.)
        self.create_polygon(
            4.5, 12.0, 7.5, 8.4, 12.0, 7.2, 16.5, 8.4, 19.5, 12.0,
            16.5, 15.6, 12.0, 16.8, 7.5, 15.6,
            fill="", outline=fg, width=1.6, smooth=True,
        )
        self.create_oval(10.1, 10.1, 13.9, 13.9, fill=fg, outline="")

    def _glyph_eye_off(self, fg: str) -> None:
        self._glyph_eye(fg)
        self.create_line(5.5, 18.5, 18.5, 5.5, fill=fg, width=1.6, capstyle=tk.ROUND)

    def _glyph_target(self, fg: str) -> None:
        self.create_oval(5.5, 5.5, 18.5, 18.5, outline=fg, width=1.5)
        self.create_oval(10.4, 10.4, 13.6, 13.6, fill=fg, outline="")

    def _glyph_cursor(self, fg: str) -> None:
        self.create_polygon(
            7.0, 4.5, 7.0, 18.5, 10.6, 15.4, 13.0, 19.6, 15.2, 18.3, 12.8, 14.2, 17.6, 14.2,
            fill=fg, outline="",
        )

    def _glyph_gear(self, fg: str) -> None:
        cx = cy = 12.0
        teeth = 8
        r_out, r_in = 7.6, 5.6
        half_out, half_in = math.radians(11.0), math.radians(12.5)
        pts: list[float] = []
        for i in range(teeth):
            ang = math.radians(i * (360.0 / teeth) - 90.0)
            pts.extend((cx + r_in * math.cos(ang - half_in), cy + r_in * math.sin(ang - half_in)))
            pts.extend((cx + r_out * math.cos(ang - half_out), cy + r_out * math.sin(ang - half_out)))
            pts.extend((cx + r_out * math.cos(ang + half_out), cy + r_out * math.sin(ang + half_out)))
            pts.extend((cx + r_in * math.cos(ang + half_in), cy + r_in * math.sin(ang + half_in)))
        self.create_polygon(*pts, fill="", outline=fg, width=1.4, joinstyle=tk.MITER)
        self.create_oval(cx - 2.8, cy - 2.8, cx + 2.8, cy + 2.8, outline=fg, width=1.4)

    def _glyph_info(self, fg: str) -> None:
        self.create_oval(5, 5, 19, 19, outline=fg, width=1.5)
        self.create_oval(11.2, 8.2, 12.8, 9.8, fill=fg, outline="")
        self.create_line(12, 12.4, 12, 15.6, fill=fg, width=1.8, capstyle=tk.ROUND)

    def _glyph_swap(self, fg: str) -> None:
        # Iki yonlu ok (ust saga, alt sola)
        self.create_line(6, 9, 18, 9, fill=fg, width=1.6, capstyle=tk.ROUND)
        self.create_line(15, 6, 18, 9, fill=fg, width=1.6, capstyle=tk.ROUND)
        self.create_line(15, 12, 18, 9, fill=fg, width=1.6, capstyle=tk.ROUND)
        self.create_line(18, 15, 6, 15, fill=fg, width=1.6, capstyle=tk.ROUND)
        self.create_line(9, 12, 6, 15, fill=fg, width=1.6, capstyle=tk.ROUND)
        self.create_line(9, 18, 6, 15, fill=fg, width=1.6, capstyle=tk.ROUND)

    def _glyph_subtitle(self, fg: str) -> None:
        # Altyazi balonu: konusma balonu + iki satir
        self.create_polygon(
            *_rounded_rect_points(4.0, 5.5, 20.0, 16.5, 3.0),
            fill="", outline=fg, width=1.5, smooth=True,
        )
        self.create_polygon(9.0, 16.2, 13.5, 16.2, 9.0, 20.0, fill=fg, outline="")
        self.create_line(7.6, 9.3, 16.4, 9.3, fill=fg, width=1.5, capstyle=tk.ROUND)
        self.create_line(7.6, 12.7, 13.2, 12.7, fill=fg, width=1.5, capstyle=tk.ROUND)


class ScrollBar(tk.Canvas):
    """İnce dikey kaydırma çubuğu.

    Windows'taki ``tk.Scrollbar`` renk seçeneklerini yok sayar ve koyu temada
    beyaz çizilir. ``command`` ve ``set`` sözleşmesi onunkiyle aynıdır; ``bg``
    zeminin tema anahtarıdır.
    """

    def __init__(self, master, command, bg: str = "panel"):
        super().__init__(
            master, width=px(10), height=1, bg=getattr(C, bg), bd=0, highlightthickness=0, takefocus=0,
        )
        self._command = command
        self._bg_key = bg
        self._range = (0.0, 1.0)
        self._grab: float | None = None
        self._thumb = self.create_rectangle(0, 0, 0, 0, fill=C.dim, outline="")
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", lambda _e: self.itemconfigure(self._thumb, fill=C.muted))
        self.bind("<Leave>", lambda _e: self._grab is None and self.itemconfigure(self._thumb, fill=C.dim))

    def set(self, first, last) -> None:
        self._range = (float(first), float(last))
        self._redraw()

    def get(self) -> tuple[float, float]:
        return self._range

    def _thumb_span(self) -> tuple[float, float]:
        """Tutamacın üstü ve boyu; uzun listede de tutulabilecek kadar büyük kalır."""
        height = self.winfo_height()
        first, last = self._range
        length = min(height, max(px(24), (last - first) * height))
        hidden = 1.0 - (last - first)
        return (first / hidden * (height - length) if hidden > 0 else 0.0), length

    def _redraw(self) -> None:
        top, length = self._thumb_span()
        self.coords(self._thumb, px(3), top + px(2), self.winfo_width() - px(2), top + length - px(2))

    def _on_press(self, event) -> str:
        top, length = self._thumb_span()
        if top <= event.y < top + length:
            self._grab = event.y - top
        else:
            self._command("scroll", "-1" if event.y < top else "1", "pages")
        return "break"

    def _on_drag(self, event) -> str:
        track = self.winfo_height() - self._thumb_span()[1]
        if self._grab is not None and track > 0:
            hidden = 1.0 - (self._range[1] - self._range[0])
            position = max(0.0, min(1.0, (event.y - self._grab) / track))
            self._command("moveto", str(position * hidden))
        return "break"

    def _on_release(self, event) -> str:
        self._grab = None
        inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self.itemconfigure(self._thumb, fill=C.muted if inside else C.dim)
        return "break"

    def update_theme(self) -> None:
        self.configure(bg=getattr(C, self._bg_key))
        self.itemconfigure(self._thumb, fill=C.dim)


_READONLY_TAG = "AhenkReadOnlyText"
_READONLY_BINDINGS = re.compile(
    r"Button(Release)?-1>$|B1-|MouseWheel|-(Prior|Next|Home|End)>$"
    r"|^<<(Copy|SelectAll|SelectNone|(Select)?((Next|Prev)(Char|Word|Line|Para)|Line(Start|End)))>>$"
)


def make_text_readonly(widget: tk.Text) -> None:
    """Metni yalnız okunur, seçilir ve kopyalanır yapar.

    Tk'nin yazma ve silme bağları tek tek engellenmez; yalnız gezinme, seçme
    ve kopyalama bağları alınır. Uygulama kısayolları pencereye ulaşmayı sürdürür.
    """
    call = widget.tk.call
    if not widget.bind_class(_READONLY_TAG):
        for sequence in widget.bind_class("Text"):
            if _READONLY_BINDINGS.search(sequence):
                call("bind", _READONLY_TAG, sequence, call("bind", "Text", sequence))
    widget.bindtags(tuple(_READONLY_TAG if tag == "Text" else tag for tag in widget.bindtags()))
