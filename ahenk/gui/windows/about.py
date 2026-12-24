"""Hakkında penceresi."""

from __future__ import annotations

import contextlib
import tkinter as tk

from ahenk.core.i18n import t
from ahenk.core.logger import log_ignored
from ahenk.core.meta import APP_AUTHOR, APP_TITLE, __version__
from ahenk.gui.paint import conceal, reveal
from ahenk.gui.theme import ABOUT_LOGO_PNG, C, dark_titlebar, px
from ahenk.gui.widgets.controls import FlatButton
from ahenk.gui.win32 import place_dialog
from ahenk.update.updater import can_self_update


class AboutMixin:
    """App sınıfının Hakkında penceresi."""

    def _open_about(self):
        if self._about is not None and self._about.winfo_exists():
            self._about.deiconify()
            self._about.lift()
            self._about.focus_set()
            return
        self._drain_window_events()
        pop = tk.Toplevel(self)
        pop.withdraw()
        self._about = pop
        pop.title(t("about"))
        pop.configure(bg=C.panel)
        pop.resizable(False, False)
        pop.transient(self)
        dark_titlebar(pop, dark=(self._theme != "light"))
        pop.protocol("WM_DELETE_WINDOW", self._close_about)
        for key in ("<Escape>", "<Return>", "<KP_Enter>", "<space>"):
            pop.bind(key, lambda _e: self._close_about())

        main = tk.Frame(pop, bg=C.panel, padx=px(20), pady=px(16))
        main.pack(fill=tk.BOTH, expand=True)

        header = tk.Frame(main, bg=C.panel)
        header.pack(fill=tk.X)

        if ABOUT_LOGO_PNG.is_file():
            try:
                logo_img = tk.PhotoImage(file=str(ABOUT_LOGO_PNG))
                logo = tk.Label(header, image=logo_img, bg=C.panel)
                logo.image = logo_img
                logo.pack(side=tk.LEFT, padx=px((0, 14)), anchor="n")
            except tk.TclError as exc:
                log_ignored(exc, "about logo")

        info = tk.Frame(header, bg=C.panel)
        info.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        title_row = tk.Frame(info, bg=C.panel)
        title_row.pack(anchor="w")

        self.about_name = tk.Label(
            title_row,
            text=APP_TITLE,
            font=(self.font_brand[0], 12, "bold"),
            fg=C.text,
            bg=C.panel,
        )
        self.about_name.pack(side=tk.LEFT)

        self.about_version = tk.Label(
            title_row,
            text=f"v{__version__}",
            font=self.font_ui,
            fg=C.dim,
            bg=C.panel,
        )
        self.about_version.pack(side=tk.LEFT, padx=px((6, 0)))

        desc = tk.Label(
            info,
            text=t("about_tagline"),
            font=self.font_ui,
            fg=C.muted,
            bg=C.panel,
        )
        desc.pack(anchor="w", pady=px((3, 0)))
        self.about_tagline = desc
        self.about_update_status = tk.Label(
            info,
            text=t("update_auto_status") if can_self_update() else t("source_mode_status"),
            font=self.font_ui,
            fg=C.dim,
            bg=C.panel,
        )
        self.about_update_status.pack(anchor="w", pady=px((5, 0)))

        div = tk.Frame(main, bg=C.line, height=1)
        div.pack(fill=tk.X, pady=px((14, 12)))

        bottom = tk.Frame(main, bg=C.panel)
        bottom.pack(fill=tk.X)

        self.about_author = tk.Label(
            bottom,
            text=APP_AUTHOR,
            font=self.font_ui,
            fg=C.dim,
            bg=C.panel,
        )
        self.about_author.pack(side=tk.LEFT)
        self.about_update_btn = FlatButton(
            bottom,
            text=t("check_updates"),
            command=lambda: self._check_for_updates(manual=True),
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
            activebackground=C.hover,
            activeforeground=C.text,
            padx=px(8),
            pady=px(3),
            cursor="hand2",
        )
        self.about_update_btn.pack(side=tk.LEFT, padx=px((12, 0)))
        self.about_notes_btn = FlatButton(
            bottom,
            text=t("release_notes"),
            command=self._open_whats_new,
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
            activebackground=C.hover,
            activeforeground=C.text,
            padx=px(8),
            pady=px(3),
            cursor="hand2",
        )
        self.about_notes_btn.pack(side=tk.LEFT, padx=px((4, 12)))

        btn_wrap = tk.Frame(bottom, bg=C.line, bd=0, highlightthickness=0)
        btn_wrap.pack(side=tk.RIGHT)
        btn = FlatButton(
            btn_wrap,
            text=t("ok"),
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
            activebackground=C.hover,
            activeforeground=C.text,
            padx=px(16),
            pady=px(3),
            cursor="hand2",
            takefocus=1,
            command=self._close_about,
        )
        btn.pack(padx=1, pady=1)
        self.about_ok_btn = btn
        btn.bind("<Enter>", lambda _e: btn.configure(bg=C.hover))
        btn.bind("<Leave>", lambda _e: btn.configure(bg=C.panel))

        pop.update_idletasks()
        w = max(px(290), pop.winfo_reqwidth())
        h = pop.winfo_reqheight()
        place_dialog(pop, self, w, h)
        reveal(pop)
        if self._about is not pop:
            return
        with contextlib.suppress(tk.TclError):
            pop.grab_set()
        pop.focus_set()

    def _close_about(self) -> None:
        if self._about is None:
            return
        conceal(self._about)
        with contextlib.suppress(tk.TclError):
            self._about.grab_release()
        self._about.destroy()
        self._about = None

    def _refresh_about_theme(self) -> None:
        if self._about is not None and self._about.winfo_exists():
            self._about.configure(bg=C.panel)
            dark_titlebar(self._about, dark=(C.current != "light"))
            for child in self._about.winfo_children():
                self._retint_frame(child, bg=C.panel)
