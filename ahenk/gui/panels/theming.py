"""Açık ve koyu tema geçişi."""

from __future__ import annotations

import contextlib
import tkinter as tk

from ahenk.core import config
from ahenk.gui.paint import steadily
from ahenk.gui.theme import DARK, LIGHT, C, dark_titlebar
from ahenk.gui.widgets.controls import ScrollBar
from ahenk.gui.widgets.search_bar import TranscriptSearchBar


class ThemeMixin:
    """App sınıfının parçası."""

    def toggle_theme(self) -> None:
        new_theme = "light" if C.current == "dark" else "dark"
        self.set_theme(new_theme)

    @steadily
    def set_theme(self, name: str) -> None:
        self._theme = name
        C.apply_theme(name)
        with contextlib.suppress(OSError):
            config.save_preferences(theme=name)
        self._refresh_theme()

    def _refresh_theme(self) -> None:
        self.configure(bg=C.bg)
        self.rail.configure(bg=C.rail)
        self._rail_body.configure(bg=C.rail)
        self._rail_canvas.configure(bg=C.rail)
        self._rail_footer.configure(bg=C.rail)
        self._rail_scroll.update_theme()
        self._v_sep.configure(bg=C.line)
        self.main.configure(bg=C.bg)

        # Rail header
        for f in (self._rail_head, self._rail_title, self._rail_actions, self._rail_st):
            f.configure(bg=C.rail)
        self.brand.configure(fg=C.text, bg=C.rail)
        self.version_lbl.configure(fg=C.dim, bg=C.rail)
        if hasattr(self, "_update_chip"):
            self._update_chip.configure(fg=C.live, bg=C.rail, activeforeground=C.text,
                                        activebackground=C.hover, disabledforeground=C.muted)
        self.status.configure(fg=C.muted, bg=C.rail)
        self.timer_lbl.configure(fg=C.dim, bg=C.rail)
        self._dot.configure(bg=C.rail)
        self.retry_btn.configure(fg=C.text, bg=C.hover, activeforeground=C.text, activebackground=C.line)
        running = self.worker is not None and self.worker.is_alive()
        self._set_status(self._status, **self._status_fields)
        self.meter.configure(bg=C.line)
        downloading = self._download_fraction is not None
        self.meter.itemconfigure(self._meter_bar, fill=C.warn if downloading else C.live)
        if downloading:
            self._paint_download_progress(self._download_fraction or 0.0)

        # Rail icon buttons + theme switch
        for btn in (self.info_btn, self.settings_btn, self.pin_btn, self.overlay_btn):
            btn.configure(bg=C.rail)
        self.pin_btn.set_accent(self.always_on_top)
        self.overlay_btn.set_accent(
            self._overlay is not None and self._overlay.winfo_exists()
        )
        self.theme_btn.configure(bg=C.rail)
        self.theme_btn.sync(animate=True)
        self.refresh_btn._rest_fg = C.dim
        self.refresh_btn.configure(fg=C.dim, bg=C.rail)

        # Rail frames and labels
        for f in (
            self._devices_frame,
            self._fields_frame,
            self._lang_h,
            self._langs_frame,
            self._btns_frame,
        ):
            f.configure(bg=C.rail)
            for child in f.winfo_children():
                if isinstance(child, tk.Label) and child is not self.swap_btn and child is not self.refresh_btn:
                    child.configure(fg=C.muted, bg=C.rail)

        for sep in self._rail_seps:
            sep.configure(bg=C.line)

        # Dropdowns
        for box in (self.in_box, self.out_box, self.src_box, self.dst_box):
            box.update_theme()

        # Swap button
        self.swap_btn.configure(bg=C.rail)
        # Action buttons
        self._sync_action_buttons(running)
        self._refresh_key_notice()

        # Main panes
        for f in (self.heard_h, self.trans_h, self.heard_wrap, self.trans_wrap, self.log_wrap):
            f.configure(bg=C.bg)
        if self._find_bar is not None and self._find_bar.winfo_exists():
            self._find_bar.update_theme()
        for lbl in (self.heard_lbl, self.trans_lbl, self.detected_lbl):
            lbl.configure(fg=C.muted, bg=C.bg)
        self._color_detected_label()
        for btn in (
            self.heard_clear, self.heard_copy, self.heard_export,
            self.trans_clear, self.trans_copy, self.trans_export,
        ):
            btn._rest_fg = C.dim
            btn.configure(fg=C.dim, bg=C.bg)
        for pill in self._jump_pills.values():
            if pill.winfo_exists():
                pill.configure(
                    bg=C.panel,
                    fg=C.accent,
                    activebackground=C.hover,
                    activeforeground=C.text,
                )
                edge = getattr(pill, "_edge", None)
                if edge is not None and edge.winfo_exists():
                    edge.configure(bg=C.accent)

        for sep in (self._main_h_sep, self._main_v_sep):
            sep.configure(bg=C.line)

        for pane in (self.heard, self.trans):
            pane.configure(
                bg=C.bg,
                fg=C.text,
                insertbackground=C.text,
                selectbackground=C.select,
                selectforeground=C.text,
                inactiveselectbackground=C.select,
            )
            pane.tag_configure("body", foreground=C.text)
            TranscriptSearchBar.style_text_tags(pane)

        self.log.configure(
            bg=C.bg,
            fg=C.dim,
            insertbackground=C.dim,
            selectbackground=C.select,
            selectforeground=C.muted,
            inactiveselectbackground=C.select,
        )
        self.log.tag_configure("body", foreground=C.dim)
        self.log.tag_configure("info", foreground=C.muted)
        self.log.tag_configure("warn", foreground=C.warn)
        self.log.tag_configure("err", foreground=C.err)
        dark_titlebar(self, dark=(C.current != "light"))
        self._refresh_settings_theme()
        self._refresh_overlay_theme()
        self._refresh_dialog_themes()

    def _retint_frame(self, widget, *, bg: str) -> None:
        """Açık diyaloglarda (Ayarlar/Hakkında) tema geçişini tüm içeriğe uygular."""
        for child in widget.winfo_children():
            if child in (
                self.key_edge,
                self.key_entry,
                self.mask_btn,
                getattr(self, "_glossary_edge", None),
                getattr(self, "_glossary_text", None),
                getattr(self, "_history_text", None),
                getattr(self, "_history_find_bar", None),
                getattr(self, "_application_list", None),
            ):
                continue
            if isinstance(child, ScrollBar):
                child.update_theme()
            elif isinstance(child, (tk.Frame, tk.Canvas)):
                # Çizgiler önceki temanın çizgi renginde durur; panel rengine boyanmasın.
                is_line = child.cget("bg") in (DARK["line"], LIGHT["line"])
                child.configure(bg=C.line if is_line else bg)
                self._retint_frame(child, bg=bg)
            elif isinstance(child, tk.Label):
                with contextlib.suppress(tk.TclError):
                    child.configure(bg=bg)
            elif isinstance(child, tk.Button):
                with contextlib.suppress(tk.TclError):
                    child.configure(bg=bg, fg=C.text, activebackground=C.hover, activeforeground=C.text)
            elif isinstance(child, tk.Scale):
                with contextlib.suppress(tk.TclError):
                    child.configure(
                        bg=bg, fg=C.text, troughcolor=C.line, activebackground=C.accent,
                        highlightbackground=bg,
                    )
