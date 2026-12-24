"""Konuşma geçmişi penceresi."""

from __future__ import annotations

import contextlib
import time
import tkinter as tk

from ahenk.core.i18n import t
from ahenk.core.languages import display_name, lang_code_to_name, src_code_to_name
from ahenk.gui.paint import conceal, reveal, steadily
from ahenk.gui.theme import C, dark_titlebar, px
from ahenk.gui.widgets.controls import FlatButton, ScrollBar, make_text_readonly
from ahenk.gui.widgets.search_bar import TranscriptSearchBar, find_bar_labels
from ahenk.gui.win32 import place_dialog


class HistoryMixin:
    """App sınıfının konuşma geçmişi penceresi."""

    HISTORY_LIMIT = 100

    def _open_history(self) -> None:
        if self._history_win is not None and self._history_win.winfo_exists():
            self._populate_history_window()
            self._history_win.deiconify()
            self._history_win.lift()
            self._history_win.focus_set()
            return
        self._drain_window_events()
        parent = self._settings if (self._settings is not None and self._settings.winfo_exists()) else self
        pop = tk.Toplevel(self)
        pop.withdraw()
        self._history_win = pop
        pop.title(t("history_title"))
        pop.configure(bg=C.panel)
        pop.resizable(True, True)
        pop.transient(parent)
        dark_titlebar(pop, dark=(self._theme != "light"))
        pop.protocol("WM_DELETE_WINDOW", self._close_history)
        pop.bind("<Escape>", self._on_history_escape)
        pop.bind("<Control-f>", self._toggle_history_find_bar)
        pop.bind("<Control-F>", self._toggle_history_find_bar)

        main = tk.Frame(pop, bg=C.panel, padx=px(18), pady=px(14))
        main.pack(fill=tk.BOTH, expand=True)
        self._history_caption = tk.Label(
            main, text=t("history_caption").format(limit=self.HISTORY_LIMIT),
            font=self.font_ui, bg=C.panel, fg=C.muted, anchor="w",
        )
        self._history_caption.pack(fill=tk.X, pady=px((0, 8)))

        text_edge = tk.Frame(main, bg=C.line, bd=0, highlightthickness=0)
        self._history_find_bar = TranscriptSearchBar(
            main,
            get_targets=lambda: (getattr(self, "_history_text", None),),
            font=self.font_ui,
            on_show=lambda edge=text_edge: (
                self._history_find_bar.pack(fill=tk.X, pady=px((0, 8)), before=edge)
                if self._history_find_bar is not None and not self._history_find_bar.winfo_manager()
                else None
            ),
            on_hide=self._on_history_find_hide,
            **find_bar_labels(),
        )
        txt = tk.Text(
            text_edge,
            wrap=tk.WORD,
            font=self.font_body,
            bg=C.bg,
            fg=C.text,
            insertbackground=C.text,
            selectbackground=C.select,
            selectforeground=C.text,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=px(12),
            pady=px(10),
        )
        h_scroll = ScrollBar(text_edge, txt.yview, bg="bg")
        txt.configure(yscrollcommand=h_scroll.set)
        h_scroll.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 1), pady=1)
        txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(1, 0), pady=1)
        txt.tag_configure("meta", foreground=C.muted, font=self.font_log)
        txt.tag_configure("heard", foreground=C.muted)
        txt.tag_configure("trans", foreground=C.text)
        TranscriptSearchBar.style_text_tags(txt)
        make_text_readonly(txt)
        self._history_text = txt

        bottom = tk.Frame(main, bg=C.panel)
        bottom.pack(side=tk.BOTTOM, fill=tk.X, pady=px((10, 0)))
        close_wrap = tk.Frame(bottom, bg=C.line, bd=0, highlightthickness=0)
        close_wrap.pack(side=tk.RIGHT)
        self._history_close_btn = FlatButton(
            close_wrap,
            text=t("close"),
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
            activebackground=C.hover,
            activeforeground=C.text,
            padx=px(14),
            pady=px(4),
            cursor="hand2",
            command=self._close_history,
        )
        self._history_close_btn.pack(padx=1, pady=1)
        text_edge.pack(fill=tk.BOTH, expand=True)

        self._populate_history_window()

        pop.update_idletasks()
        w, h = place_dialog(pop, self, px(560), px(420))
        pop.minsize(min(px(380), w), min(px(220), h))
        reveal(pop)
        if self._history_win is not pop:
            return
        with contextlib.suppress(tk.TclError):
            pop.grab_set()
        pop.focus_set()

    def _populate_history_window(self) -> None:
        txt = getattr(self, "_history_text", None)
        if txt is None or not txt.winfo_exists():
            return
        if getattr(self, "save_history", False):
            if not self._worker_alive():
                self._flush_history(time.time(), force=True)
            else:
                self._flush_history(time.time())
        self._history_request += 1
        self._queue_history("load", self._history_request, self.HISTORY_LIMIT)

    def _show_history_records(self, records) -> None:
        txt = self._history_text
        if txt is None or not txt.winfo_exists():
            return
        txt.delete("1.0", tk.END)
        if not records:
            txt.insert(tk.END, t("history_empty" if records is not None else "history_load_failed"), ("meta",))
        for idx, rec in enumerate(records or ()):
            if idx > 0:
                txt.insert(tk.END, "\n")
            raw_ts = str(rec.get("timestamp", "")).replace("T", " ")
            if "." in raw_ts:
                raw_ts = raw_ts.split(".", 1)[0]
            src_c = str(rec.get("src") or "auto")
            dst_c = str(rec.get("dst") or "")
            src = display_name(src_code_to_name(src_c, default=src_c))
            dst = display_name(lang_code_to_name(dst_c, default=dst_c))
            langs = t("history_languages").format(source=src, target=dst)
            txt.insert(tk.END, f"{raw_ts}  ·  {langs}\n", ("meta",))
            heard_line = (rec.get("heard") or "").strip()
            trans_line = (rec.get("trans") or "").strip()
            if heard_line:
                txt.insert(tk.END, f"{t('heard')}: {heard_line}\n", ("heard",))
            elif trans_line:
                txt.insert(tk.END, f"{t('history_missing_heard')}\n", ("heard",))
            if trans_line:
                txt.insert(tk.END, f"{t('trans')}: {trans_line}\n", ("trans",))
        txt.see(tk.END)
        if self._history_find_bar is not None and self._history_find_bar.is_open:
            self._history_find_bar.refresh(scroll=False)

    @steadily
    def _toggle_history_find_bar(self, _event=None):
        if self._history_find_bar is None or not self._history_find_bar.winfo_exists():
            return None
        return self._history_find_bar.toggle()

    @steadily
    def _on_history_find_hide(self) -> None:
        if self._history_find_bar is not None and self._history_find_bar.winfo_exists():
            self._history_find_bar.pack_forget()
        if self._history_win is not None and self._history_win.winfo_exists():
            with contextlib.suppress(tk.TclError):
                self._history_win.focus_set()

    def _on_history_escape(self, _event=None):
        if self._history_find_bar is not None and self._history_find_bar.is_open:
            return self._history_find_bar.close()
        self._close_history()
        return "break"

    def _close_history(self) -> None:
        self._history_request += 1
        pop, self._history_win = self._history_win, None
        self._history_text = None
        self._history_find_bar = None
        self._history_close_btn = None
        self._history_caption = None
        if pop is None:
            return
        conceal(pop)
        with contextlib.suppress(tk.TclError):
            pop.grab_release()
        with contextlib.suppress(tk.TclError):
            pop.destroy()
        if self._settings is not None and self._settings.winfo_exists():
            try:
                self._settings.grab_set()
                self._settings.focus_set()
            except tk.TclError:
                pass

    def _refresh_history_theme(self) -> None:
        if self._history_win is not None and self._history_win.winfo_exists():
            self._history_win.configure(bg=C.panel)
            dark_titlebar(self._history_win, dark=(C.current != "light"))
            for child in self._history_win.winfo_children():
                self._retint_frame(child, bg=C.panel)
            if self._history_caption is not None:
                self._history_caption.configure(fg=C.muted)
            if self._history_find_bar is not None and self._history_find_bar.winfo_exists():
                self._history_find_bar.update_theme()
            if self._history_text is not None and self._history_text.winfo_exists():
                self._history_text.configure(
                    bg=C.bg,
                    fg=C.text,
                    insertbackground=C.text,
                    selectbackground=C.select,
                    selectforeground=C.text,
                )
                self._history_text.tag_configure("meta", foreground=C.muted)
                self._history_text.tag_configure("heard", foreground=C.muted)
                self._history_text.tag_configure("trans", foreground=C.text)
                TranscriptSearchBar.style_text_tags(self._history_text)
