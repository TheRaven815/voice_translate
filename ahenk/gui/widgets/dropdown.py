"""Tek satırlık açılır seçici."""

from __future__ import annotations

import contextlib
import time
import tkinter as tk
import tkinter.font as tkfont

from ahenk.gui.paint import conceal, reveal
from ahenk.gui.theme import C, px
from ahenk.gui.widgets.controls import (
    ScrollBar,
)
from ahenk.gui.win32 import _clamp_to_bounds, _monitor_work_area, _virtual_screen_bounds


class Select(tk.Frame):
    """Tek satırlık seçici; ttk.Combobox'un native çerçevesini taşımıyor."""

    _open: Select | None = None

    def __init__(self, master, *, textvariable, values=(), font=None, **_):
        super().__init__(master, bg=C.line, highlightthickness=1, highlightbackground=C.line, highlightcolor=C.fill, bd=0, takefocus=1)
        self.var = textvariable
        self._values = list(values)
        self._popup_width: int | None = None
        self._folded_values: list[str] | None = None
        self._state = "readonly"
        self._focused = False
        self._font = font
        self._top_bindings: list[tuple[tk.Misc, str, str]] = []
        self._last_top_geom: tuple[int, int, int, int] | None = None
        self._pop: tk.Toplevel | None = None
        # Yalnız görünen satırlar kurulur; kaydırmak bu etiketlerin metnini değiştirir.
        self._rows: list[tk.Label] = []
        self._top_idx = 0
        self._highlight_idx: int = -1
        self._scrollbar: ScrollBar | None = None
        self._type_buf: str = ""
        self._type_ts: float = 0.0
        self._inner = tk.Frame(self, bg=C.panel, bd=0, highlightthickness=0)
        self._inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
        self._arr = tk.Label(
            self._inner, text="▾", bg=C.panel, fg=C.dim, padx=px(7), pady=px(4), font=font
        )
        self._arr.pack(side=tk.RIGHT)
        self._lbl = tk.Label(
            self._inner,
            textvariable=self.var,
            bg=C.panel,
            fg=C.text,
            anchor="w",
            padx=px(7),
            pady=px(4),
            font=font,
            width=1,
        )
        self._lbl.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        for w in (self, self._inner, self._lbl, self._arr):
            w.bind("<Button-1>", self._toggle)

        self.bind("<FocusIn>", lambda _e: self._on_focus_in())
        self.bind("<FocusOut>", lambda _e: self._on_focus_out())
        self.bind("<Tab>", lambda _e: self._close())
        self.bind("<Up>", self._on_key_up)
        self.bind("<Down>", self._on_key_down)
        self.bind("<Return>", self._on_key_enter)
        self.bind("<KP_Enter>", self._on_key_enter)
        self.bind("<space>", self._on_key_space)
        self.bind("<Escape>", lambda _e: self._close())
        self.bind("<Key>", self._on_key_char)

    def current(self) -> int:
        try:
            return self._values.index(self.var.get())
        except ValueError:
            return -1

    def __setitem__(self, key, value):
        if key == "values":
            self.configure(values=value)
            return
        if key == "state":
            self.configure(state=value)
            return
        super().__setitem__(key, value)

    def __getitem__(self, key):
        if key == "state":
            return self._state
        if key == "values":
            return tuple(self._values)
        return super().__getitem__(key)

    def configure(self, cnf=None, **kw):  # noqa: A003
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        if "values" in kw:
            values = list(kw.pop("values"))
            if values != self._values:
                self._close()  # Açık listenin satırları eski değerleri gösterir.
                self._values = values
                self._popup_width = None
                self._folded_values = None
        if "state" in kw:
            self._state = kw.pop("state")
            off = self._state == "disabled"
            bg = C.rail if off else C.panel
            fg = C.dim if off else C.text
            self._inner.configure(bg=bg)
            self._lbl.configure(bg=bg, fg=fg)
            self._arr.configure(bg=bg, fg=C.dim)
            if off:
                self._close()
        if kw:
            super().configure(**kw)

    def rescale(self) -> None:
        self._close()
        self._popup_width = None

    def update_theme(self) -> None:
        super().configure(
            bg=C.fill if self._focused else C.line, highlightbackground=C.line, highlightcolor=C.fill,
        )
        off = self._state == "disabled"
        bg = C.rail if off else C.panel
        fg = C.dim if off else C.text
        self._inner.configure(bg=bg)
        self._lbl.configure(bg=bg, fg=fg)
        self._arr.configure(bg=bg, fg=C.dim)

    def _pick(self, val: str) -> None:
        self.var.set(val)
        self._close()

    def _on_focus_in(self):
        self._focused = True
        self.configure(bg=C.fill)

    def _on_focus_out(self):
        self._focused = False
        self.configure(bg=C.line)

    def _set_popup_highlight(self, idx: int, scroll: bool = False) -> None:
        if not self._rows:
            return
        self._highlight_idx = idx = max(0, min(len(self._values) - 1, idx))
        # Yalnız klavye gezintisi kaydırır; fare hover'ında liste yerinde kalır.
        if scroll and not self._top_idx <= idx < self._top_idx + len(self._rows):
            self._scroll_to(idx if idx < self._top_idx else idx - len(self._rows) + 1)
        else:
            self._paint_rows()

    def _scroll_to(self, top: int) -> None:
        self._top_idx = max(0, min(len(self._values) - len(self._rows), top))
        self._paint_rows()

    def _paint_rows(self) -> None:
        for offset, row in enumerate(self._rows):
            idx = self._top_idx + offset
            row.configure(
                text=self._values[idx], bg=C.hover if idx == self._highlight_idx else C.panel
            )
        if self._scrollbar is not None:
            total = len(self._values)
            self._scrollbar.set(self._top_idx / total, (self._top_idx + len(self._rows)) / total)

    def _on_scrollbar(self, action: str, amount: str, unit: str = "") -> None:
        if action == "moveto":
            self._scroll_to(round(float(amount) * len(self._values)))
        else:
            step = len(self._rows) if unit.startswith("page") else 1
            self._scroll_to(self._top_idx + int(amount) * step)

    def _on_wheel(self, event):
        if self._scrollbar is not None:
            self._scroll_to(self._top_idx - int(event.delta / 120))
        return "break"

    def _on_key_down(self, _e=None):
        return self._move_highlight(1)

    def _on_key_up(self, _e=None):
        return self._move_highlight(-1)

    def _move_highlight(self, delta: int) -> str:
        """Ok tuşları yalnız listede gezinir; seçimi Enter uygular.

        Kapalı kutuda seçim hemen uygulansaydı, süren çeviri her basışta
        yeniden başlardı.
        """
        if self._state == "disabled" or not self._values:
            return "break"
        if self._pop is None:
            self._toggle()
        else:
            self._set_popup_highlight(self._highlight_idx + delta, scroll=True)
        return "break"

    def _on_key_enter(self, _e=None):
        if self._state == "disabled":
            return "break"
        if self._pop is not None:
            if 0 <= self._highlight_idx < len(self._values):
                self._pick(self._values[self._highlight_idx])
            else:
                self._close()
        else:
            self._toggle()
        return "break"

    def _on_key_space(self, _e=None):
        if self._state == "disabled":
            return "break"
        if self._pop is None:
            self._toggle()
            return "break"
        return None

    @staticmethod
    def _fold_search(text: str) -> str:
        # Türkçe İ -> i, I -> ı (Python .lower() İ için birleşik nokta '\u0307' üretir).
        return text.replace("İ", "i").replace("I", "ı").lower().replace("\u0307", "")

    def _on_key_char(self, e):
        if self._state == "disabled" or not e.char or not self._values:
            return
        ch = self._fold_search(e.char)
        if not ch or not ch.isalnum():
            return
        now = time.monotonic()
        if now - self._type_ts > 0.75:
            self._type_buf = ""
        self._type_ts = now

        n = len(self._values)
        cur = self._highlight_idx if self._pop is not None else self.current()
        if self._folded_values is None:
            self._folded_values = [self._fold_search(str(v)) for v in self._values]
        folded = self._folded_values

        match_idx: int | None = None
        if self._type_buf == ch:
            # Aynı harfe tekrar basılınca eşleşen sonraki öğeye geç.
            start = (cur + 1) % n if cur >= 0 else 0
            for offset in range(n):
                idx = (start + offset) % n
                if folded[idx].startswith(ch):
                    match_idx = idx
                    break
        else:
            candidate = self._type_buf + ch
            for idx, text in enumerate(folded):
                if text.startswith(candidate):
                    match_idx = idx
                    self._type_buf = candidate
                    break
            if match_idx is None:
                self._type_buf = ch
                start = (cur + 1) % n if cur >= 0 else 0
                for offset in range(n):
                    idx = (start + offset) % n
                    if folded[idx].startswith(ch):
                        match_idx = idx
                        break

        if match_idx is not None:
            if self._pop is None:
                typed, stamp = self._type_buf, self._type_ts
                self._toggle()
                self._type_buf, self._type_ts = typed, stamp
            self._set_popup_highlight(match_idx, scroll=True)

    def _toggle(self, _e=None):
        if self._state == "disabled":
            return
        if self._pop is not None:
            self._close()
            return
        if Select._open is not None:
            Select._open._close()
        if not self._values:
            return
        pop = tk.Toplevel(self)
        pop.withdraw()
        pop.wm_overrideredirect(True)
        pop.configure(bg=C.line)
        with contextlib.suppress(tk.TclError):
            pop.attributes("-topmost", True)
        inner = tk.Frame(pop, bg=C.panel, bd=0, highlightthickness=0)
        inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        font_obj = tkfont.Font(self, font=self._font)
        total = len(self._values)
        # Satır etiketi varsayılan 2 px kenarlık ve dikey iç boşluk taşır;
        # yükseklik yalnızca linespace'e göre hesaplanırsa son satır kırpılır.
        row_h = max(px(24), font_obj.metrics("linespace") + 2 * px(3) + 4)

        box_x, box_y = self.winfo_rootx(), self.winfo_rooty()
        box_w, box_h = max(1, self.winfo_width()), max(1, self.winfo_height())
        area_x, area_y, area_w, area_h = area = (
            _monitor_work_area(box_x + box_w // 2, box_y + box_h // 2) or _virtual_screen_bounds(self)
        )
        space_below = area_y + area_h - (box_y + box_h)
        space_above = box_y - area_y
        open_above = space_below < min(10, total) * row_h + 10 and space_above > space_below
        space = space_above if open_above else space_below
        visible = min(10, total, max(2, (space - 20) // row_h))
        needs_scroll = total > visible
        self._scrollbar = None
        if needs_scroll:
            self._scrollbar = ScrollBar(inner, self._on_scrollbar)
            self._scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        cur = self.current()
        self._highlight_idx = max(0, cur)
        for offset in range(visible):
            row = tk.Label(
                inner, bg=C.panel, fg=C.text, anchor="w", padx=px(8), pady=px(3), font=self._font,
            )
            row.pack(fill=tk.BOTH, expand=True)
            self._rows.append(row)
            row.bind("<Button-1>", lambda _e, i=offset: self._pick(self._values[self._top_idx + i]))
            row.bind("<Enter>", lambda _e, i=offset: self._set_popup_highlight(self._top_idx + i))
        self._scroll_to(self._highlight_idx)  # Açılışta seçili öğe görünsün.
        pop.bind("<MouseWheel>", self._on_wheel)
        if self._popup_width is None:
            self._popup_width = max((font_obj.measure(str(v)) for v in self._values), default=0)
        w = min(area_w, max(box_w, self._popup_width + px(24) + (px(12) if needs_scroll else 0)))
        h = row_h * visible + 2
        # Sığmayan liste kutunun sağ kenarına yaslanır.
        x = box_x if box_x + w <= area_x + area_w else box_x + box_w - w
        y = box_y - h + 1 if open_above else box_y + box_h - 1
        x, y = _clamp_to_bounds(x, y, w, h, area)
        pop.geometry(f"{w}x{h}+{x}+{y}")
        pop.bind("<Escape>", lambda _e: self._close())
        pop.bind("<Up>", self._on_key_up)
        pop.bind("<Down>", self._on_key_down)
        pop.bind("<Return>", self._on_key_enter)
        pop.bind("<KP_Enter>", self._on_key_enter)
        pop.bind("<Key>", self._on_key_char)
        self._pop = pop
        Select._open = self
        reveal(pop)
        if self._pop is pop:  # Açılırken gelen ikinci tıklama listeyi kapatmış olabilir.
            pop.after_idle(self._arm_dismiss)

    def _arm_dismiss(self) -> None:
        if self._pop is None:
            return
        top = self.winfo_toplevel()
        self._armed_time = time.monotonic()
        self._last_top_geom = (top.winfo_x(), top.winfo_y(), top.winfo_width(), top.winfo_height())
        for seq, cb in (
            ("<Button-1>", self._on_global_click),
            ("<Escape>", self._on_escape),
            ("<FocusOut>", self._on_top_event),
            ("<Unmap>", self._on_top_event),
            ("<Configure>", self._on_top_event),
        ):
            bid = top.bind(seq, cb, add="+")
            self._top_bindings.append((top, seq, bid))

    def _inside_pop_rect(self) -> bool:
        if self._pop is None:
            return False
        try:
            left, top = self._pop.winfo_rootx(), self._pop.winfo_rooty()
            pw, ph = self._pop.winfo_width(), self._pop.winfo_height()
            mx, my = self.winfo_pointerx(), self.winfo_pointery()
            return left - 2 <= mx <= left + pw + 2 and top - 2 <= my <= top + ph + 2
        except tk.TclError:
            return False

    def _on_top_event(self, e) -> None:
        if self._pop is None:
            return
        top = self.winfo_toplevel()
        if e.widget == top:
            if e.type == tk.EventType.Configure:
                geom = (top.winfo_x(), top.winfo_y(), top.winfo_width(), top.winfo_height())
                if geom != self._last_top_geom:
                    self._close()
            elif e.type == tk.EventType.FocusOut:
                if time.monotonic() - getattr(self, "_armed_time", 0.0) < 0.05:
                    return
                try:
                    focused = self.focus_get()
                except (KeyError, tk.TclError):
                    focused = None
                if focused is not None and self._inside(focused, self._pop):
                    return
                if self._inside_pop_rect():
                    return
                self._close()
            else:
                self._close()

    def _on_escape(self, _e=None):
        self._close()
        return "break"

    def _on_global_click(self, e):
        if self._pop is None:
            return
        w = e.widget
        if isinstance(w, str):
            try:
                w = self.nametowidget(w)
            except tk.TclError:
                self._close()
                return
        if self._inside(w, self._pop) or self._inside(w, self):
            return
        self._close()

    def _inside(self, widget, ancestor) -> bool:
        w = widget
        while w:
            if w == ancestor:
                return True
            try:
                parent = w.nametowidget(w.winfo_parent())
            except (tk.TclError, KeyError, AttributeError):
                break
            if parent is w:
                break
            w = parent
        return False

    def destroy(self):
        self._close()
        self.var = None
        super().destroy()

    def _close(self):
        self._type_buf = ""
        if self._pop is None:
            return
        for top, seq, bid in self._top_bindings:
            with contextlib.suppress(tk.TclError):
                top.unbind(seq, bid)
        self._top_bindings.clear()
        self._rows.clear()
        self._scrollbar = None
        self._highlight_idx = -1
        pop = self._pop
        self._pop = None
        if Select._open is self:
            Select._open = None
        conceal(pop)
        with contextlib.suppress(tk.TclError):
            pop.destroy()
