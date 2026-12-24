"""Ana pencere."""

from __future__ import annotations

import contextlib
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from collections import deque
from pathlib import Path
from tkinter import messagebox
from typing import TYPE_CHECKING

from ahenk.audio.devices import (
    display_input_label,
    is_none_output,
    none_output_label,
)
from ahenk.audio.source_mute import DUB_BACKGROUND, DubWorker, SourceDub
from ahenk.core import config
from ahenk.core.i18n import Status, set_ui_lang, t
from ahenk.core.languages import (
    AUTO_SRC,
    LANGS,
    canonical_name,
    display_language_names,
    display_name,
    display_source_names,
    lang_code_to_name,
    src_code_to_name,
)
from ahenk.core.logger import log_ignored, setup_logging
from ahenk.core.meta import APP_TITLE, __version__
from ahenk.gui.paint import conceal, reveal, steadily
from ahenk.gui.panels.device_panel import DevicePanelMixin
from ahenk.gui.panels.dubbing import DubbingMixin
from ahenk.gui.panels.preview import _InputPreviewMonitor
from ahenk.gui.panels.session import SessionMixin
from ahenk.gui.panels.theming import ThemeMixin
from ahenk.gui.panels.transcript import TranscriptMixin
from ahenk.gui.theme import (
    C,
    apply_icon,
    dark_titlebar,
    pick_fonts,
    prepare_app_id,
    px,
    rescale_tree,
    set_scale,
    ui_scale,
)
from ahenk.gui.widgets.app_list import AppPickerList
from ahenk.gui.widgets.controls import FlatButton, IconButton, ScrollBar, TextButton, make_text_readonly, tab_order
from ahenk.gui.widgets.dropdown import Select
from ahenk.gui.widgets.search_bar import TranscriptSearchBar, find_bar_labels
from ahenk.gui.widgets.toggles import CheckToggle, LevelSlider, ThemeSwitch
from ahenk.gui.win32 import (
    SingleInstanceMixin,
    dialog_area,
    left_button_down,
    monitor_dpi,
    saved_window_rect,
    window_dpi,
)
from ahenk.gui.windows.dialogs import DialogsMixin
from ahenk.gui.windows.overlay import OverlayMixin
from ahenk.gui.windows.settings import SettingsDialogMixin
from ahenk.system.hotkeys import GlobalHotkeys
from ahenk.translation.export import TranscriptItem
from ahenk.update.updater import UpdateInfo, can_self_update, consume_update_error

if TYPE_CHECKING:
    from ahenk.system.notifications import WindowsNotifier
    from ahenk.translation.loop import SystemAudioLoop


LATENCY_STALE_S = 20.0  # Bu süre yeni ölçüm gelmezse gecikme sayısı gösterilmez.

# Günlük satırının başındaki iç işaret -> (renk etiketi, gösterilen metnin anahtarı).
_LOG_MARKS = {
    "[bilgi]": ("info", "tag_info"),
    "[uyarı]": ("warn", "tag_warn"),
    "[hata]": ("err", "tag_error"),
}


def _format_elapsed(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


class App(
    SessionMixin,
    TranscriptMixin,
    DevicePanelMixin,
    DubbingMixin,
    ThemeMixin,
    OverlayMixin,
    SettingsDialogMixin,
    DialogsMixin,
    SingleInstanceMixin,
    tk.Tk,
):
    RAIL_WIDTH = 296
    PUMP_BATCH = 64
    PUMP_BUDGET_S = 0.008
    PUMP_LIVE_MS = 50  # Çeviri sürerken metin bekletilmez.
    PUMP_IDLE_MS = 120
    MAX_LOG_LINES = 500
    LOG_TRIM_BATCH = 100

    def __init__(self, activate_signal=None):
        prepare_app_id()
        cfg = config.load()
        self._cfg = cfg
        self._input_application_path = getattr(cfg, "input_application", "")
        self._theme = getattr(cfg, "theme", "dark") or "dark"
        C.apply_theme(self._theme)
        set_ui_lang(getattr(cfg, "ui_lang", "tr"))
        super().__init__()
        self.withdraw()
        self._activate_signal = activate_signal
        self.title(APP_TITLE)
        apply_icon(self)
        rect = saved_window_rect(self, cfg.window_geom)
        # Pencere hangi monitörde açılacaksa baştan onun ölçeğiyle kurulur.
        self._dpi = monitor_dpi(*(rect[0] + rect[2] // 2, rect[1] + rect[3] // 2) if rect else (0, 0))
        if self._dpi:
            self.tk.call("tk", "scaling", self._dpi / 72)
        set_scale(self.winfo_fpixels("1i") / 96)
        # Ekranı kaplarken Tk normal boyutu ve konumu güvenilir vermez; sonuncuları ayrıca tut.
        self._normal_size = rect[2:] if rect else px((960, 580))
        self._normal_position = "+{}+{}".format(*rect) if rect else ""
        self.geometry("{2}x{3}+{0}+{1}".format(*rect) if rect else "{}x{}".format(*self._normal_size))
        self._zoomed = bool(getattr(cfg, "window_zoomed", False))
        self.configure(bg=C.bg)
        self.log_queue: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.loop_obj: SystemAudioLoop | None = None
        self._stopping = threading.Event()
        self._closed = threading.Event()
        self._scan_thread: threading.Thread | None = None
        self._scan_requested = threading.Event()
        self._session_id: int = 0
        self._pending_restart: bool = False
        self.inputs: list = []
        self.outputs: list = []
        self._about: tk.Toplevel | None = None
        self._notes_win: tk.Toplevel | None = None
        self._settings: tk.Toplevel | None = None
        self._application_picker: tk.Toplevel | None = None
        self._application_picker_sources: list = []
        self._application_list: AppPickerList | None = None
        self._app_icons: dict[str, bytes | None] = {}
        self._default_output = ""
        self._devices_changed_id: str | None = None
        self._meter_after_id: str | None = None
        self._save_prefs_timer: str | None = None
        self._restart_timer: str | None = None
        self._pump_after_id: str | None = None
        self._export_thread: threading.Thread | None = None
        self._application_select_btn: tk.Button | None = None
        self._applications: list = []
        self._last_input_label = ""
        self._handling_input_selection = False
        # Çeviride kullanılan anahtar. Ayarlar alanı buna değil taslağa bağlıdır.
        self.key_var: tk.StringVar = tk.StringVar(value=config.resolve_api_key(settings=cfg))
        self._key_draft_var: tk.StringVar | None = None
        # Kullanıcının seçtiği aygıtlar. Takılı değilken geçici olarak başkası
        # kullanılır, ama diske yalnız bunlar yazılır.
        self._preferred_input = cfg.input_device
        self._preferred_output = cfg.output_device
        self._applying_devices = False
        self.key_entry: tk.Entry | None = None
        self.mask_btn: tk.Label | None = None
        self.key_edge: tk.Frame | None = None
        self._settings_status: tk.Label | None = None
        self._settings_close_btn: tk.Button | None = None
        self._update_info: UpdateInfo | None = None
        self._update_check_running = False
        self._update_installing = False
        self._update_cancel: threading.Event | None = None
        self._download_fraction: float | None = None
        self._hotkeys: GlobalHotkeys | None = None
        self._hotkeys_suspended = False
        self._pause_bound = ""  # Şu an sistemde kayıtlı duraklatma kısayolu.
        # Bağlantı kopunca (deneme, toplam, sonraki denemenin zamanı).
        self._reconnect: tuple[int, int, float] | None = None
        self._reconnect_shown: tuple[int, int] | None = None
        self._retry_now = threading.Event()
        self._connection_notifier: WindowsNotifier | None = None
        self._paused = False
        self.translation_muted = False
        self.mute_shortcut = getattr(self._cfg, "mute_shortcut", "Ctrl+Shift+M")
        self.start_stop_shortcut = getattr(self._cfg, "start_stop_shortcut", "Ctrl+Shift+Space")
        self.pause_shortcut = self._cfg.pause_shortcut
        self.push_to_talk = bool(getattr(self._cfg, "push_to_talk", False))
        self._mute_shortcut_var: tk.StringVar | None = None
        self._start_stop_shortcut_var: tk.StringVar | None = None
        self._pause_shortcut_var: tk.StringVar | None = None
        self._mute_shortcut_entry: tk.Entry | None = None
        self._start_stop_shortcut_entry: tk.Entry | None = None
        self._pause_shortcut_entry: tk.Entry | None = None
        self._push_to_talk_var: tk.BooleanVar | None = None
        self._push_to_talk_toggle: CheckToggle | None = None
        self._status = Status.READY
        self._status_fields: dict = {}
        self._ui_lang_btns: dict[str, tk.Button] = {}
        self._settings_refs: dict[str, tk.Widget] = {}
        self._reset_btn: tk.Button | None = None
        self._save_status: tk.Label | None = None
        self._save_status_key: str | None = None
        self._overlay: tk.Toplevel | None = None
        self._overlay_click_style: int | None = None
        self._overlay_pointer_after_id: str | None = None
        self._overlay_hide_id: str | None = None
        self._overlay_idle = False  # Süre dolduğu için gizli; yeni metinle döner.
        self._overlay_controls_visible = False
        self._overlay_controls_interactive = False
        self._rail_seps: list[tk.Frame] = []
        self.always_on_top = getattr(self._cfg, "always_on_top", False)
        self.overlay_open = self._cfg.overlay_open
        self.overlay_lines = self._cfg.overlay_lines
        self.overlay_hide_s = self._cfg.overlay_hide_s
        self.overlay_font_size = getattr(self._cfg, "overlay_font_size", 13)
        self.overlay_alpha = getattr(self._cfg, "overlay_alpha", 0.92)
        self.overlay_click_through = getattr(self._cfg, "overlay_click_through", False)
        self.dub_mute_source = bool(getattr(self._cfg, "dub_mute_source", False))
        self.dub_background = bool(getattr(self._cfg, "dub_background", False))
        if self.dub_mute_source and self.dub_background:
            self.dub_background = False
        self.dub_background_gain = self._clamp_bed_gain(
            getattr(self._cfg, "dub_background_gain", DUB_BACKGROUND)
        )
        self.dub_ducking = bool(getattr(self._cfg, "dub_ducking", True))
        self.glossary = str(getattr(self._cfg, "glossary", "") or "")
        self.save_history = bool(getattr(self._cfg, "save_history", False))
        self._source_dub = SourceDub()
        self._dub_worker = DubWorker()
        self._dub_logged: tuple | None = None
        self._dub_was_active = False
        self._dub_speech_active = False
        self._dub_var: tk.BooleanVar | None = None
        self._dub_toggle: CheckToggle | None = None
        self._dub_bg_var: tk.BooleanVar | None = None
        self._dub_bg_toggle: CheckToggle | None = None
        self._dub_ducking_var: tk.BooleanVar | None = None
        self._dub_ducking_toggle: CheckToggle | None = None
        self._dub_bg_gain_var: tk.IntVar | None = None
        self._dub_bg_scale: LevelSlider | None = None
        self._dub_bg_gain_lbl: tk.Label | None = None
        self._dub_bg_pct_lbl: tk.Label | None = None
        self._dub_gain_timer: str | None = None
        self._dub_gain_ui = False
        self._overlay_alpha_var: tk.IntVar | None = None
        self._overlay_alpha_scale: LevelSlider | None = None
        self._overlay_alpha_pct_lbl: tk.Label | None = None
        self._overlay_alpha_timer: str | None = None
        self._overlay_alpha_ui = False
        self._glossary_edge: tk.Frame | None = None
        self._glossary_text: tk.Text | None = None
        self.mic_preview = self._cfg.mic_preview
        self._mic_preview_var: tk.BooleanVar | None = None
        self._mic_preview_toggle: CheckToggle | None = None
        self._save_history_var: tk.BooleanVar | None = None
        self._save_history_toggle: CheckToggle | None = None
        self._view_history_btn: tk.Button | None = None
        self._clear_history_btn: tk.Button | None = None
        self._history_status: tk.Label | None = None
        self._history_win: tk.Toplevel | None = None
        self._history_text: tk.Text | None = None
        self._history_find_bar: TranscriptSearchBar | None = None
        self._history_caption: tk.Label | None = None
        self._find_bar: TranscriptSearchBar | None = None
        self._jump_pills: dict[tk.Text, tk.Button] = {}
        self._settings_active_tab = "general"
        self._settings_tab_btns: dict[str, tk.Button] = {}
        self._settings_tab_frames: dict[str, tk.Frame] = {}
        self._overlay_font_cache: tuple[tuple, tkfont.Font] | None = None
        self._overlay_text = ""
        self.transcript_items: list[TranscriptItem] = []
        self._transcript_spill_path: Path | None = None
        self.session_start_time: float | None = None
        self._latency_at = 0.0
        self._timeline_start_time: float | None = None
        self._curr_heard_buf = ""
        self._curr_trans_buf = ""
        self._curr_heard_start: float | None = None
        self._curr_trans_start: float | None = None
        self._transcript_last: dict[str, float] = {}
        self._history_heard: deque[TranscriptItem] = deque(maxlen=20)
        self._history_trans: deque[tuple[TranscriptItem, str, str]] = deque()
        self._history_cutoff = float("-inf")
        self._detected_source_code: str | None = None
        self._history_write_q: queue.Queue = queue.Queue()
        self._history_writer: threading.Thread | None = None
        self._history_request = 0
        self._pane_batch: dict[tk.Text, list[str]] | None = None
        # Başlatmadan önce girişten VU besleyen bağımsız önizleme izleyicisi.
        # Oturum çalışırken durdurulur; yakalama/çeviri hattına dokunmaz.
        self._preview = _InputPreviewMonitor()
        setup_logging()
        if self.always_on_top:
            with contextlib.suppress(tk.TclError):
                self.attributes("-topmost", True)
        fonts = pick_fonts(self)
        self.font_ui = fonts["ui"]
        self.font_brand = fonts["brand"]
        self.font_body = fonts["body"]
        self.font_log = fonts["log"]
        self.font_body = (self.font_body[0], self._cfg.transcript_font_size)
        self._build()
        self._fit_minimum_size()
        dark_titlebar(self, dark=(self._theme != "light"))
        reveal(self, (lambda: self.state("zoomed")) if self._zoomed else None)
        if self.overlay_open:
            self._build_overlay()
        self._drop_invalid_shortcuts()
        self._hotkeys = GlobalHotkeys(
            lambda action: self.log_queue.put(("hotkey", action)),
            push_to_talk=self.push_to_talk,
        )
        hotkey_error = self._restore_global_hotkeys()
        if hotkey_error and sys.platform == "win32":
            self._append(f"[uyarı] {t('hotkeys_unavailable').format(error=hotkey_error)}\n")
        if config.read_blocked():
            self._append(f"[hata] {t('config_unreadable_log')}\n")
        self._source_dub.recover()
        self._initial_scan_id: str | None = self.after(1, self._initial_scan)
        self._pump_after_id = self.after(120, self._scheduled_pump)
        self._tick_meter()
        for sequence in ("<Unmap>", "<Map>"):
            self.bind(sequence, lambda e: self._sync_preview_device() if e.widget is self else None, add="+")
        update_error = consume_update_error()
        if update_error:
            self._append(f"[hata] {update_error}\n")
            self.after(250, lambda msg=update_error: messagebox.showerror(t("update_title_short"), msg, parent=self))
        if can_self_update():
            self.after(1500, self._check_for_updates)

    def _cancel_timer(self, attr: str) -> None:
        timer = getattr(self, attr)
        setattr(self, attr, None)
        if timer is not None:
            self.after_cancel(timer)

    def _build(self):
        self.columnconfigure(2, weight=1)
        self.rowconfigure(0, weight=1)

        self.rail = tk.Frame(self, bg=C.rail, width=px(self.RAIL_WIDTH), bd=0, highlightthickness=0)
        self.rail.grid(row=0, column=0, sticky="nsw")
        self.rail.grid_propagate(False)
        self.rail.columnconfigure(0, weight=1)
        self.rail.rowconfigure(1, weight=1)

        self._v_sep = tk.Frame(self, bg=C.line, width=1, bd=0, highlightthickness=0)
        self._v_sep.grid(row=0, column=1, sticky="ns")

        self.main = tk.Frame(self, bg=C.bg, bd=0, highlightthickness=0)
        self.main.grid(row=0, column=2, sticky="nsew")
        self.main.columnconfigure(0, weight=1)
        self.main.columnconfigure(1, weight=1)
        self.main.rowconfigure(2, weight=1)
        self.main.bind("<Configure>", self._track_window_size)
        self.bind("<Configure>", self._track_window_position, add="+")

        self._build_rail(self.rail)
        self._build_main(self.main)
        self.protocol("WM_DELETE_WINDOW", self._request_close)
        self._poll_activate_signal()
        self.bind("<Control-Return>", lambda _e: self._toggle_start_stop())
        self.bind("<F5>", lambda _e: self._toggle_start_stop())
        self.bind("<Control-p>", lambda _e: self.toggle_pause())
        self.bind("<Control-P>", lambda _e: self.toggle_pause())
        self.bind("<Control-f>", self._toggle_find_bar)
        self.bind("<Control-F>", self._toggle_find_bar)
        self.bind("<Escape>", self._on_root_escape, add="+")
        self.bind("<Control-o>", lambda _e: self.toggle_overlay())
        self.bind("<Control-O>", lambda _e: self.toggle_overlay())
        self.bind("<F2>", lambda _e: self.toggle_overlay())
        self.bind("<Control-t>", lambda _e: self.toggle_theme())
        self.bind("<Control-T>", lambda _e: self.toggle_theme())
        self.bind("<F6>", lambda _e: self.toggle_theme())
        self.bind("<Control-comma>", lambda _e: self._open_settings())

    def _track_window_size(self, _event=None) -> None:
        state = self.state()
        if state in ("normal", "zoomed"):  # Simge durumu ikisini de değiştirmez.
            self._zoomed = state == "zoomed"
            if state == "normal":
                self._normal_size = (self.winfo_width(), self.winfo_height())

    def _track_window_position(self, event) -> None:
        # Bağ, alt denetimlerin olaylarını da alır.
        if event.widget is self and self.state() == "normal":
            self._normal_position = self.geometry().lstrip("0123456789x")

    def _window_geometry(self) -> str:
        """Kaydedilecek konum; ekranı kaplarken boyut ve konum son normal değerlerdir."""
        geometry = self.geometry()
        if self._zoomed:
            width, height = self._normal_size
            geometry = f"{width}x{height}" + (self._normal_position or geometry.lstrip("0123456789x"))
        return geometry

    def _fit_minimum_size(self) -> None:
        """En küçük genişlik, iki bölmenin de başlık düğmelerini sığdırır (dile ve ölçeğe bağlı)."""
        self.update_idletasks()
        pane = max(
            sum(child.winfo_reqwidth() for child in header.winfo_children() if child is not self.detected_lbl)
            for header in (self.heard_h, self.trans_h)
        ) + px(2 * 6 + 16 + 16 + 4)
        area = dialog_area(self)
        width = max(px(780), px(self.RAIL_WIDTH) + 1 + 2 * pane)
        self.minsize(min(width, area[2]), min(px(460), area[3] - px(40)))

    def _check_dpi(self) -> None:
        """Pencere farklı ölçekli monitöre geçtiyse arayüzü o ölçeğe taşır."""
        dpi = window_dpi(self)
        # Sürüklerken boyut değiştirmek pencereyi iki monitör arasında gidip getirir.
        if not dpi or dpi == self._dpi or self.state() == "iconic" or left_button_down():
            return
        self._apply_dpi(dpi)

    @steadily
    def _apply_dpi(self, dpi: int) -> None:
        old, new = ui_scale(), max(1.0, dpi / 96)
        ratio = new / old
        self._dpi = dpi
        for box in (self.in_box, self.out_box, self.src_box, self.dst_box):
            box._close()
        # Taşıma sırasında ara boyutlar normal boyut sayılmasın.
        width, height = self._normal_size
        x = self.winfo_rootx()
        windows = [w for w in self.winfo_children() if isinstance(w, tk.Toplevel)]
        sizes = {w: (w.winfo_width(), w.winfo_height()) for w in windows}
        self.tk.call("tk", "scaling", dpi / 72)
        set_scale(new)
        self._overlay_font_cache = None
        rescale_tree(self, old, new)
        self._dot.coords(self._dot_id, 1, 1, px(9), px(9))
        self._meter_width = -1
        self._fit_minimum_size()
        self._normal_size = (round(width * ratio), round(height * ratio))
        if not self._zoomed:
            # Ortası yerinde kalsın; yoksa küçülünce eski monitöre dönebilir.
            x += (width - self._normal_size[0]) // 2
            rect = saved_window_rect(self, "{}x{}+{}+{}".format(*self._normal_size, x, self.winfo_y()))
            self.geometry("{2}x{3}+{0}+{1}".format(*rect))
        for win, size in sizes.items():
            if win.winfo_exists() and win is not self._overlay:
                win.geometry("{}x{}".format(*(round(value * ratio) for value in size)))
        if self._overlay in sizes:
            self._resize_overlay(*(round(value * ratio) for value in sizes[self._overlay]))

    def _build_rail(self, rail: tk.Frame):
        self._rail_head = tk.Frame(rail, bg=C.rail)
        self._rail_head.grid(row=0, column=0, sticky="ew", padx=px(16), pady=px((18, 8)))

        self._rail_title = tk.Frame(self._rail_head, bg=C.rail)
        self._rail_title.pack(fill=tk.X)
        self.brand = tk.Label(
            self._rail_title, text=APP_TITLE, font=self.font_brand, fg=C.text, bg=C.rail
        )
        self.brand.pack(side=tk.LEFT)
        self.version_lbl = tk.Label(
            self._rail_title, text=f"v{__version__}", font=self.font_ui, fg=C.dim, bg=C.rail
        )
        self.version_lbl.pack(side=tk.LEFT, padx=px((8, 0)), pady=px((2, 0)))
        self._update_chip = FlatButton(
            self._rail_title,
            text="",
            font=self.font_ui,
            fg=C.live,
            bg=C.rail,
            activeforeground=C.text,
            activebackground=C.hover,
            disabledforeground=C.muted,
            cursor="hand2",
            command=self._on_update_chip,padx=px(6), pady=0,
            takefocus=1,
        )
        # The brand determines the title row height, with or without the update button.

        self._rail_actions = tk.Frame(self._rail_head, bg=C.rail)
        self._rail_actions.pack(fill=tk.X, pady=px((10, 0)))

        self.theme_btn = ThemeSwitch(self._rail_actions, self.toggle_theme)
        self.theme_btn.pack(side=tk.LEFT)
        self.info_btn = IconButton(self._rail_actions, "info", self._open_about, tooltip=t("about"))
        self.info_btn.pack(side=tk.RIGHT)
        self.settings_btn = IconButton(
            self._rail_actions, "gear", self._open_settings, tooltip=t("settings")
        )
        self.settings_btn.pack(side=tk.RIGHT, padx=px((0, 6)))
        self.pin_btn = IconButton(self._rail_actions, "pin", self.toggle_pin, tooltip=t("pin"))
        self.pin_btn.pack(side=tk.RIGHT, padx=px((0, 6)))
        self.pin_btn.set_accent(self.always_on_top)
        self.overlay_btn = IconButton(
            self._rail_actions, "subtitle", self.toggle_overlay, tooltip=t("subtitle")
        )
        self.overlay_btn.pack(side=tk.RIGHT, padx=px((0, 6)))
        tab_order(self.theme_btn, self.overlay_btn, self.pin_btn, self.settings_btn, self.info_btn)

        self._rail_st = tk.Frame(self._rail_head, bg=C.rail)
        self._rail_st.pack(anchor="w", pady=px((10, 0)), fill=tk.X)
        self._dot = tk.Canvas(self._rail_st, width=px(10), height=px(10), bg=C.rail, highlightthickness=0, bd=0)
        self._dot.pack(side=tk.LEFT, pady=1)
        self._dot_id = self._dot.create_oval(1, 1, px(9), px(9), fill=C.dim, outline="")
        self.status = tk.Label(self._rail_st, text=t("ready"), font=self.font_ui, fg=C.muted, bg=C.rail)
        self.status.pack(side=tk.LEFT, padx=px((7, 0)))
        self.timer_lbl = tk.Label(
            self._rail_st, text="", width=5, anchor="e", font=self.font_ui, fg=C.dim, bg=C.rail
        )
        self.timer_lbl.pack(side=tk.RIGHT, padx=px((8, 0)))
        self.meter = tk.Canvas(self._rail_st, width=px(56), height=px(8), bg=C.line, highlightthickness=0, bd=0)
        self.meter.pack(side=tk.RIGHT, pady=px(2))
        self._meter_bar = self.meter.create_rectangle(0, 0, 0, px(8), fill=C.live, outline="")
        self._meter_width = 0
        self._timer_text = ""
        # Yeniden bağlanırken gösterge ve sayacın yerini alır.
        self.retry_btn = FlatButton(
            self._rail_st, text=t("retry_now"), command=self._retry_connection,
            font=self.font_ui, fg=C.text, bg=C.hover, activeforeground=C.text, activebackground=C.line,
            cursor="hand2", padx=px(8), pady=0, takefocus=1,
        )

        # Only device/language settings scroll; session controls stay in the footer.
        self._rail_canvas = canvas = tk.Canvas(rail, bg=C.rail, bd=0, highlightthickness=0)
        canvas.grid(row=1, column=0, sticky="nsew")
        self._rail_scroll = ScrollBar(canvas, canvas.yview, bg="rail")
        canvas.configure(yscrollcommand=self._sync_rail_scroll)
        self._rail_body = body = tk.Frame(canvas, bg=C.rail)
        body.columnconfigure(0, weight=1)
        # Genişlik içerikten gelirse ipucunun satır genişliğiyle birbirini sonsuza dek değiştirir.
        body_id = canvas.create_window(0, 0, window=body, anchor="nw", width=px(self.RAIL_WIDTH))
        body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox(body_id)))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(body_id, width=e.width))
        self.bind("<MouseWheel>", self._on_rail_wheel, add="+")
        self.bind("<FocusIn>", self._reveal_rail_focus, add="+")

        self._rail_sep(body, 1)

        self._devices_frame = tk.Frame(body, bg=C.rail)
        self._devices_frame.grid(row=2, column=0, sticky="ew", padx=px(16), pady=px((12, 0)))
        self._devices_frame.columnconfigure(0, weight=1)
        self._device_lbl = tk.Label(
            self._devices_frame, text=t("device"), font=self.font_ui, fg=C.muted, bg=C.rail
        )
        self._device_lbl.grid(row=0, column=0, sticky="w")
        self.refresh_btn = self._text_btn(
            self._devices_frame, t("refresh"), lambda: self.refresh_devices(async_scan=True)
        )
        self.refresh_btn.grid(row=0, column=1, sticky="e")

        self._fields_frame = tk.Frame(body, bg=C.rail)
        self._fields_frame.grid(row=3, column=0, sticky="ew", padx=px(16), pady=px((8, 0)))
        self._fields_frame.columnconfigure(0, weight=1)

        self._input_lbl = tk.Label(
            self._fields_frame, text=t("input"), font=self.font_ui, fg=C.muted, bg=C.rail
        )
        self._input_lbl.grid(row=0, column=0, sticky="w")
        self.in_var = tk.StringVar()
        self.in_box = Select(self._fields_frame, textvariable=self.in_var, values=["[Sistem]"], font=self.font_ui)
        self.in_box.grid(row=1, column=0, sticky="ew", pady=px((3, 4)))
        self.input_hint = tk.Label(
            self._fields_frame, text="", font=self.font_ui, fg=C.muted,
            bg=C.rail, anchor="w", justify=tk.LEFT, wraplength=px(250),
        )
        self.input_hint.grid(row=2, column=0, sticky="ew", pady=px((0, 10)))
        self._fields_frame.bind(
            "<Configure>", lambda event: self.input_hint.configure(wraplength=max(px(100), event.width))
        )
        self._update_input_hint()

        self._output_lbl = tk.Label(
            self._fields_frame, text=t("output"), font=self.font_ui, fg=C.muted, bg=C.rail
        )
        self._output_lbl.grid(row=3, column=0, sticky="w")
        self.out_var = tk.StringVar()
        self.out_box = Select(
            self._fields_frame, textvariable=self.out_var, values=[none_output_label()],
            font=self.font_ui,
        )
        self.out_box.grid(row=4, column=0, sticky="ew", pady=px((3, 0)))

        self._rail_sep(body, 4)

        self._lang_h = tk.Frame(body, bg=C.rail)
        self._lang_h.grid(row=5, column=0, sticky="ew", padx=px(16), pady=px((12, 0)))
        self._language_lbl = tk.Label(
            self._lang_h, text=t("language"), font=self.font_ui, fg=C.muted, bg=C.rail
        )
        self._language_lbl.pack(side=tk.LEFT)

        self._langs_frame = tk.Frame(body, bg=C.rail)
        self._langs_frame.grid(row=6, column=0, sticky="ew", padx=px(16), pady=px((8, 0)))
        self._langs_frame.columnconfigure(0, weight=1)
        self._langs_frame.columnconfigure(2, weight=1)

        cfg = getattr(self, "_cfg", None) or config.load()
        src_val = display_name(src_code_to_name(cfg.src_lang))
        dst_val = display_name(lang_code_to_name(cfg.dst_lang))
        self.src_var = tk.StringVar(value=src_val)
        self.src_box = Select(
            self._langs_frame, textvariable=self.src_var, values=display_source_names(),
            font=self.font_ui,
        )
        self.src_box.grid(row=0, column=0, sticky="ew")

        self.swap_btn = IconButton(
            self._langs_frame, "swap", self._swap_langs, bg=C.rail, tooltip=t("swap")
        )
        self.swap_btn.grid(row=0, column=1, padx=px(2))

        self.dst_var = tk.StringVar(value=dst_val)
        self.dst_box = Select(
            self._langs_frame, textvariable=self.dst_var, values=display_language_names(),
            font=self.font_ui,
        )
        self.dst_box.grid(row=0, column=2, sticky="ew")

        for var in (self.src_var, self.dst_var):
            var.trace_add("write", self._on_runtime_pref_change)
        # Aygıt değişimi oturumu öldürmez: çalışırken hot-swap yapılır,
        # boşta iken VU önizlemesi yeni cihaza geçer; seçim diske yazılır.
        self.in_var.trace_add("write", lambda *_: self._on_input_selected())
        self.out_var.trace_add("write", lambda *_: self._on_output_selected())

        self._rail_footer = tk.Frame(rail, bg=C.rail)
        self._rail_footer.grid(row=2, column=0, sticky="ew")
        self._rail_footer.columnconfigure(0, weight=1)
        self._rail_sep(self._rail_footer, 0)
        self._btns_frame = tk.Frame(self._rail_footer, bg=C.rail)
        self._btns_frame.grid(row=1, column=0, sticky="ew", padx=px(16), pady=px((8, 16)))
        self._btns_frame.columnconfigure(0, weight=1)
        self._btns_frame.columnconfigure(1, weight=1)
        self._btns_frame.columnconfigure(2, weight=1)

        self._key_notice = TextButton(
            self._btns_frame,
            text=t("api_key_missing"),
            command=self._open_settings,
            font=self.font_ui,
            fg=C.warn,
            bg=C.rail,
            anchor="w",
            justify=tk.LEFT,
            wraplength=px(250),
        )
        self._key_notice.grid(row=0, column=0, columnspan=3, sticky="ew", pady=px((0, 10)))
        self._key_notice.bind("<Enter>", lambda _e: self._key_notice.configure(fg=C.accent))
        self._key_notice.bind("<Leave>", lambda _e: self._key_notice.configure(fg=C.warn))

        self.start_btn = self._btn(self._btns_frame, t("start"), self.start)
        self.start_btn._edge.grid(row=1, column=0, sticky="ew", padx=px((0, 3)), ipady=px(4))
        self.pause_btn = self._btn(self._btns_frame, t("pause"), self.toggle_pause)
        self.pause_btn._edge.grid(row=1, column=1, sticky="ew", padx=px(3), ipady=px(4))
        self.stop_btn = self._btn(self._btns_frame, t("stop"), self.stop)
        self.stop_btn._edge.grid(row=1, column=2, sticky="ew", padx=px((3, 0)), ipady=px(4))
        self._sync_action_buttons(running=False)
        self._refresh_key_notice()

    def _sync_rail_scroll(self, first, last):
        self._rail_scroll.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self._rail_scroll.place_forget()
        elif not self._rail_scroll.winfo_manager():
            self._rail_scroll.place(relx=1, anchor="ne", relheight=1)

    def _on_rail_wheel(self, event):
        if str(event.widget).startswith(str(self._rail_canvas)):
            steps = int(event.delta / 120)
            if steps:
                self._rail_canvas.yview_scroll(-steps, "units")
            return "break"

    def _reveal_rail_focus(self, event):
        if not str(event.widget).startswith(f"{self._rail_body}."):
            return
        canvas = self._rail_canvas
        top = event.widget.winfo_rooty() - canvas.winfo_rooty()
        height = canvas.winfo_height()
        bottom = top + event.widget.winfo_height()
        if top < 0 or bottom > height:
            offset = top if top < 0 else bottom - height
            canvas.yview_moveto((canvas.canvasy(0) + offset) / self._rail_body.winfo_height())

    def _build_main(self, main: tk.Frame):
        self._find_bar = TranscriptSearchBar(
            main,
            get_targets=lambda: (getattr(self, "heard", None), getattr(self, "trans", None)),
            font=self.font_ui,
            on_show=lambda: self._find_bar.grid() if self._find_bar is not None else None,
            on_hide=self._on_main_find_hide,
            **find_bar_labels(),
        )
        self._find_bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._find_bar.grid_remove()

        self.heard_h = tk.Frame(main, bg=C.bg)
        self.heard_h.grid(row=1, column=0, sticky="ew", padx=px((16, 8)), pady=px((12, 6)))
        self.heard_lbl = tk.Label(self.heard_h, text=t("heard"), font=self.font_ui, fg=C.muted, bg=C.bg)
        self.heard_lbl.pack(side=tk.LEFT)
        self.detected_lbl = tk.Label(self.heard_h, text="", font=self.font_ui, fg=C.dim, bg=C.bg)
        self.heard_clear = self._text_btn(self.heard_h, t("clear"), lambda: self._clear_pane(self.heard))
        self.heard_clear.pack(side=tk.RIGHT)
        self.heard_export = self._text_btn(self.heard_h, t("export"), self._export_transcripts)
        self.heard_export.pack(side=tk.RIGHT, padx=px((0, 6)))
        self.heard_copy = self._text_btn(self.heard_h, t("copy"), lambda: self._copy_pane(self.heard))
        self.heard_copy.pack(side=tk.RIGHT, padx=px((0, 6)))
        # Son yerleşen: dar pencerede düğmeler değil bu etiket daralır.
        self.detected_lbl.pack(side=tk.LEFT, padx=px((6, 0)))
        self.detected_lbl.bind("<Configure>", lambda _e: self._color_detected_label())
        tab_order(self.heard_copy, self.heard_export, self.heard_clear)
        self.trans_h = tk.Frame(main, bg=C.bg)
        self.trans_h.grid(row=1, column=1, sticky="ew", padx=px((16, 16)), pady=px((12, 6)))
        self.trans_lbl = tk.Label(self.trans_h, text=t("trans"), font=self.font_ui, fg=C.muted, bg=C.bg)
        self.trans_lbl.pack(side=tk.LEFT)
        self.trans_clear = self._text_btn(self.trans_h, t("clear"), lambda: self._clear_pane(self.trans))
        self.trans_clear.pack(side=tk.RIGHT)
        self.trans_export = self._text_btn(self.trans_h, t("export"), self._export_transcripts)
        self.trans_export.pack(side=tk.RIGHT, padx=px((0, 6)))
        self.trans_copy = self._text_btn(self.trans_h, t("copy"), lambda: self._copy_pane(self.trans))
        self.trans_copy.pack(side=tk.RIGHT, padx=px((0, 6)))
        tab_order(self.trans_copy, self.trans_export, self.trans_clear)

        self.heard_wrap = tk.Frame(main, bg=C.bg, bd=0, highlightthickness=0)
        self.trans_wrap = tk.Frame(main, bg=C.bg, bd=0, highlightthickness=0)
        self.heard_wrap.grid(row=2, column=0, sticky="nsew")
        self.trans_wrap.grid(row=2, column=1, sticky="nsew")
        for wrap in (self.heard_wrap, self.trans_wrap):
            wrap.columnconfigure(0, weight=1)
            wrap.rowconfigure(0, weight=1)

        self._main_v_sep = tk.Frame(main, bg=C.line, width=1, bd=0, highlightthickness=0)
        self._main_v_sep.grid(row=1, column=0, rowspan=2, sticky="nse", pady=px((12, 0)))

        self.heard = self._pane(self.heard_wrap)
        self.trans = self._pane(self.trans_wrap)
        self.heard_jump_btn = self._jump_pills[self.heard]
        self.trans_jump_btn = self._jump_pills[self.trans]

        self._main_h_sep = tk.Frame(main, bg=C.line, height=1, bd=0, highlightthickness=0)
        self._main_h_sep.grid(row=3, column=0, columnspan=2, sticky="ew")

        self.log_wrap = tk.Frame(main, bg=C.bg, bd=0, highlightthickness=0)
        self.log_wrap.grid(row=4, column=0, columnspan=2, sticky="ew")
        self.log_wrap.columnconfigure(0, weight=1)

        self.log = tk.Text(
            self.log_wrap,
            wrap=tk.WORD,
            height=3,
            font=self.font_log,
            bg=C.bg,
            fg=C.dim,
            insertbackground=C.dim,
            selectbackground=C.select,
            selectforeground=C.muted,
            inactiveselectbackground=C.select,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=px(16),
            pady=px(8),
            cursor="arrow",
            takefocus=0,
        )
        self.log.grid(row=0, column=0, sticky="ew")
        self.log.tag_configure("body", foreground=C.dim)
        self.log.tag_configure("info", foreground=C.muted)
        self.log.tag_configure("warn", foreground=C.warn)
        self.log.tag_configure("err", foreground=C.err)
        make_text_readonly(self.log)

    def _on_root_escape(self, _event=None):
        if Select._open is not None:
            return None
        if self._find_bar is not None and self._find_bar.is_open:
            return self._find_bar.close()
        return None

    def _rail_sep(self, parent: tk.Frame, row: int) -> None:
        sep = tk.Frame(parent, bg=C.line, height=1, bd=0, highlightthickness=0)
        sep.grid(row=row, column=0, sticky="ew", padx=px(16), pady=px((12, 0)))
        self._rail_seps.append(sep)
    def _text_btn(self, parent, label: str, command) -> tk.Label:
        w = TextButton(parent, text=label, command=command, font=self.font_ui, fg=C.dim, bg=parent["bg"])
        w._rest_fg = C.dim
        w.bind("<Enter>", lambda _e: w.configure(fg=C.text))
        w.bind("<Leave>", lambda _e: w.configure(fg=w._rest_fg))
        return w

    def _btn(self, parent, label: str, command) -> tk.Button:
        wrap = tk.Frame(parent, bg=C.line, bd=0, highlightthickness=0)
        btn = FlatButton(
            wrap,
            text=label,
            command=command,
            font=self.font_ui,
            bg=C.panel,
            fg=C.text,
            activebackground=C.hover,
            activeforeground=C.text,
            disabledforeground=C.dim,
            padx=px(8),
            pady=px(5),
            cursor="hand2",
            takefocus=1,
        )
        btn.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
        btn._rest_bg = C.panel
        btn._hover_bg = C.hover
        btn._edge = wrap

        def on_enter(_e, b=btn):
            if str(b["state"]) != tk.DISABLED:
                b.configure(bg=b._hover_bg)

        def on_leave(_e, b=btn):
            if str(b["state"]) != tk.DISABLED:
                b.configure(bg=b._rest_bg)

        btn.bind("<Enter>", on_enter)
        btn.bind("<Leave>", on_leave)
        return btn

    def _paint(self, btn: tk.Button, *, filled: bool, enabled: bool) -> None:
        if filled and enabled:
            bg, fg, edge, hover = C.fill, C.fill_fg, C.fill, getattr(C, "fill_hover", "#ffffff")
        elif enabled:
            bg, fg, edge, hover = C.panel, C.text, C.line, C.hover
        else:
            bg, fg, edge, hover = C.disabled_bg, C.dim, C.line, C.disabled_bg
        btn._rest_bg = bg
        btn._hover_bg = hover
        btn.configure(
            state=tk.NORMAL if enabled else tk.DISABLED,
            bg=bg,
            fg=fg,
            activebackground=hover,
            activeforeground=fg,
            disabledforeground=C.dim,
        )
        btn._edge.configure(bg=edge)

    def _swap_langs(self) -> None:
        if canonical_name(self.src_var.get()) == AUTO_SRC:
            return
        a, b = self.src_var.get(), self.dst_var.get()
        self.src_var.set(b)
        self.dst_var.set(a)

    def _append(self, text: str):
        tag = "body"
        for mark, (name, key) in _LOG_MARKS.items():
            if text.lstrip().startswith(mark):
                tag, text = name, text.replace(mark, t(key), 1)
                break
        self.log.insert(tk.END, text, (tag,))
        line_count = int(self.log.index("end-1c").split(".")[0])
        if line_count > self.MAX_LOG_LINES:
            trim = max(1, line_count - self.MAX_LOG_LINES + self.LOG_TRIM_BATCH)
            self.log.delete("1.0", f"{trim + 1}.0")
        self.log.see(tk.END)

    def _update_meter(self, level: float, *, fill: str | None = None) -> None:
        w = int(max(0.0, min(1.0, level)) * px(56))
        if w != self._meter_width:
            self.meter.coords(self._meter_bar, 0, 0, w, px(8))
            self._meter_width = w
        if fill is not None:
            self.meter.itemconfigure(self._meter_bar, fill=fill)

    def _tick_meter(self) -> None:
        """Düzey göstergesini ileti kuyruğundan bağımsız, akıcı aralıkla çizer."""
        self._cancel_timer("_meter_after_id")
        level = 0.0
        visible = self.meter.winfo_viewable()
        if visible and self._download_fraction is None:
            if self.loop_obj is not None:
                level = getattr(self.loop_obj, "last_level", 0.0) or 0.0
            elif not self._worker_alive() and self._preview is not None:
                level = self._preview.get_level()
            self._update_meter(level)
        # Sessiz ya da görünmeyen gösterge için sık uyanma.
        self._meter_after_id = self.after(40 if level else 100 if visible else 250, self._tick_meter)

    def _refresh_key_notice(self) -> None:
        notice = getattr(self, "_key_notice", None)
        if notice is None:
            return
        has_key = bool(self.key_var.get().strip())
        if has_key:
            notice.grid_remove()
            return
        notice.configure(text=t("api_key_missing"), fg=C.warn, bg=C.rail)
        if notice.winfo_manager() != "grid":
            notice.grid()

    def _save_user_prefs(self):
        self._cancel_timer("_save_prefs_timer")
        self._save_prefs_timer = self.after(400, self._do_save_user_prefs)

    def _do_save_user_prefs(self):
        self._save_prefs_timer = None
        src_raw = canonical_name(self.src_var.get())
        src_code = "auto" if src_raw == AUTO_SRC else LANGS.get(src_raw, src_raw)
        dst_raw = canonical_name(self.dst_var.get())
        dst_code = LANGS.get(dst_raw, dst_raw)
        overlay_geom = None
        if self._overlay is not None and self._overlay.winfo_exists():
            overlay_geom = self._cfg.overlay_geom = self._overlay.geometry()
        with contextlib.suppress(OSError):
            config.save_preferences(
                input_device=self._preferred_input,
                input_application=self._input_application_path,
                output_device=self._preferred_output,
                src_lang=src_code,
                dst_lang=dst_code,
                theme=getattr(self, "_theme", "dark"),
                window_geom=self._window_geometry(),
                window_zoomed=self._zoomed,
                overlay_geom=overlay_geom,
                always_on_top=getattr(self, "always_on_top", False),
                transcript_font_size=self.font_body[1],
                overlay_open=self.overlay_open,
                overlay_lines=self.overlay_lines,
                overlay_hide_s=self.overlay_hide_s,
                overlay_font_size=getattr(self, "overlay_font_size", 13),
                overlay_alpha=getattr(self, "overlay_alpha", 0.92),
                overlay_click_through=getattr(self, "overlay_click_through", False),
                dub_mute_source=getattr(self, "dub_mute_source", False),
                dub_background=getattr(self, "dub_background", False),
                dub_background_gain=self._clamp_bed_gain(
                    getattr(self, "dub_background_gain", DUB_BACKGROUND)
                ),
                dub_ducking=getattr(self, "dub_ducking", True),
                save_history=getattr(self, "save_history", False),
                push_to_talk=getattr(self, "push_to_talk", False),
            )

    def toggle_pin(self) -> None:
        self.always_on_top = not getattr(self, "always_on_top", False)
        with contextlib.suppress(tk.TclError):
            self.attributes("-topmost", self.always_on_top)
        if hasattr(self, "pin_btn"):
            self.pin_btn.set_accent(self.always_on_top)
        self._save_user_prefs()

    def _set_timer_text(self, text: str):
        if self._timer_text != text:
            self.timer_lbl.configure(text=text, width=max(5, len(text)))
            self._timer_text = text

    def _scheduled_pump(self):
        self._pump_after_id = None
        self._pump_log()

    def _pump_log(self):
        """Arka plan iletilerini işler; sınır aşılırsa kalanlar sırasıyla sonraki Tk turuna kalır."""
        self._cancel_timer("_pump_after_id")
        deadline = time.perf_counter() + self.PUMP_BUDGET_S
        drained = False
        try:
            for index in range(self.PUMP_BATCH):
                if index and time.perf_counter() >= deadline:
                    break
                msg = self.log_queue.get_nowait()
                try:
                    if self._handle_transcript_message(msg):
                        continue
                    if self._pane_batch is not None:
                        self._flush_panes()
                    self._handle_message(msg)
                except Exception as exc:
                    self._report_ui_error(exc)
        except queue.Empty:
            drained = True
        finally:
            try:
                self._after_pump(drained)
            except Exception as exc:
                self._report_ui_error(exc)
            try:
                wait = self.PUMP_LIVE_MS if self._worker_alive() else self.PUMP_IDLE_MS
                self._pump_after_id = self.after(wait if drained else 1, self._scheduled_pump)
            except tk.TclError:
                self._pump_after_id = None

    def _report_ui_error(self, exc: Exception) -> None:
        log_ignored(exc, "UI queue")
        self._append(f"[hata] {t('ui_queue_error').format(error=exc)}\n")

    def _after_pump(self, drained: bool) -> None:
        if drained:
            now = time.time()
            self._finish_idle_transcripts(now)
            self._flush_history(now)
        if self._pane_batch is not None:
            self._flush_panes()
        if self._status is Status.LATENCY and time.monotonic() - self._latency_at > LATENCY_STALE_S:
            self._set_status(Status.LISTENING)  # Eski ölçüm güncelmiş gibi durmasın.
        self._paint_reconnect()
        self._check_dpi()
        if self._download_fraction is None:
            running = self._worker_alive() and self.session_start_time
            self._set_timer_text(_format_elapsed(time.time() - self.session_start_time) if running else "")
        if self.loop_obj is not None and self.dub_ducking and (self.dub_mute_source or self.dub_background):
            is_playing = getattr(self.loop_obj, "is_playing_audio", None)
            if callable(is_playing) and bool(not self._paused and is_playing()) != self._dub_speech_active:
                self._sync_source_dub(quiet_log=True)

    def _handle_message(self, msg) -> None:  # noqa: C901 - düz ileti tablosu.
        match msg:
            case "__stopped__":
                self._on_session_stopped(self._session_id)
            case ("__stopped__", session_id):
                self._on_session_stopped(session_id)
            case str():
                self._append(msg)
            case ("log", text):
                self._append(text)
            case ("playback_active", _):
                if self.dub_ducking:
                    self._sync_source_dub(quiet_log=True)
            case ("hotkey", action):
                self._handle_hotkey(action)
            case ("reconnecting", attempt, total, retry_at):
                self._begin_reconnect(attempt, total, retry_at)
            case ("input_reverted", previous, failed):
                self._on_input_reverted(previous, failed)
            case ("output_reverted", previous, failed):
                self._on_output_reverted(previous, failed)
            case ("status", status):
                self._end_reconnect()
                self._set_status(Status.PAUSED if self._paused and status is Status.LISTENING else status)
            case ("connection_failed", session_id):
                if session_id == self._session_id and not self._stopping.is_set():
                    self._notify_connection_failure()
            case ("detected_src", code):
                self._detected_source_code = code
                self.detected_lbl.configure(text=f"[{display_name(lang_code_to_name(code, default=code))}]")
            case ("latency", ms):
                if self._worker_alive() and not self._paused:
                    self._latency_at = time.monotonic()
                    self._set_status(Status.LATENCY, ms=int(ms))
            case ("update_result", info, manual):
                self._handle_update_result(info, manual=manual)
            case ("update_error", error, manual):
                self._handle_update_error(str(error), manual=manual)
            case ("update_ready", staged, info):
                self._apply_downloaded_update(staged, info)
            case ("update_cancelled", *_):
                self._reset_update_download()
            case ("update_progress", fraction):
                if self._update_cancel is not None and not self._update_cancel.is_set():
                    self._paint_download_progress(float(fraction))
            case ("history_loaded", request, records):
                if request == self._history_request:
                    self._show_history_records(records)
            case ("history_cleared", ok):
                self._history_clear_complete(ok)
            case ("devices_scanned", inputs, outputs, default_name):
                self._apply_devices(inputs, outputs, default_name)
            case ("devices_changed",):
                self._schedule_device_scan()
            case ("device_scan_error", error):
                self._append(f"[hata] {t('device_scan_error').format(error=error)}\n")
            case ("app_icon", path, png):
                self._show_application_icon(path, png)
            case ("dub_failed", exc):
                self._announce_dub_failure(exc)
            case ("key_test_result", _, text, color):
                if self._settings_status is not None and self._settings_status.winfo_exists():
                    self._settings_status.configure(text=text, fg=color)

    def _retranslate_ui(self) -> None:
        """Motor çalışırken arayüz dilini yeniden uygular."""
        self._translating_ui = True
        for attr, key in (
            ("_device_lbl", "device"),
            ("_input_lbl", "input"),
            ("_output_lbl", "output"),
            ("_language_lbl", "language"),
            ("heard_lbl", "heard"),
            ("trans_lbl", "trans"),
            ("refresh_btn", "refresh"),
            ("start_btn", "start"),
            ("stop_btn", "stop"),
            ("retry_btn", "retry_now"),
        ):
            widget = getattr(self, attr, None)
            if widget is not None and widget.winfo_exists():
                widget.configure(text=t(key))
        if hasattr(self, "pause_btn") and self.pause_btn.winfo_exists():
            self.pause_btn.configure(text=t("resume" if getattr(self, "_paused", False) else "pause"))
        for pill in self._jump_pills.values():
            if pill.winfo_exists():
                pill.configure(text=t("jump_to_live"))
        if self._find_bar is not None and self._find_bar.winfo_exists():
            self._find_bar.set_labels(**find_bar_labels())
        for attr, key in (
            ("heard_clear", "clear"),
            ("heard_copy", "copy"),
            ("heard_export", "export"),
            ("trans_clear", "clear"),
            ("trans_copy", "copy"),
            ("trans_export", "export"),
        ):
            widget = getattr(self, attr, None)
            if widget is not None and widget.winfo_exists():
                widget.configure(text=t(key))
        for attr, key in (
            ("info_btn", "about"),
            ("settings_btn", "settings"),
            ("pin_btn", "pin"),
            ("overlay_btn", "subtitle"),
            ("swap_btn", "swap"),
        ):
            widget = getattr(self, attr, None)
            if widget is not None and hasattr(widget, "set_tooltip"):
                widget.set_tooltip(t(key))
        if self.mask_btn is not None and self.mask_btn.winfo_exists():
            shown = str(self.mask_btn.kind) == "eye_off"
            self.mask_btn.set_tooltip(t("hide_key" if shown else "show_key"))
        if self._about is not None and self._about.winfo_exists():
            self._about.title(t("about"))
            self.about_tagline.configure(text=t("about_tagline"))
            self.about_update_btn.configure(text=t("check_updates"))
            self.about_notes_btn.configure(text=t("release_notes"))
            if getattr(self, "about_ok_btn", None) is not None:
                self.about_ok_btn.configure(text=t("ok"))
            if self._update_info is None:
                self.about_update_status.configure(
                    text=t("update_auto_status") if can_self_update() else t("source_mode_status")
                )
            else:
                self.about_update_status.configure(text=t("update_ready_status").format(version=self._update_info.version))
        self._sync_update_chip()
        self._fit_minimum_size()
        if self._overlay is not None and self._overlay.winfo_exists():
            self._overlay.title(t("subtitle"))
        if self._history_win is not None and self._history_win.winfo_exists():
            self._history_win.title(t("history_title"))
            if self._history_caption is not None:
                self._history_caption.configure(text=t("history_caption").format(limit=self.HISTORY_LIMIT))
            if getattr(self, "_history_close_btn", None) is not None and self._history_close_btn.winfo_exists():
                self._history_close_btn.configure(text=t("close"))
            if self._history_find_bar is not None and self._history_find_bar.winfo_exists():
                self._history_find_bar.set_labels(**find_bar_labels())
            self._populate_history_window()
        self._refresh_key_notice()
        if hasattr(self, "src_box"):
            src_current = canonical_name(self.src_var.get())
            dst_current = canonical_name(self.dst_var.get())
            self.src_box["values"] = display_source_names()
            self.dst_box["values"] = display_language_names()
            self.src_var.set(display_name(src_current))
            self.dst_var.set(display_name(dst_current))
        if hasattr(self, "out_box"):
            current_out = self.out_var.get()
            self.out_box["values"] = [none_output_label()] + [
                s.name for s in getattr(self, "outputs", []) or []
            ]
            if is_none_output(current_out):
                self.out_var.set(none_output_label())
        if hasattr(self, "in_box"):
            self.in_box["values"] = self._visible_input_values()
            current_in = self._resolve_input_device()
            if current_in is not None:
                self.in_var.set(display_input_label(current_in))
                self._last_input_label = self.in_var.get()
        self._update_input_hint()
        self._set_status(self._status, **self._status_fields)
        self._translating_ui = False

    def _request_close(self) -> None:
        """Pencere kapatma düğmesi: Ayarlar'daki kaydedilmemiş değişiklikleri sorar."""
        if self._confirm_settings_close():
            self._on_close()

    def _on_close(self):
        for win in (self, *(w for w in self.winfo_children() if isinstance(w, tk.Toplevel))):
            conceal(win)
        self._cancel_timer("_pump_after_id")
        self._preview.shutdown()
        self.stop()
        self._release_source_dub()
        self._close_history()
        self._close_release_notes()
        self._close_about()
        self._close_settings()
        self._close_application_picker()
        if self._overlay is not None and self._overlay.winfo_exists():
            self._close_overlay()
        self._overlay_click_style = None
        self._close_hotkeys()
        for box in (self.in_box, self.out_box, self.src_box, self.dst_box):
            box._close()
        self._cancel_timer("_overlay_pointer_after_id")
        self._cancel_timer("_save_prefs_timer")
        # Taşımak ve boyutlandırmak kayıt başlatmaz; son durumu burada yaz.
        self._do_save_user_prefs()
        if self.worker is not None and self.worker.is_alive():
            with contextlib.suppress(tk.TclError):
                self.withdraw()
            self.worker.join(timeout=1.0)
        try:
            while True:
                msg = self.log_queue.get_nowait()
                if isinstance(msg, tuple) and len(msg) > 1 and msg[0] == "detected_src":
                    self._detected_source_code = msg[1]
                else:
                    self._handle_transcript_message(msg)
        except queue.Empty:
            pass
        self._finish_transcripts(time.time())
        self._pane_batch = None
        self.destroy()

    def destroy(self):
        self._closed.set()
        self._scan_requested.set()
        if self._update_cancel is not None:
            self._update_cancel.set()
        self._stop_activate_listener()
        for timer in (
            "_initial_scan_id", "_devices_changed_id", "_meter_after_id", "_pump_after_id",
            "_save_prefs_timer", "_restart_timer", "_dub_gain_timer", "_overlay_alpha_timer",
        ):
            self._cancel_timer(timer)
        # Biri başarısız olsa da ötekiler yapılsın; sonunda pencere mutlaka kapanır.
        for step in (
            self._preview.shutdown,
            self._stop_device_scan,
            self._close_history,
            self._finish_history,
            self._close_notifier,
            self._restore_source_audio,
            self._close_hotkeys,
            self._remove_transcript_spill,
        ):
            try:
                step()
            except Exception as exc:
                log_ignored(exc, f"close {step.__name__}")
        self._overlay_font_cache = None
        self._overlay_widths = None
        for attr, value in list(self.__dict__.items()):
            if isinstance(value, (tk.Variable, tk.Image)):
                setattr(self, attr, None)
        super().destroy()
