"""Sürüm notları penceresi: güncellemeden önce ve Hakkında'dan açılır."""

from __future__ import annotations

import contextlib
import re
import tkinter as tk

from ahenk.core.i18n import get_ui_lang, t
from ahenk.core.meta import __version__
from ahenk.gui.paint import conceal, reveal
from ahenk.gui.theme import C, dark_titlebar, px
from ahenk.gui.widgets.controls import FlatButton, ScrollBar, make_text_readonly
from ahenk.gui.win32 import place_dialog
from ahenk.update.changelog import ReleaseNotes, bundled_notes, localized
from ahenk.update.updater import UpdateInfo

_INLINE_RE = re.compile(r"\*\*(?P<bold>.+?)\*\*|`(?P<code>[^`]+)`|\[(?P<link>[^\]]+)\]\([^)\s]+\)")


def insert_markdown(widget: tk.Text, text: str) -> None:
    """Notlardaki başlık, madde, kalın ve kod biçimlerini yazar; bağlantının yalnız adı görünür."""
    for line in text.splitlines():
        if not line.strip():
            continue
        heading = re.match(r"#+\s+(.*)", line)
        bullet = re.match(r"\s*[-*]\s+(.*)", line)
        base = "heading" if heading else "bullet" if bullet else "plain"
        body = (heading or bullet)[1] if heading or bullet else line.strip()
        if bullet:
            widget.insert(tk.END, "•\t", (base,))
        position = 0
        for match in _INLINE_RE.finditer(body):
            widget.insert(tk.END, body[position:match.start()], (base,))
            style = ("bold",) if match["bold"] else ("code",) if match["code"] else ()
            widget.insert(tk.END, match[match.lastgroup], (base, *style))
            position = match.end()
        widget.insert(tk.END, body[position:] + "\n", (base,))


class ReleaseNotesMixin:
    """App sınıfının sürüm notları penceresi."""

    def _open_whats_new(self) -> None:
        self._show_release_notes(t("release_notes"), t("release_notes_installed").format(version=__version__),
                                 bundled_notes())

    def _open_update_prompt(self, info: UpdateInfo) -> None:
        detail = t("update_details").format(current=__version__, size=max(1, round(info.size / 1024 / 1024)))
        self._show_release_notes(t("update_heading").format(version=info.version), detail, info.notes, info=info)

    def _show_release_notes(
        self, heading: str, detail: str, notes: tuple[ReleaseNotes, ...], *, info: UpdateInfo | None = None,
    ) -> None:
        self._close_release_notes()
        self._drain_window_events()
        about_open = self._about is not None and self._about.winfo_exists()
        pop = tk.Toplevel(self)
        pop.withdraw()
        self._notes_win = pop
        pop.title(t("update_dialog_title") if info is not None else t("release_notes"))
        pop.configure(bg=C.panel)
        pop.transient(self._about if about_open else self)
        dark_titlebar(pop, dark=(self._theme != "light"))
        pop.protocol("WM_DELETE_WINDOW", self._close_release_notes)
        pop.bind("<Escape>", lambda _e: self._close_release_notes())

        main = tk.Frame(pop, bg=C.panel, padx=px(18), pady=px(14))
        main.pack(fill=tk.BOTH, expand=True)
        self._notes_heading = tk.Label(
            main, text=heading, font=(self.font_ui[0], self.font_ui[1] + 2, "bold"),
            fg=C.text, bg=C.panel, anchor="w",
        )
        self._notes_heading.pack(fill=tk.X)
        self._notes_detail = tk.Label(
            main, text=detail, font=self.font_ui, fg=C.muted, bg=C.panel, anchor="w", justify=tk.LEFT,
        )
        self._notes_detail.pack(fill=tk.X, pady=px((3, 10)))

        # Düğmeler önce yerleşir: pencere küçülünce metin kısalır, düğmeler görünür kalır.
        footer = tk.Frame(main, bg=C.panel)
        footer.pack(side=tk.BOTTOM, fill=tk.X, pady=px((12, 0)))
        close = self._notes_button(footer, t("update_later" if info is not None else "close"), self._close_release_notes)
        self._notes_install_btn = None
        if info is not None:
            self._notes_install_btn = self._notes_button(
                footer, t("update_now"), lambda: self._install_from_notes(info), primary=True,
            )

        edge = tk.Frame(main, bg=C.line, bd=0, highlightthickness=0)
        edge.pack(fill=tk.BOTH, expand=True)
        text = tk.Text(
            edge, wrap=tk.WORD, font=self.font_ui, relief="flat", bd=0, highlightthickness=0,
            padx=px(14), pady=px(10), width=1, height=1, cursor="arrow",
        )
        scroll = ScrollBar(edge, text.yview, bg="bg")
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 1), pady=1)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(1, 0), pady=1)
        self._notes_text = text
        self._style_release_notes()
        self._fill_release_notes(notes)
        make_text_readonly(text)

        pop.update_idletasks()
        w, h = place_dialog(pop, self, px(560), px(460))
        pop.minsize(min(px(380), w), min(px(260), h))
        reveal(pop)
        if self._notes_win is not pop:
            return
        with contextlib.suppress(tk.TclError):
            pop.grab_set()
        close.focus_set()  # Yanlışlıkla basılan Enter kurulumu başlatmasın.

    def _notes_button(self, parent, label: str, command, *, primary: bool = False) -> tk.Button:
        wrap = tk.Frame(parent, bg=C.fill if primary else C.line, bd=0, highlightthickness=0)
        wrap.pack(side=tk.RIGHT, padx=px((8, 0)))
        button = FlatButton(
            wrap, text=label, command=command, font=self.font_ui, padx=px(14), pady=px(4), cursor="hand2",
            bg=C.fill if primary else C.panel, fg=C.fill_fg if primary else C.text,
            activebackground=C.fill_hover if primary else C.hover, activeforeground=C.fill_fg if primary else C.text,
        )
        button.pack(padx=1, pady=1)
        return button

    def _fill_release_notes(self, notes: tuple[ReleaseNotes, ...]) -> None:
        text, lang = self._notes_text, get_ui_lang()
        for index, release in enumerate(notes):
            text.insert(tk.END, f"v{release.version}", ("version", *(("later",) if index else ())))
            text.insert(tk.END, f"   {release.date}\n", ("date",))
            insert_markdown(text, localized(release.text, lang))
        if not notes:
            text.insert(tk.END, t("release_notes_missing"), ("date",))

    def _style_release_notes(self) -> None:
        text, (family, size, *_rest) = self._notes_text, self.font_ui
        text.configure(bg=C.bg, fg=C.text, selectbackground=C.select, selectforeground=C.text)
        indent = px(16)
        text.tag_configure("plain", spacing3=px(5))
        text.tag_configure("bullet", tabs=(indent,), lmargin2=indent, spacing3=px(5))
        text.tag_configure("heading", font=(family, size, "bold"), spacing1=px(6), spacing3=px(4))
        text.tag_configure("bold", font=(family, size, "bold"))
        text.tag_configure("code", foreground=C.accent)
        text.tag_configure("date", foreground=C.muted)
        text.tag_configure("version", font=(family, size + 1, "bold"), spacing3=px(6))
        text.tag_configure("later", spacing1=px(14))
        text.tag_raise("sel")

    def _install_from_notes(self, info: UpdateInfo) -> None:
        self._close_release_notes()
        self._close_about()  # İndirme ilerlemesi ve iptal düğmesi ana pencerede.
        self._download_and_install_update(info)

    def _close_release_notes(self) -> None:
        pop, self._notes_win = self._notes_win, None
        self._notes_text = self._notes_install_btn = None
        if pop is None:
            return
        conceal(pop)
        with contextlib.suppress(tk.TclError):
            pop.grab_release()
        with contextlib.suppress(tk.TclError):
            pop.destroy()
        if self._about is not None and self._about.winfo_exists():
            with contextlib.suppress(tk.TclError):
                self._about.grab_set()
                self._about.focus_set()

    def _refresh_release_notes_theme(self) -> None:
        if self._notes_win is None or not self._notes_win.winfo_exists():
            return
        self._notes_win.configure(bg=C.panel)
        dark_titlebar(self._notes_win, dark=(C.current != "light"))
        for child in self._notes_win.winfo_children():
            self._retint_frame(child, bg=C.panel)
        self._notes_heading.configure(fg=C.text)
        self._notes_detail.configure(fg=C.muted)
        if self._notes_install_btn is not None:
            self._notes_install_btn.master.configure(bg=C.fill)
            self._notes_install_btn.configure(
                bg=C.fill, fg=C.fill_fg, activebackground=C.fill_hover, activeforeground=C.fill_fg,
            )
        self._style_release_notes()
