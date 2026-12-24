"""Pencere, tema, ölçek ve genel arayüz."""

import os
import tkinter as tk

import pytest

from ahenk.core import config
from ahenk.core.languages import AUTO_SRC, source_code
from ahenk.core.meta import APP_AUTHOR, APP_TITLE, __version__
from ahenk.gui.app import App
from ahenk.gui.theme import ABOUT_LOGO_PNG, ICON_ICO, ICON_PNG, C
from support import (
    clipped,
    use_scale,
    widgets,
)


def test_gui_import_defers_audio_and_translation():
    import subprocess
    import sys

    subprocess.run([sys.executable, "-B", "-c", """
import sys
import ahenk.gui.app
heavy = {'soundcard', 'ahenk.translation.loop', 'numpy', 'google.genai'}
assert not heavy.intersection(sys.modules), heavy.intersection(sys.modules)
"""], check=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def test_app_name_version_and_about():
    app = App()
    try:
        assert app.title() == APP_TITLE == "Ahenk"
        assert app.brand["text"] == "Ahenk"
        assert app.version_lbl["text"] == "v1.0.0"
        assert ICON_ICO.is_file()
        assert ICON_PNG.is_file()
        assert ABOUT_LOGO_PNG.is_file()
        assert getattr(app, "_ahenk_icon", None) is not None
        assert app.info_btn.kind == "info"
        assert app._about is None
        app._open_about()
        assert app._about is not None
        assert app._about.title() == "Hakkında"
        assert app.about_name["text"] == "Ahenk"
        assert app.about_version["text"] == "v1.0.0"
        assert app.about_author["text"] == APP_AUTHOR == "Enes Eliağır"
        assert app.about_update_status["text"] == "Kaynak kod modu"
        assert app.about_update_btn["text"] == "Güncellemeleri denetle"
        first = app._about
        app._open_about()
        assert app._about is first
        app._close_about()
        assert app._about is None
    finally:
        app.destroy()


def test_update_chip_keeps_version_label_short(monkeypatch):
    from ahenk.update.updater import UpdateInfo

    app = App()
    try:
        monkeypatch.setattr(app, "_open_update_prompt", lambda _info: pytest.fail("Unexpected automatic prompt"))
        info = UpdateInfo(
            version="9.9.9",
            download_url="https://github.com/TheRaven815/voice_translate/releases/download/v9.9.9/Ahenk.exe",
            size=1,
            sha256="a" * 64,
        )
        app._handle_update_result(info, manual=False)
        assert app.version_lbl["text"] == f"v{__version__}"
        assert "9.9.9" in app._update_chip["text"]
        assert app._update_chip.pack_info()
    finally:
        app.destroy()


@pytest.mark.parametrize("size", ["780x460", "900x500", "960x580"])
def test_update_chip_does_not_move_or_clip_session_controls(size):
    app = App()
    try:
        app.geometry(size)
        app.key_var.set("")
        app._refresh_key_notice()
        app.deiconify()
        app.update()
        buttons = (app.start_btn, app.pause_btn, app.stop_btn)
        watched = (*buttons, app.in_box, app.heard, app.trans)
        before = [w.winfo_rooty() for w in watched]
        app._show_update_chip("9.9.9")
        app.update_idletasks()
        assert [w.winfo_rooty() for w in watched] == before
        for button in buttons:
            assert button.winfo_ismapped()
            assert button.winfo_height() >= button.winfo_reqheight()
            assert button.winfo_rooty() + button.winfo_height() <= app.winfo_rooty() + app.winfo_height()
        if app._rail_body.winfo_height() > app._rail_canvas.winfo_height():
            assert app._rail_scroll.winfo_ismapped()
            app._rail_canvas.yview_moveto(1)
            app.update_idletasks()
            assert app.dst_box.winfo_rooty() + app.dst_box.winfo_height() <= app._rail_footer.winfo_rooty()
    finally:
        app.destroy()


def test_update_cancel_confirmation_and_download_race(tmp_path, monkeypatch):
    from ahenk.update.updater import UpdateInfo

    app = App()
    try:
        info = UpdateInfo("9.9.9", "", 1, "")
        app._handle_update_result(info, manual=False)
        app._update_chip.invoke()
        app.update()
        app._close_release_notes()
        assert not app._update_installing

        staged = tmp_path / "update.exe"
        staged.touch()
        monkeypatch.setattr("ahenk.gui.windows.updates.download_update", lambda *_a, **_k: staged)
        monkeypatch.setattr("ahenk.gui.windows.updates.launch_update_helper", lambda *_a: pytest.fail("Cancelled update launched"))
        app._update_chip.invoke()
        app._notes_install_btn.invoke()
        assert app._update_chip["text"] == "İndirmeyi iptal et"
        app._update_chip.invoke()
        assert app._update_cancel.is_set()
        assert app._download_fraction is None
        # Worker may have already staged a verified download when Cancel was pressed.
        while (msg := app.log_queue.get(timeout=2))[0] != "update_ready":
            pass
        app._apply_downloaded_update(msg[1], msg[2])
        assert not staged.exists()
        assert not app._update_installing
        assert app._update_chip["text"] == "v9.9.9 hazır"
    finally:
        app.destroy()


def test_auto_source_is_selectable_not_a_target():
    app = App()
    try:
        assert app.src_box["values"][0] == AUTO_SRC
        assert AUTO_SRC not in app.dst_box["values"]
        assert app.src_var.get() == AUTO_SRC
        assert source_code(app.src_var.get()) is None
        app.dst_var.set("Türkçe")
        app._swap_langs()
        assert app.src_var.get() == AUTO_SRC
        assert app.dst_var.get() == "Türkçe"
    finally:
        app.destroy()


def test_theme_toggle_and_persistence(tmp_path, monkeypatch):
    monkeypatch.setattr("ahenk.core.config.load_dotenv", lambda: None)
    cfg_file = tmp_path / "config.json"
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(cfg_file))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    app = App()
    try:
        assert C.current == "dark"
        assert app.theme_btn._pos == 0.0
        assert app.cget("bg") == C.bg
        app.update_idletasks()
        theme_btn_geometry = (app.theme_btn.winfo_x(), app.theme_btn.winfo_width())

        app.toggle_theme()
        assert C.current == "light"
        assert app.theme_btn._target() == 1.0
        app.theme_btn.sync(animate=False)
        assert app.theme_btn._pos == 1.0
        assert app.cget("bg") == C.bg
        assert app.pin_btn.cget("bg") == C.rail
        app.update_idletasks()
        assert (app.theme_btn.winfo_x(), app.theme_btn.winfo_width()) == theme_btn_geometry

        from ahenk.core import config
        assert config.load().theme == "light"

        app.toggle_theme()
        assert C.current == "dark"
        assert app.theme_btn._target() == 0.0
        app.theme_btn.sync(animate=False)
        assert app.theme_btn._pos == 0.0
        assert app.cget("bg") == C.bg
        assert config.load().theme == "dark"
    finally:
        app.destroy()


def test_rail_separators_and_overlay_update_on_theme_toggle():
    app = App()
    try:
        assert len(app._rail_seps) >= 3
        app.toggle_overlay()
        assert app._overlay is not None

        app.set_theme("light")
        for sep in app._rail_seps:
            assert sep.cget("bg") == C.line
        assert app.overlay_label.cget("fg") == C.text
        assert app._overlay.cget("bg") == C.overlay_bg

        app.set_theme("dark")
        for sep in app._rail_seps:
            assert sep.cget("bg") == C.line
        assert app.overlay_label.cget("fg") == C.text
        assert app._overlay.cget("bg") == C.overlay_bg
    finally:
        app.destroy()


def test_start_btn_hover_palette_in_light_theme():
    app = App()
    try:
        app.set_theme("light")
        assert app.start_btn._hover_bg == C.fill_hover
        assert app.start_btn.cget("bg") == C.fill
        assert app.start_btn.cget("fg") == C.fill_fg == "#ffffff"
    finally:
        app.destroy()


def test_language_code_and_name_bidirectional_conversion():
    from ahenk.core.languages import lang_code_to_name, src_code_to_name
    assert src_code_to_name("auto") == "Otomatik"
    assert src_code_to_name("none") == "Otomatik"
    assert src_code_to_name("") == "Otomatik"
    assert src_code_to_name("en") == "İngilizce"
    assert src_code_to_name("İngilizce") == "İngilizce"
    assert lang_code_to_name("tr") == "Türkçe"
    assert lang_code_to_name("Türkçe") == "Türkçe"
    assert lang_code_to_name("de") == "Almanca"
    assert lang_code_to_name("unknown_code") == "Türkçe"


def test_window_geometry_loaded_from_config(monkeypatch):
    cfg_mock = config.Settings(
        window_geom="820x480+50+50",
        overlay_geom="520x60+60+60",
    )
    monkeypatch.setattr("ahenk.core.config.load", lambda: cfg_mock)
    app = App()
    try:
        assert app.geometry().startswith("820x480")
        app.toggle_overlay()
        assert app._overlay is not None
        assert app._overlay.geometry().startswith("520x60")
    finally:
        app.destroy()


def test_gui_detected_source_and_rtl():
    from ahenk.core.languages import is_rtl
    assert is_rtl("Arapça")
    assert is_rtl("ar")
    assert not is_rtl("Türkçe")

    app = App()
    try:
        app.dst_var.set("Arapça")
        app.log_queue.put(("trans", "مرحبا"))
        app.log_queue.put(("detected_src", "en"))
        app._pump_log()
        assert app.detected_lbl.cget("text") == "[İngilizce]"
        # Trans text has rtl tag applied
        tags = app.trans.tag_names("1.0")
        assert "rtl" in tags or "body" in tags
    finally:
        app.destroy()


def test_gui_pin_and_zoom():
    app = App()
    try:
        assert not app.always_on_top
        app.toggle_pin()
        assert app.always_on_top
        app.toggle_pin()
        assert not app.always_on_top

        init_size = app.font_body[1]
        app._adjust_font_size(2)
        assert app.font_body[1] == init_size + 2
        app._adjust_font_size(-2)
        assert app.font_body[1] == init_size
    finally:
        app.destroy()


def test_icon_tooltips_and_mask_tooltip():
    """IconButton baloncukları ve maske tooltip geçişi."""
    from ahenk.core.i18n import t

    app = App()
    try:
        assert app.pin_btn.tooltip == t("pin")
        assert app.overlay_btn.tooltip == t("subtitle")
        assert app.info_btn.tooltip == t("about")
        assert app.settings_btn.tooltip == t("settings")
        assert app.swap_btn.tooltip == t("swap")
        assert app._find_bar.next_btn.tooltip == t("find_next")
        assert app._find_bar.prev_btn.tooltip == t("find_prev")
        app._open_settings()
        assert app.mask_btn.tooltip == t("show_key")
        app.mask_btn._schedule_tip()
        app.mask_btn._hide_tip()
        assert app.mask_btn._tip_win is None
        app._toggle_key_mask()
        assert app.mask_btn.kind == "eye_off"
        assert app.mask_btn.tooltip == t("hide_key")
        app._toggle_key_mask()
        assert app.mask_btn.kind == "eye"
        assert app.mask_btn.tooltip == t("show_key")
    finally:
        app.destroy()


def test_dialogs_are_positioned_before_first_map(monkeypatch):
    real_toplevel = tk.Toplevel
    first_map: dict[tk.Toplevel, str] = {}

    def tracked_toplevel(*args, **kwargs):
        win = real_toplevel(*args, **kwargs)
        win.bind(
            "<Map>",
            lambda event, current=win: first_map.setdefault(current, current.geometry())
            if event.widget is current else None,
            add="+",
        )
        return win

    monkeypatch.setattr("tkinter.Toplevel", tracked_toplevel)
    for module in ("app", "windows.about", "windows.app_picker", "windows.settings"):
        monkeypatch.setattr(f"ahenk.gui.{module}.dark_titlebar", lambda win, dark=True: win.update_idletasks())
    app = App()
    try:
        dialogs = (
            (app._open_settings, "_settings", app._close_settings),
            (app._open_about, "_about", app._close_about),
            (app._open_application_picker, "_application_picker", app._close_application_picker),
        )
        for open_dialog, attr, close_dialog in dialogs:
            open_dialog()
            app.update()
            pop = getattr(app, attr)
            assert pop is not None
            assert first_map[pop] == pop.geometry()
            close_dialog()
        app._build_overlay()
        app.update()
        assert first_map[app._overlay] == app._overlay.geometry()
        app._close_overlay()

        app.src_box._toggle()
        app.update()
        assert first_map[app.src_box._pop] == app.src_box._pop.geometry()
        app.src_box._close()

        button = app.settings_btn
        monkeypatch.setattr(button, "winfo_pointerx", lambda: button.winfo_rootx() + 1)
        monkeypatch.setattr(button, "winfo_pointery", lambda: button.winfo_rooty() + 1)
        button._show_tip()
        app.update()
        assert first_map[button._tip_win] == button._tip_win.geometry()
        button._hide_tip()
    finally:
        app.destroy()


def test_google_live_translate_language_catalog_consistency():
    from ahenk.core.i18n import set_ui_lang
    from ahenk.core.languages import (
        AUTO_SRC,
        LANGS,
        canonical_name,
        dest_code,
        display_language_names,
        display_name,
        is_rtl,
        lang_code_to_name,
        resolve_lang_code,
        source_code,
        src_code_to_name,
    )

    assert len(LANGS) == 78
    assert len(set(LANGS.values())) == len(LANGS)
    assert list(LANGS)[0] == "İngilizce"
    assert list(LANGS)[1] == "Türkçe"

    # Her dilin benzersiz EN karşılığı ve tam çift yönlü dönüşümü olmalı
    try:
        set_ui_lang("en")
        en_names = display_language_names()
        assert len(en_names) == len(LANGS)
        assert len(set(en_names)) == len(LANGS)
        assert display_name(AUTO_SRC) == "Automatic"
        for tr_name, code in LANGS.items():
            en_name = display_name(tr_name)
            assert canonical_name(en_name) == tr_name
            assert lang_code_to_name(code) == tr_name
            assert src_code_to_name(code) == tr_name
            assert resolve_lang_code(code) == code
            assert resolve_lang_code(code.upper()) == code
    finally:
        set_ui_lang("tr")

    # Eski kayıtlar ve Google doküman kod takma adları geriye dönük uyumlu olmalı
    assert lang_code_to_name("pt") == "Portekizce (Brezilya)"
    assert lang_code_to_name("pt-PT") == "Portekizce (Portekiz)"
    assert lang_code_to_name("Portekizce") == "Portekizce (Brezilya)"
    assert source_code("Portekizce") == "pt-BR"
    assert dest_code("Portekizce") == "pt-BR"
    assert lang_code_to_name("zh-Hans") == "Çince (Basitleştirilmiş)"
    assert lang_code_to_name("zh-Hant") == "Çince (Geleneksel)"
    assert lang_code_to_name("nb") == "Norveççe"
    assert lang_code_to_name("tl") == "Filipince"
    assert lang_code_to_name("iw") == "İbranice"

    # RTL algılaması hem Türkçe/İngilizce adlar hem BCP-47 kodları için çalışmalı
    for rtl_item in ("ar", "fa", "he", "sd", "ur", "Arapça", "Arabic", "Farsça", "Persian", "İbranice", "Hebrew", "Sintçe", "Sindhi", "Urduca", "Urdu"):
        assert is_rtl(rtl_item), f"Expected RTL for {rtl_item!r}"
    for ltr_item in ("tr", "en", "az", "el", "Türkçe", "English", "Azerbaycanca", "Greek"):
        assert not is_rtl(ltr_item), f"Expected LTR for {ltr_item!r}"


def test_links_open_outside_our_process_tree(monkeypatch):
    """Alt sürecimiz olan tarayıcının sesi yakalamadan dışlanırdı."""
    from ahenk.gui import win32

    if os.name != "nt":
        pytest.skip("Windows")
    calls = []
    monkeypatch.setattr("subprocess.Popen", lambda args, **_kw: calls.append(args))
    win32.open_url("https://example.com/x")
    assert calls[0][0].lower().endswith("explorer.exe")
    assert calls[0][1] == "https://example.com/x"


def test_saved_window_position_is_pulled_back_on_screen(monkeypatch):
    from ahenk.gui import win32

    monkeypatch.setattr(win32, "_frame_size", lambda: (16, 39))
    left, main = (-1920, 0, 1920, 1040), (0, 0, 1920, 1040)
    monkeypatch.setattr(win32, "_monitor_work_area", lambda x, y: left if x < 0 else main)
    app = App()
    try:
        def rect(geometry):
            return win32.saved_window_rect(app, geometry)

        assert rect("960x580+9000+9000") == (1920 - 976, 1040 - 619, 960, 580)
        assert rect("960x580+100+100") == (100, 100, 960, 580)
        # Soldaki monitör ve kenara yaslanmış pencere yerinde kalır.
        assert rect("960x580+-1200+300") == (-1200, 300, 960, 580)
        assert rect("960x1001+-7+0") == (-7, 0, 960, 1001)
        # Daha büyük bir ekrandan kalan boyut küçültülür.
        assert rect("3000x2000+0+0") == (0, 0, 1904, 1001)
        assert rect("") is None and rect("bozuk") is None
    finally:
        app.destroy()


def test_closing_saves_moved_window_and_maximized_state(monkeypatch):
    app = App()
    app.update()
    app.geometry("900x500+120+140")
    app.update()
    app._on_close()
    saved = config.load()
    assert (saved.window_geom, saved.window_zoomed) == ("900x500+120+140", False)

    app = App()
    app.update()
    app.geometry("900x500+120+140")
    app.update()
    app.state("zoomed")
    app.update()
    app.geometry("+-8+-8")  # Tk bazı sistemlerde ekranı kaplayan pencerenin konumunu verir.
    app.update()
    app._on_close()
    saved = config.load()
    assert (saved.window_geom, saved.window_zoomed) == ("900x500+120+140", True)

    app = App()
    try:
        assert app.state() == "zoomed"
        assert app._window_geometry().startswith("900x500+")  # Konumu test düzeneği değiştirir.
    finally:
        app.destroy()


def test_dialogs_open_on_the_monitor_of_the_main_window(monkeypatch):
    monkeypatch.setattr(
        "ahenk.gui.win32._monitor_work_area",
        lambda x, y: (1920, 0, 1920, 1040) if x >= 1920 else (0, 0, 1920, 1040),
    )
    app = App()
    try:
        app.update()
        for x, y in ((2300, 200), (3700, 900)):
            app.geometry(f"900x500+{x}+{y}")
            app.update()
            assert app.winfo_x() == x
            for opener, attr, closer in (
                (app._open_settings, "_settings", app._close_settings),
                (app._open_history, "_history_win", app._close_history),
                (app._open_about, "_about", app._close_about),
                (app._open_application_picker, "_application_picker", app._close_application_picker),
            ):
                opener()
                app.update()
                win = getattr(app, attr)
                assert win.winfo_x() >= 1920
                assert win.winfo_rootx() + win.winfo_width() <= 3840
                assert win.winfo_rooty() + win.winfo_height() <= 1040
                closer()
    finally:
        app.destroy()


@pytest.mark.parametrize("lang", ["tr", "en"])
@pytest.mark.parametrize("scale", [1.0, 1.5, 2.0])
def test_no_text_is_clipped_at_any_scale(monkeypatch, full_hd, scale, lang):
    import time

    from ahenk.core.i18n import set_ui_lang

    use_scale(monkeypatch, scale)
    config.save_preferences(ui_lang=lang)
    app = App()
    try:
        app.geometry("{}x{}".format(*app.minsize()))
        app.update()
        assert clipped(app, (app.detected_lbl,)) == []
        app._set_timer_text("12:34:56")
        app._begin_reconnect(3, 11, time.monotonic() + 30)
        app.update()
        assert clipped(app, (app.detected_lbl,)) == []
        app._end_reconnect()
        app._open_settings()
        for tab in ("general", "translation"):
            app._switch_settings_tab(tab)
            app.update()
            assert clipped(app._settings) == []
            # Sığmayan sekmede kaydırma çubuğu, sığanda tam içerik görünür.
            fits = app._settings_main.winfo_reqheight() <= app._settings_canvas.winfo_height()
            assert (app._settings_scroll.winfo_manager() == "") is fits
    finally:
        set_ui_lang("tr")
        app.destroy()


def test_moving_to_a_monitor_with_another_scale_resizes_the_interface(monkeypatch, full_hd):
    from ahenk.gui.theme import ui_scale

    def sizes():
        app.update()
        return {str(w): (w.winfo_reqwidth(), w.winfo_reqheight()) for w in widgets(app)}

    use_scale(monkeypatch, 1.0)
    monkeypatch.setattr("ahenk.gui.app.left_button_down", lambda: dragging)
    dragging = True
    app = App()
    try:
        app.toggle_overlay()
        before, rail = sizes(), app.rail.winfo_width()
        monkeypatch.setattr("ahenk.gui.app.window_dpi", lambda widget: 144)
        app._check_dpi()
        assert ui_scale() == 1.0  # Sürükleme bitmeden boyut değişmez.
        dragging = False
        app._check_dpi()
        app.update()
        assert ui_scale() == 1.5
        assert app.rail.winfo_width() == round(rail * 1.5)
        assert clipped(app, (app.detected_lbl,)) == []
        monkeypatch.setattr("ahenk.gui.app.window_dpi", lambda widget: 96)
        app._check_dpi()
        assert sizes() == before
    finally:
        app.destroy()


def test_detected_language_is_hidden_when_it_does_not_fit(full_hd):
    app = App()
    try:
        app.geometry("1400x600")
        app.detected_lbl.configure(text="[Portekizce (Brezilya)]")
        app.update()
        assert app.detected_lbl.cget("fg") == C.dim
        app.geometry("{}x{}".format(*app.minsize()))
        app.update()
        assert app.detected_lbl.cget("fg") == C.bg
    finally:
        app.destroy()


def test_open_controls_follow_theme_changes():
    app = App()
    try:
        app.set_theme("light")
        for box in (app.in_box, app.out_box, app.src_box, app.dst_box):
            assert box.cget("highlightbackground") == C.line
        app._open_settings()
        app._switch_settings_tab("translation")
        app.update()

        def lines():
            return [w for w in widgets(app._settings) if isinstance(w, tk.Frame) and w.cget("bg") == C.line]

        before = lines()
        app.set_theme("dark")
        assert lines() == before and before
        assert app._settings_scroll.cget("bg") == C.panel
    finally:
        app.destroy()


def test_warnings_have_their_own_colour_and_elapsed_time_shows_hours():
    from ahenk.gui.app import _format_elapsed

    assert [_format_elapsed(s) for s in (5, 3599, 3600, 45296)] == ["00:05", "59:59", "1:00:00", "12:34:56"]
    app = App()
    try:
        app._append("[uyarı] deneme\n")
        assert "warn" in app.log.tag_names("end-2l")
        assert str(app.log.tag_cget("warn", "foreground")) == C.warn
    finally:
        app.destroy()


def test_no_hard_coded_turkish_reaches_the_interface():
    """Arayüzdeki her metin i18n.py'den gelir; günlük ve komut satırı Türkçe kalır."""
    import ast
    import re
    from pathlib import Path

    turkish = re.compile(r"[çğıöşüÇĞİÖŞÜ]")
    allowed = {"[uyarı] ", "[uyarı]", "Türkçe", "Hiçbiri", "ı", "İ", " (varsayılan)"}
    root = Path(__file__).resolve().parents[2]
    found = []
    for path in (root / "ahenk").rglob("*.py"):
        if path.name in ("i18n.py", "languages.py", "cli.py", "main.py", "meta.py"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        skipped = set()
        for node in ast.walk(tree):
            func = getattr(node, "func", None)
            name = getattr(func, "attr", getattr(func, "id", ""))
            # Belge metni, günlük, konsol çıktısı ve t(...) yedeği kullanıcıya gösterilmez.
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) or name in (
                "debug", "info", "warning", "error", "exception", "print", "t",
            ):
                skipped.update(map(id, ast.walk(node)))
        found += [
            f"{path.name}:{node.lineno}: {node.value}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skipped
            and node.value not in allowed and turkish.search(node.value)
        ]
    assert found == []
