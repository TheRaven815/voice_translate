"""Ayarlar penceresinin kurulumu, yerleşimi, dili ve teması."""


from __future__ import annotations

import contextlib
import time
import tkinter as tk
from tkinter import messagebox

from ahenk.audio.source_mute import DUB_BACKGROUND
from ahenk.core import config
from ahenk.core.i18n import get_ui_lang, set_ui_lang, t
from ahenk.core.languages import display_name, lang_code_to_name, src_code_to_name
from ahenk.gui.paint import conceal, reveal, steadily, steady
from ahenk.gui.theme import C, dark_titlebar, px
from ahenk.gui.widgets.controls import FlatButton, IconButton, ScrollBar, TextButton
from ahenk.gui.widgets.toggles import CheckToggle, LevelSlider
from ahenk.gui.win32 import dialog_area, open_url, place_dialog
from ahenk.gui.windows.settings_actions import SettingsActionsMixin


class SettingsDialogMixin(SettingsActionsMixin):
    """App sınıfı için Ayarlar penceresi."""

    def _open_settings(self):
        if self._settings is not None and self._settings.winfo_exists():
            self._settings.deiconify()
            self._settings.lift()
            self._settings.focus_set()
            return
        self._drain_window_events()
        pop = tk.Toplevel(self)
        pop.withdraw()
        self._settings = pop
        pop.title(t("settings"))
        pop.configure(bg=C.panel)
        pop.resizable(False, True)
        pop.transient(self)
        dark_titlebar(pop, dark=(self._theme != "light"))
        pop.protocol("WM_DELETE_WINDOW", self._request_close_settings)
        pop.bind("<Escape>", lambda _e: self._request_close_settings())

        footer = tk.Frame(pop, bg=C.panel, padx=px(22), pady=px(10))
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        host = tk.Frame(pop, bg=C.panel)
        host.pack(fill=tk.BOTH, expand=True)
        canvas = tk.Canvas(
            host, bg=C.panel, highlightthickness=0, bd=0, takefocus=0
        )
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll = ScrollBar(host, canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        self._settings_canvas = canvas
        self._settings_scroll = scroll
        main = tk.Frame(canvas, bg=C.panel, padx=px(22), pady=px(8))
        main_id = canvas.create_window((0, 0), window=main, anchor="nw")
        self._settings_main, self._settings_footer = main, footer
        main.bind("<Configure>", lambda _e: self._sync_settings_scroll())

        def _on_canvas_configure(event):
            canvas.itemconfigure(main_id, width=event.width)
            self._sync_settings_scroll()

        canvas.bind("<Configure>", _on_canvas_configure)

        def _on_settings_wheel(event):
            if event.widget is getattr(self, "_glossary_text", None):
                return
            if not scroll.winfo_manager():
                return
            canvas.yview_scroll(int(-event.delta / 120), "units")

        pop.bind("<MouseWheel>", _on_settings_wheel)

        def _dialog_btn(
            parent,
            label: str,
            command,
            *,
            primary: bool = False,
            side: str = tk.LEFT,
            padx: tuple = (0, 0),
        ) -> tk.Button:
            wrap = tk.Frame(parent, bg=C.fill if primary else C.line, bd=0, highlightthickness=0)
            wrap.pack(side=side, padx=padx)
            btn = FlatButton(
                wrap,
                text=label,
                font=self.font_ui,
                bg=C.fill if primary else C.panel,
                fg=C.fill_fg if primary else C.text,
                activebackground=C.fill_hover if primary else C.hover,
                activeforeground=C.fill_fg if primary else C.text,
                padx=px(14),
                pady=px(4),
                cursor="hand2",
                command=command,
            )
            btn.pack(padx=1, pady=1)
            btn._rest_bg = C.fill if primary else C.panel
            btn._hover_bg = C.fill_hover if primary else C.hover
            btn._primary = primary
            btn.bind("<Enter>", lambda _e, b=btn: b.configure(bg=b._hover_bg))
            btn.bind("<Leave>", lambda _e, b=btn: b.configure(bg=b._rest_bg))
            return btn

        self._settings_refs = {}
        self._ui_lang_btns = {}
        self._settings_tab_btns = {}
        self._settings_choices = {}

        tab_bar = tk.Frame(main, bg=C.panel)
        tab_bar.pack(fill=tk.X, pady=px((0, 6)))
        for tab_key, label_key in (("general", "tab_general"), ("translation", "tab_translation")):
            t_btn = FlatButton(
                tab_bar,
                text=t(label_key),
                font=self.font_ui,
                padx=px(12),
                pady=px(3),
                cursor="hand2",
                command=lambda target=tab_key: self._switch_settings_tab(target),
            )
            t_btn.pack(side=tk.LEFT, padx=px((0, 6)))
            self._settings_tab_btns[tab_key] = t_btn

        tab_general = tk.Frame(main, bg=C.panel)
        tab_translation = tk.Frame(main, bg=C.panel)
        self._settings_tab_frames = {
            "general": tab_general,
            "translation": tab_translation,
        }
        self._settings_active_tab = "general"
        tab_general.pack(fill=tk.X)
        self._style_settings_tabs()

        # -- Sekme 1: Genel ----------------------------------------------
        lang_row = tk.Frame(tab_general, bg=C.panel)
        lang_row.pack(fill=tk.X)
        self._settings_refs["ui_title"] = tk.Label(
            lang_row,
            text=t("ui_language"),
            font=(self.font_ui[0], self.font_ui[1], "bold"),
            fg=C.text,
            bg=C.panel,
            anchor="w",
        )
        self._settings_refs["ui_title"].pack(side=tk.LEFT, expand=True, fill=tk.X)

        for code, label in (("tr", "Türkçe"), ("en", "English")):
            lang_btn = FlatButton(
                lang_row,
                text=label,
                font=self.font_ui,
                padx=px(14),
                pady=px(3),
                cursor="hand2",
                command=lambda value=code: self._set_ui_language(value),
            )
            lang_btn.pack(side=tk.LEFT, padx=px((6, 0)))
            self._ui_lang_btns[code] = lang_btn
        self._style_lang_buttons()

        tk.Frame(tab_general, bg=C.line, height=1).pack(fill=tk.X, pady=px((6, 5)))

        # -- API anahtarı ------------------------------------------------
        sec_h = tk.Frame(tab_general, bg=C.panel)
        sec_h.pack(fill=tk.X, pady=(1, 0))
        self._settings_refs["api_title"] = tk.Label(
            sec_h,
            text=t("api_key_section"),
            font=(self.font_ui[0], self.font_ui[1], "bold"),
            fg=C.text,
            bg=C.panel,
        )
        self._settings_refs["api_title"].pack(side=tk.LEFT)

        link_lbl = TextButton(
            sec_h, text=t("get_key"), font=self.font_ui, fg=C.dim, bg=C.panel,
            command=lambda: open_url("https://aistudio.google.com/apikey"),
        )
        link_lbl.pack(side=tk.RIGHT)
        link_lbl.bind("<Enter>", lambda _e: link_lbl.configure(fg=C.text))
        link_lbl.bind("<Leave>", lambda _e: link_lbl.configure(fg=C.dim))
        self._settings_refs["link"] = link_lbl

        key_row = tk.Frame(tab_general, bg=C.panel)
        key_row.pack(fill=tk.X, pady=px((6, 0)))
        self.key_edge = tk.Frame(key_row, bg=C.line, bd=0, highlightthickness=0)
        self.key_edge.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Taslak yalnız Kaydet ile geçerli olur; Kapat yazılanı atar. Ortamdan
        # gelen anahtar burada gösterilmez, yoksa Kaydet onu diske yazardı.
        self._key_draft_var = tk.StringVar(value=self._cfg.api_key)
        self.key_entry = tk.Entry(
            self.key_edge,
            textvariable=self._key_draft_var,
            show="•",
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
            insertbackground=C.text,
            disabledbackground=C.rail,
            disabledforeground=C.dim,
            relief="flat",
            highlightthickness=0,
            bd=0,
        )
        self.key_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(1, 0), pady=1, ipady=px(4))
        self.key_entry.bind("<Return>", lambda _e: self.save_key())

        self.mask_btn = IconButton(
            self.key_edge, "eye", self._toggle_key_mask, bg=C.panel,
            tooltip=t("show_key"),
        )
        self.mask_btn.pack(side=tk.RIGHT, fill=tk.Y, pady=1, padx=(0, 1))

        running = self.worker is not None and self.worker.is_alive()
        if running:
            self.key_entry.configure(state=tk.DISABLED)

        self._settings_status = tk.Label(
            tab_general, text=t("key_from_env") if config.env_api_key() else "",
            font=self.font_ui, fg=C.dim, bg=C.panel, anchor="w", justify="left", wraplength=px(440),
        )
        self._settings_status.pack(anchor="w", fill=tk.X, pady=px((3, 0)))
        tk.Frame(tab_general, bg=C.line, height=1).pack(fill=tk.X, pady=px((5, 5)))
        self._settings_refs["dub_title"] = tk.Label(
            tab_general, text=t("dub_section"), font=(self.font_ui[0], self.font_ui[1], "bold"),
            fg=C.text, bg=C.panel, anchor="w",
        )
        self._settings_refs["dub_title"].pack(fill=tk.X)
        self._settings_refs["dub_desc"] = tk.Label(
            tab_general, text=t("dub_summary"), font=self.font_ui, fg=C.muted, bg=C.panel,
            anchor="w", justify="left", wraplength=px(440),
        )
        self._settings_refs["dub_desc"].pack(fill=tk.X, pady=px((2, 5)))
        self._dub_var = tk.BooleanVar(value=bool(self.dub_mute_source))
        self._dub_toggle = CheckToggle(
            tab_general,
            text=t("dub_toggle"),
            variable=self._dub_var,
            command=self._on_dub_toggle,
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
        )
        self._dub_toggle.pack(fill=tk.X)
        self._dub_bg_var = tk.BooleanVar(value=bool(self.dub_background) and not self.dub_mute_source)
        self._dub_bg_toggle = CheckToggle(
            tab_general,
            text=t("dub_background"),
            variable=self._dub_bg_var,
            command=self._on_dub_background,
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
        )
        self._dub_bg_toggle.pack(fill=tk.X, pady=px((2, 0)))
        gain_row = tk.Frame(tab_general, bg=C.panel)
        gain_row.pack(fill=tk.X, pady=px((4, 0)))
        self._dub_bg_gain_lbl = tk.Label(
            gain_row, text=t("dub_background_level"), anchor="w",
            font=self.font_ui, fg=C.muted, bg=C.panel,
        )
        self._dub_bg_gain_lbl.pack(side=tk.LEFT)
        self._settings_refs["dub_level"] = self._dub_bg_gain_lbl
        self._dub_bg_pct_lbl = tk.Label(
            gain_row, text="", width=5, anchor="e",
            font=self.font_ui, fg=C.text, bg=C.panel,
        )
        self._dub_bg_pct_lbl.pack(side=tk.RIGHT)
        percent = int(round(self._clamp_bed_gain(self.dub_background_gain) * 100))
        self._dub_bg_gain_var = tk.IntVar(value=max(0, min(100, percent)))
        self._dub_gain_ui = False
        self._dub_bg_scale = LevelSlider(
            gain_row,
            variable=self._dub_bg_gain_var,
            command=self._on_dub_background_gain,
            from_=0,
            to=100,
            bg=C.panel,
        )
        self._dub_bg_scale.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=px((10, 8)))
        self._style_dub_scale()
        self._refresh_dub_gain_label()
        self._sync_dub_gain_controls()
        self._dub_gain_ui = True
        tk.Frame(tab_general, bg=C.line, height=1).pack(fill=tk.X, pady=px((6, 5)))
        self._settings_refs["shortcuts_title"] = tk.Label(
            tab_general, text=t("shortcuts"), font=(self.font_ui[0], self.font_ui[1], "bold"),
            fg=C.text, bg=C.panel, anchor="w",
        )
        self._settings_refs["shortcuts_title"].pack(fill=tk.X)
        self._settings_refs["shortcuts_title"].pack_configure(pady=px((0, 4)))

        self._mute_shortcut_var = tk.StringVar(value=self.mute_shortcut)
        self._start_stop_shortcut_var = tk.StringVar(value=self.start_stop_shortcut)
        self._pause_shortcut_var = tk.StringVar(value=getattr(self, "pause_shortcut", ""))
        self._settings_refs["shortcut_labels"] = []

        def _shortcut_row(label_key: str, variable: tk.StringVar) -> tk.Entry:
            row = tk.Frame(tab_general, bg=C.panel)
            row.pack(fill=tk.X, pady=1)
            label = tk.Label(
                row, text=t(label_key), width=25, anchor="w", font=self.font_ui, fg=C.muted,
                bg=C.panel,
            )
            label.pack(side=tk.LEFT)
            self._settings_refs["shortcut_labels"].append((label, label_key))
            edge = tk.Frame(row, bg=C.line)
            edge.pack(side=tk.RIGHT, fill=tk.X, expand=True)
            entry = tk.Entry(
                edge, textvariable=variable, font=self.font_ui, bg=C.panel, fg=C.text,
                insertbackground=C.text, justify=tk.CENTER, relief="flat", bd=0,
                highlightthickness=0, cursor="hand2",
            )
            entry.pack(fill=tk.X, padx=1, pady=1, ipady=px(2))
            entry.bind("<KeyPress>", lambda event, var=variable: self._capture_shortcut(event, var))
            entry.bind("<FocusIn>", lambda _e: self._suspend_global_hotkeys())
            entry.bind("<FocusOut>", lambda _e: self._resume_global_hotkeys())
            return entry

        self._mute_shortcut_entry = _shortcut_row("mute_shortcut", self._mute_shortcut_var)
        self._start_stop_shortcut_entry = _shortcut_row("start_stop_shortcut", self._start_stop_shortcut_var)
        self._pause_shortcut_entry = _shortcut_row("pause_shortcut", self._pause_shortcut_var)
        self._push_to_talk_var = tk.BooleanVar(value=bool(getattr(self, "push_to_talk", False)))
        self._push_to_talk_toggle = CheckToggle(
            tab_general,
            text=t("push_to_talk_toggle"),
            variable=self._push_to_talk_var,
            command=self._on_push_to_talk_toggle,
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
        )
        self._push_to_talk_toggle.pack(fill=tk.X, pady=px((3, 0)))
        self._shortcut_status = tk.Label(
            tab_general, text=t("shortcut_hint"), font=self.font_ui, fg=C.muted, bg=C.panel, anchor="w",
            justify="left", wraplength=px(410),
        )
        self._shortcut_status.pack(fill=tk.X, pady=px((2, 0)))

        # Pencere görünmeden kurulur: sonradan kurulursa sekmeye geçince pencere büyür.
        self._build_translation_settings(tab_translation, _dialog_btn)
        self._finish_settings_dialog(pop, main, footer, scroll, key_row, _dialog_btn)

    def _build_translation_settings(self, tab_translation, _dialog_btn):
        self._settings_refs["audio_overlay_title"] = tk.Label(
            tab_translation,
            text=t("audio_overlay_section"),
            font=(self.font_ui[0], self.font_ui[1], "bold"),
            fg=C.text,
            bg=C.panel,
            anchor="w",
        )
        self._settings_refs["audio_overlay_title"].pack(fill=tk.X)

        alpha_row = tk.Frame(tab_translation, bg=C.panel)
        alpha_row.pack(fill=tk.X, pady=px((5, 0)))
        self._settings_refs["opacity_lbl"] = tk.Label(
            alpha_row, text=t("overlay_opacity"), anchor="w",
            font=self.font_ui, fg=C.muted, bg=C.panel,
        )
        self._settings_refs["opacity_lbl"].pack(side=tk.LEFT)
        self._overlay_alpha_pct_lbl = tk.Label(
            alpha_row, text="", width=5, anchor="e",
            font=self.font_ui, fg=C.text, bg=C.panel,
        )
        self._overlay_alpha_pct_lbl.pack(side=tk.RIGHT)
        alpha_pct = max(20, min(100, int(round(self._clamp_overlay_alpha(getattr(self, "overlay_alpha", 0.92)) * 100))))
        self._overlay_alpha_var = tk.IntVar(value=alpha_pct)
        self._overlay_alpha_ui = False
        self._overlay_alpha_scale = LevelSlider(
            alpha_row,
            variable=self._overlay_alpha_var,
            command=self._on_overlay_alpha_slider,
            from_=20,
            to=100,
            bg=C.panel,
        )
        self._overlay_alpha_scale.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=px((10, 8)))
        self._refresh_overlay_alpha_label()
        self._overlay_alpha_ui = True

        self._build_choice_row(
            tab_translation, "overlay_lines", ((1, "1"), (2, "2"), (3, "3")), self._set_overlay_lines,
        )
        self._build_choice_row(
            tab_translation, "overlay_hide_s",
            ((0, None), *((s, s) for s in (5, 10, 30))), self._set_overlay_hide,
        )

        self._dub_ducking_var = tk.BooleanVar(value=bool(getattr(self, "dub_ducking", True)))
        self._dub_ducking_toggle = CheckToggle(
            tab_translation,
            text=t("dub_ducking_toggle"),
            variable=self._dub_ducking_var,
            command=self._on_dub_ducking_toggle,
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
        )
        self._dub_ducking_toggle.pack(fill=tk.X, pady=px((6, 0)))
        self._mic_preview_var = tk.BooleanVar(value=self.mic_preview)
        self._mic_preview_toggle = CheckToggle(
            tab_translation,
            text=t("mic_preview_toggle"),
            variable=self._mic_preview_var,
            command=self._on_mic_preview_toggle,
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
        )
        self._mic_preview_toggle.pack(fill=tk.X, pady=px((3, 0)))

        tk.Frame(tab_translation, bg=C.line, height=1).pack(fill=tk.X, pady=px((8, 7)))

        self._settings_refs["glossary_title"] = tk.Label(
            tab_translation,
            text=t("glossary_section"),
            font=(self.font_ui[0], self.font_ui[1], "bold"),
            fg=C.text,
            bg=C.panel,
            anchor="w",
        )
        self._settings_refs["glossary_title"].pack(fill=tk.X)
        self._settings_refs["glossary_hint"] = tk.Label(
            tab_translation,
            text=t("glossary_hint"),
            font=self.font_ui,
            fg=C.muted,
            bg=C.panel,
            anchor="w",
            justify="left",
            wraplength=px(410),
        )
        self._settings_refs["glossary_hint"].pack(fill=tk.X, pady=px((2, 5)))
        self._glossary_edge = tk.Frame(tab_translation, bg=C.line, bd=0, highlightthickness=0)
        self._glossary_edge.pack(fill=tk.X)
        self._glossary_text = tk.Text(
            self._glossary_edge,
            height=4,
            wrap=tk.WORD,
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
            insertbackground=C.text,
            selectbackground=C.select,
            selectforeground=C.text,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=px(6),
            pady=px(4),
            undo=True,
        )
        self._glossary_text.pack(fill=tk.X, padx=1, pady=1)
        if getattr(self, "glossary", ""):
            self._glossary_text.insert("1.0", self.glossary)

        tk.Frame(tab_translation, bg=C.line, height=1).pack(fill=tk.X, pady=px((8, 7)))

        self._settings_refs["history_title"] = tk.Label(
            tab_translation,
            text=t("history_section"),
            font=(self.font_ui[0], self.font_ui[1], "bold"),
            fg=C.text,
            bg=C.panel,
            anchor="w",
        )
        self._settings_refs["history_title"].pack(fill=tk.X)
        self._settings_refs["history_hint"] = tk.Label(
            tab_translation, text=t("history_hint"), anchor="w", justify="left",
            font=self.font_ui, fg=C.muted, bg=C.panel, wraplength=px(410),
        )
        self._settings_refs["history_hint"].pack(fill=tk.X, pady=px((2, 0)))
        self._save_history_var = tk.BooleanVar(value=bool(getattr(self, "save_history", False)))
        self._save_history_toggle = CheckToggle(
            tab_translation,
            text=t("save_history_toggle"),
            variable=self._save_history_var,
            command=self._on_save_history_toggle,
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
        )
        self._save_history_toggle.pack(fill=tk.X, pady=px((4, 0)))

        hist_actions = tk.Frame(tab_translation, bg=C.panel)
        hist_actions.pack(fill=tk.X, pady=px((8, 0)))
        self._view_history_btn = _dialog_btn(hist_actions, t("view_history"), self._open_history, side=tk.LEFT)
        self._clear_history_btn = _dialog_btn(
            hist_actions, t("clear_history"), self._clear_history_action, side=tk.LEFT, padx=px((8, 0))
        )
        self._history_status = tk.Label(
            tab_translation, text="", font=self.font_ui, fg=C.live, bg=C.panel, anchor="w"
        )
        self._history_status.pack(fill=tk.X, pady=px((4, 0)))

    def _build_choice_row(self, parent, setting: str, choices, command) -> None:
        """Etiket ve yan yana seçenek düğmeleri; seçim hemen uygulanır."""
        row = tk.Frame(parent, bg=C.panel)
        row.pack(fill=tk.X, pady=px((5, 0)))
        label = tk.Label(row, font=self.font_ui, fg=C.muted, bg=C.panel, anchor="w")
        label.pack(side=tk.LEFT, expand=True, fill=tk.X)
        self._settings_refs[f"{setting}_lbl"] = label

        def choose(value) -> None:
            command(value)
            self._style_choice_rows()

        buttons = {}
        for value, _text in choices:
            btn = FlatButton(
                row, font=self.font_ui, padx=px(10), pady=px(3), cursor="hand2",
                command=lambda v=value: choose(v),
            )
            btn.pack(side=tk.LEFT, padx=px((4, 0)))
            btn.bind("<Enter>", lambda _e, b=btn: b.configure(bg=b._hover_bg))
            btn.bind("<Leave>", lambda _e, b=btn: b.configure(bg=b._rest_bg))
            buttons[value] = btn
        self._settings_choices[setting] = buttons
        self._style_choice_rows()

    def _style_choice_rows(self) -> None:
        for setting, buttons in self._settings_choices.items():
            self._settings_refs[f"{setting}_lbl"].configure(
                text=t("overlay_hide" if setting == "overlay_hide_s" else setting)
            )
            for value, btn in buttons.items():
                if setting == "overlay_hide_s":
                    text = t("overlay_hide_seconds").format(s=value) if value else t("overlay_hide_never")
                else:
                    text = str(value)
                self._style_segment(btn, selected=value == getattr(self, setting), text=text)

    @staticmethod
    def _style_segment(btn, *, selected: bool, rest_fg: str | None = None, **options) -> None:
        """Yan yana seçeneklerden (sekme, dil, altyazı) birinin görünümü."""
        btn._rest_bg = C.fill if selected else C.panel
        btn._hover_bg = C.fill_hover if selected else C.hover
        btn.configure(
            bg=btn._rest_bg,
            fg=C.fill_fg if selected else (rest_fg or C.text),
            activebackground=btn._hover_bg,
            activeforeground=C.fill_fg if selected else C.text,
            **options,
        )

    def _finish_settings_dialog(self, pop, main, footer, scroll, key_row, _dialog_btn):
        btn_row = footer

        self._reset_btn = _dialog_btn(btn_row, t("reset_settings"), self._reset_settings)
        self.test_key_btn = _dialog_btn(key_row, t("test"), self._test_api_key, side=tk.RIGHT, padx=px((8, 0)))
        self.save_key_btn = _dialog_btn(btn_row, t("save"), self._save_settings, primary=True, side=tk.RIGHT, padx=px((8, 0)))
        self._save_status = tk.Label(
            btn_row, text="", font=self.font_ui, fg=C.live, bg=C.panel, anchor="w"
        )
        self._save_status.pack(side=tk.LEFT, padx=px((10, 0)))
        self._save_status_key = None
        self._settings_close_btn = _dialog_btn(
            btn_row, t("close"), self._request_close_settings, side=tk.RIGHT
        )

        self._settings_auto_h = place_dialog(pop, self, *self._settings_size())[1]
        pop.minsize(1, min(px(240), self._settings_auto_h))
        reveal(pop)
        if self._settings is not pop:  # Açılırken gelen bir tuş pencereyi kapattı.
            return
        with contextlib.suppress(tk.TclError):
            pop.grab_set()
        self.key_entry.focus_set()

    def _settings_size(self) -> tuple[int, int]:
        """Bütün sekmelerin kaydırmasız sığdığı boyut; ekrana sığmazsa kaydırma payı eklenir.

        Sekme değiştirmek pencereyi oynatmasın diye en büyük sekmeye göre hesaplanır.
        """
        self._settings.update_idletasks()
        main, footer = self._settings_main, self._settings_footer
        tabs = self._settings_tab_frames
        shown = tabs[self._settings_active_tab]
        extra_w = max(tab.winfo_reqwidth() for tab in tabs.values()) - shown.winfo_reqwidth()
        extra_h = max(tab.winfo_reqheight() for tab in tabs.values()) - shown.winfo_reqheight()
        width = max(px(460), main.winfo_reqwidth() + extra_w + 2, footer.winfo_reqwidth())
        height = main.winfo_reqheight() + extra_h + footer.winfo_reqheight()
        max_height = dialog_area(self)[3] - px(80)
        return (width, height) if height <= max_height else (width + px(12), max_height)

    def _fit_settings(self) -> None:
        """Dil veya yazı değişince pencereyi içeriğe göre büyütür; küçültmez.

        Yüksekliği kullanıcı değiştirdiyse ona dokunulmaz, kaydırma çubuğu çıkar.
        """
        pop = self._settings
        need_w, need_h = self._settings_size()
        width, height = pop.winfo_width(), pop.winfo_height()
        if height == self._settings_auto_h:
            self._settings_auto_h = need_h = max(height, need_h)
        else:
            need_h = height
        if (need_w, need_h) > (width, 0) or need_h != height:
            place_dialog(pop, self, max(width, need_w), need_h)
            pop.update_idletasks()
        self._sync_settings_scroll()

    def _sync_settings_scroll(self) -> None:
        canvas, scroll = self._settings_canvas, self._settings_scroll
        content = self._settings_main.winfo_reqheight()
        canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), content))
        needed = content > canvas.winfo_height() > 1
        if needed and not scroll.winfo_manager():
            scroll.pack(side=tk.RIGHT, fill=tk.Y)
        elif not needed and scroll.winfo_manager():
            scroll.pack_forget()
            canvas.yview_moveto(0.0)

    def _style_settings_tabs(self) -> None:
        active = getattr(self, "_settings_active_tab", "general")
        for key, btn in getattr(self, "_settings_tab_btns", {}).items():
            if not btn.winfo_exists():
                continue
            self._style_segment(btn, selected=key == active, rest_fg=C.muted)
            btn.bind("<Enter>", lambda _e, b=btn: b.configure(bg=b._hover_bg))
            btn.bind("<Leave>", lambda _e, b=btn: b.configure(bg=b._rest_bg))

    def _switch_settings_tab(self, tab: str) -> None:
        frames = getattr(self, "_settings_tab_frames", {})
        if tab not in frames or tab == self._settings_active_tab:
            return
        # Pencere açılırken en büyük sekmeye göre boyutlandı; burada yeniden ölçülmez.
        with steady(self, self._settings):
            frames[self._settings_active_tab].pack_forget()
            self._settings_active_tab = tab
            frames[tab].pack(fill=tk.X)
            self._style_settings_tabs()
            self._settings_canvas.yview_moveto(0.0)

    def _style_lang_buttons(self) -> None:
        current = get_ui_lang()
        for code, btn in self._ui_lang_btns.items():
            if not btn.winfo_exists():
                continue
            self._style_segment(btn, selected=code == current)
            btn.bind("<Enter>", lambda _e, b=btn: b.configure(bg=b._hover_bg))
            btn.bind("<Leave>", lambda _e, b=btn: b.configure(bg=b._rest_bg))

    @steadily
    def _set_ui_language(self, lang: str) -> None:
        lang = "en" if lang == "en" else "tr"
        if lang == get_ui_lang():
            self._style_lang_buttons()
            return
        set_ui_lang(lang)
        try:
            config.save_preferences(ui_lang=lang)
        except OSError as exc:
            self._append(f"[uyarı] {exc}\n")
        self._retranslate_ui()
        self._retranslate_settings()

    def _retranslate_settings(self) -> None:
        pop = self._settings
        if pop is None or not pop.winfo_exists():
            return
        pop.title(t("settings"))
        for tab_key, label_key in (("general", "tab_general"), ("translation", "tab_translation")):
            t_btn = self._settings_tab_btns.get(tab_key)
            if t_btn is not None and t_btn.winfo_exists():
                t_btn.configure(text=t(label_key))
        refs = self._settings_refs
        for key, value in (
            ("ui_title", t("ui_language")),
            ("api_title", t("api_key_section")),
            ("link", t("get_key")),
            ("dub_title", t("dub_section")),
            ("dub_desc", t("dub_summary")),
            ("dub_level", t("dub_background_level")),
            ("shortcuts_title", t("shortcuts")),
            ("audio_overlay_title", t("audio_overlay_section")),
            ("opacity_lbl", t("overlay_opacity")),
            ("glossary_title", t("glossary_section")),
            ("glossary_hint", t("glossary_hint")),
            ("history_title", t("history_section")),
            ("history_hint", t("history_hint")),
        ):
            widget = refs.get(key)
            if widget is not None and widget.winfo_exists():
                widget.configure(text=value)
        for label, key in refs.get("shortcut_labels", []):
            if label.winfo_exists():
                label.configure(text=t(key))
        if self._dub_toggle is not None and self._dub_toggle.winfo_exists():
            self._dub_toggle.configure(text=t("dub_toggle"))
        if self._dub_bg_toggle is not None and self._dub_bg_toggle.winfo_exists():
            self._dub_bg_toggle.configure(text=t("dub_background"))
        if self._dub_ducking_toggle is not None and self._dub_ducking_toggle.winfo_exists():
            self._dub_ducking_toggle.configure(text=t("dub_ducking_toggle"))
        if self._save_history_toggle is not None and self._save_history_toggle.winfo_exists():
            self._save_history_toggle.configure(text=t("save_history_toggle"))
        if self._push_to_talk_toggle is not None and self._push_to_talk_toggle.winfo_exists():
            self._push_to_talk_toggle.configure(text=t("push_to_talk_toggle"))
        if self._mic_preview_toggle is not None and self._mic_preview_toggle.winfo_exists():
            self._mic_preview_toggle.configure(text=t("mic_preview_toggle"))
        if self._shortcut_status is not None and self._shortcut_status.winfo_exists():
            self._shortcut_status.configure(text=t("shortcut_hint"), fg=C.muted)
        for btn, key in (
            (self.test_key_btn, "test"),
            (self.save_key_btn, "save"),
            (self._settings_close_btn, "close"),
            (self._reset_btn, "reset_settings"),
            (self._view_history_btn, "view_history"),
            (self._clear_history_btn, "clear_history"),
        ):
            if btn is not None and btn.winfo_exists():
                btn.configure(text=t(key))
        if self._save_status_key:
            self._show_save_status(self._save_status_key)
        self._style_lang_buttons()
        self._style_settings_tabs()
        self._style_choice_rows()
        self._fit_settings()

    def _reset_settings(self) -> None:
        parent = self._settings if self._settings is not None and self._settings.winfo_exists() else self
        if not messagebox.askyesno(
            t("reset_settings"), t("reset_settings_confirm"), parent=parent
        ):
            return
        try:
            config.reset()
        except OSError as exc:
            message = t("reset_settings_failed").format(error=exc)
            self._append(f"[hata] {message}\n")
            if self._settings_status is not None and self._settings_status.winfo_exists():
                self._settings_status.configure(text=message, fg=C.warn)
            return
        cfg = config.load()
        self._adopt_reset_settings(cfg)
        self._show_save_status("reset_settings_done")
        self._append(f"[bilgi] {t('reset_settings_done')}\n")

    @steadily
    def _adopt_reset_settings(self, cfg) -> None:
        """Sıfırlanan config'i canlı arayüze uygular (API anahtarı korunur)."""
        self._resetting_settings = True
        try:
            self._cancel_timer("_save_prefs_timer")
            self._cfg = cfg
            self._theme = cfg.theme
            C.apply_theme(cfg.theme)
            set_ui_lang(cfg.ui_lang)
            self.mute_shortcut = cfg.mute_shortcut
            self.start_stop_shortcut = cfg.start_stop_shortcut
            self.pause_shortcut = cfg.pause_shortcut
            self.push_to_talk = bool(getattr(cfg, "push_to_talk", False))
            self.mic_preview = cfg.mic_preview
            self.always_on_top = cfg.always_on_top
            self._set_font_size(cfg.transcript_font_size)
            self.overlay_lines = cfg.overlay_lines
            self.overlay_hide_s = cfg.overlay_hide_s
            self.overlay_font_size = cfg.overlay_font_size
            self.overlay_alpha = cfg.overlay_alpha
            self.overlay_click_through = cfg.overlay_click_through
            self.dub_mute_source = cfg.dub_mute_source
            self.dub_background = cfg.dub_background
            self.dub_background_gain = self._clamp_bed_gain(
                getattr(cfg, "dub_background_gain", DUB_BACKGROUND)
            )
            self.dub_ducking = bool(getattr(cfg, "dub_ducking", True))
            self.glossary = str(getattr(cfg, "glossary", "") or "")
            self.save_history = bool(getattr(cfg, "save_history", False))
            self._history_cutoff = time.time()
            self._history_heard.clear()
            self._history_trans.clear()
            self._input_application_path = cfg.input_application
            self._preferred_input = cfg.input_device
            self._preferred_output = cfg.output_device
            with contextlib.suppress(tk.TclError):
                self.attributes("-topmost", self.always_on_top)
            if hasattr(self, "pin_btn"):
                self.pin_btn.set_accent(self.always_on_top)
            if self._mute_shortcut_var is not None:
                self._mute_shortcut_var.set(self.mute_shortcut)
            if self._start_stop_shortcut_var is not None:
                self._start_stop_shortcut_var.set(self.start_stop_shortcut)
            if self._pause_shortcut_var is not None:
                self._pause_shortcut_var.set(self.pause_shortcut)
            if self._push_to_talk_var is not None:
                self._push_to_talk_var.set(self.push_to_talk)
            if self._mic_preview_var is not None:
                self._mic_preview_var.set(self.mic_preview)
            if self._dub_var is not None:
                self._dub_var.set(False)
            if self._dub_bg_var is not None:
                self._dub_bg_var.set(False)
            if self._dub_ducking_var is not None:
                self._dub_ducking_var.set(self.dub_ducking)
            if self._dub_bg_gain_var is not None:
                self._dub_gain_ui = False
                self._dub_bg_gain_var.set(
                    int(round(self._clamp_bed_gain(self.dub_background_gain) * 100))
                )
                self._dub_gain_ui = True
            if self._overlay_alpha_var is not None:
                self._overlay_alpha_ui = False
                self._overlay_alpha_var.set(int(round(self.overlay_alpha * 100)))
                self._overlay_alpha_ui = True
            self._refresh_overlay_alpha_label()
            if self._glossary_text is not None and self._glossary_text.winfo_exists():
                self._glossary_text.delete("1.0", tk.END)
                if self.glossary:
                    self._glossary_text.insert("1.0", self.glossary)
            if self._save_history_var is not None:
                self._save_history_var.set(self.save_history)
            self._refresh_dub_gain_label()
            self._sync_dub_gain_controls()
            self.src_var.set(display_name(src_code_to_name(cfg.src_lang)))
            self.dst_var.set(display_name(lang_code_to_name(cfg.dst_lang)))
            if not self._worker_alive():
                self._applying_devices = True
                try:
                    self.in_var.set("")
                    self.out_var.set("")
                finally:
                    self._applying_devices = False
            try:
                self.refresh_devices(async_scan=True)
            except Exception as exc:
                self._append(f"[uyarı] {t('devices_refresh_failed').format(error=exc)}\n")
            self._hotkeys_suspended = False
            self._restore_global_hotkeys()
            self._refresh_theme()
            self._retranslate_ui()
            self._retranslate_settings()
            self._sync_source_dub()
            if self._overlay is not None and self._overlay.winfo_exists():
                self._overlay.attributes("-alpha", self.overlay_alpha)
                self.overlay_label.configure(font=(self.font_brand[0], self.overlay_font_size, "bold"))
                self._apply_overlay_click_through()
                self._reveal_overlay()
        finally:
            self._resetting_settings = False
            self._save_user_prefs()

    def _refresh_settings_theme(self) -> None:
        if self._settings is None or not self._settings.winfo_exists():
            return
        self._settings.configure(bg=C.panel)
        dark_titlebar(self._settings, dark=(C.current != "light"))
        canvas = getattr(self, "_settings_canvas", None)
        if canvas is not None and canvas.winfo_exists():
            canvas.configure(bg=C.panel)
        scroll = getattr(self, "_settings_scroll", None)
        if scroll is not None and scroll.winfo_exists():
            scroll.update_theme()
        if self.key_edge is not None and self.key_edge.winfo_exists():
            self.key_edge.configure(bg=C.line)
        if self.key_entry is not None and self.key_entry.winfo_exists():
            self.key_entry.configure(
                bg=C.panel,
                fg=C.text,
                insertbackground=C.text,
                disabledbackground=C.rail,
                disabledforeground=C.dim,
            )
        if self.mask_btn is not None and self.mask_btn.winfo_exists():
            self.mask_btn.configure(bg=C.panel)
        for entry in (
            self._mute_shortcut_entry,
            self._start_stop_shortcut_entry,
            self._pause_shortcut_entry,
        ):
            if entry is not None and entry.winfo_exists():
                entry.configure(bg=C.panel, fg=C.text, insertbackground=C.text)
        for child in self._settings.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=C.panel)
            self._retint_frame(child, bg=C.panel)
        for key, widget in self._settings_refs.items():
            if isinstance(widget, tk.Label) and widget.winfo_exists():
                widget.configure(fg=C.text if key.endswith("title") else C.muted)
        for label, _key in self._settings_refs.get("shortcut_labels", []):
            label.configure(fg=C.muted)
        if self._shortcut_status is not None and self._shortcut_status.winfo_exists():
            self._shortcut_status.configure(fg=C.muted)
        self._style_dub_scale()
        self._sync_dub_gain_controls()
        if self._overlay_alpha_scale is not None and self._overlay_alpha_scale.winfo_exists():
            self._overlay_alpha_scale.configure(bg=C.panel)
        if self._overlay_alpha_pct_lbl is not None and self._overlay_alpha_pct_lbl.winfo_exists():
            self._overlay_alpha_pct_lbl.configure(fg=C.text, bg=C.panel)
        for chk in (
            self._dub_toggle,
            self._dub_bg_toggle,
            self._dub_ducking_toggle,
            self._save_history_toggle,
            self._push_to_talk_toggle,
        ):
            if chk is not None and chk.winfo_exists():
                chk.configure(bg=C.panel, fg=C.text)
        if self._glossary_edge is not None and self._glossary_edge.winfo_exists():
            self._glossary_edge.configure(bg=C.line)
        if self._glossary_text is not None and self._glossary_text.winfo_exists():
            self._glossary_text.configure(
                bg=C.panel,
                fg=C.text,
                insertbackground=C.text,
                selectbackground=C.select,
                selectforeground=C.text,
            )
        # Ayarlar diyalog butonlarının (özellikle birincil Kaydet) stilini koru.
        for attr in (
            "test_key_btn",
            "save_key_btn",
            "_settings_close_btn",
            "_reset_btn",
            "_view_history_btn",
            "_clear_history_btn",
        ):
            btn = getattr(self, attr, None)
            try:
                if btn is not None and btn.winfo_exists():
                    primary = bool(getattr(btn, "_primary", False))
                    btn._rest_bg = C.fill if primary else C.panel
                    btn._hover_bg = C.fill_hover if primary else C.hover
                    btn.configure(
                        bg=btn._rest_bg,
                        fg=C.fill_fg if primary else C.text,
                        activebackground=btn._hover_bg,
                        activeforeground=C.fill_fg if primary else C.text,
                    )
                    with contextlib.suppress(tk.TclError):
                        btn.master.configure(bg=C.fill if primary else C.line)
            except tk.TclError:
                pass
        self._style_lang_buttons()
        self._style_settings_tabs()
        self._style_choice_rows()

    def _close_settings(self) -> None:
        if self._settings is None:
            return
        conceal(self._settings)
        self._resume_global_hotkeys()
        for timer_attr, commit_fn in (
            ("_dub_gain_timer", self._commit_dub_gain),
            ("_overlay_alpha_timer", self._commit_overlay_alpha),
        ):
            timer = getattr(self, timer_attr, None)
            if timer is not None:
                with contextlib.suppress(tk.TclError):
                    self.after_cancel(timer)
                setattr(self, timer_attr, None)
                commit_fn()
        with contextlib.suppress(tk.TclError):
            self._settings.grab_release()
        self._settings.destroy()
        self._settings = None
        self.key_entry = None
        self._key_draft_var = None
        self.mask_btn = None
        self.key_edge = None
        self._settings_status = None
        self._settings_close_btn = None
        self._mute_shortcut_var = None
        self._start_stop_shortcut_var = None
        self._pause_shortcut_var = None
        self._mute_shortcut_entry = None
        self._start_stop_shortcut_entry = None
        self._pause_shortcut_entry = None
        self._push_to_talk_var = None
        self._push_to_talk_toggle = None
        self._mic_preview_var = None
        self._mic_preview_toggle = None
        self._shortcut_status = None
        self._dub_var = None
        self._dub_toggle = None
        self._dub_bg_var = None
        self._dub_bg_toggle = None
        self._dub_ducking_var = None
        self._dub_ducking_toggle = None
        self._dub_bg_gain_var = None
        self._dub_bg_scale = None
        self._dub_bg_gain_lbl = None
        self._dub_bg_pct_lbl = None
        self._dub_gain_ui = False
        self._overlay_alpha_var = None
        self._overlay_alpha_scale = None
        self._overlay_alpha_pct_lbl = None
        self._overlay_alpha_ui = False
        self._glossary_edge = None
        self._glossary_text = None
        self._save_history_var = None
        self._save_history_toggle = None
        self._view_history_btn = None
        self._clear_history_btn = None
        self._history_status = None
        self._settings_refs = {}
        self._ui_lang_btns = {}
        self._settings_tab_btns = {}
        self._settings_tab_frames = {}
        self._reset_btn = None
        self._save_status = None
        self._save_status_key = None
        self._settings_canvas = None
        self._settings_scroll = None
        self._settings_main = self._settings_footer = None
        self._settings_choices = {}
        self._refresh_key_notice()
