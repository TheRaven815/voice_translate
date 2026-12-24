"""Ayarlar, anahtar, kısayollar ve arayüz dili."""

import tkinter as tk
from types import SimpleNamespace

import pytest

from ahenk.audio.devices import NONE_OUTPUT
from ahenk.core import config
from ahenk.gui.app import App
from ahenk.gui.theme import C
from support import ready_to_start, widgets


def test_main_page_has_no_key_field_and_shows_settings_notice(tmp_path, monkeypatch):
    monkeypatch.setattr("ahenk.core.config.load_dotenv", lambda: None)
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    app = App()
    try:
        assert app.key_entry is None
        labels = [child.cget("text") for child in app._fields_frame.winfo_children() if isinstance(child, tk.Label)]
        assert "API anahtarı" not in labels
        assert app._key_notice.grid_info()
        assert "Ayarlar" in app._key_notice["text"]
        app.key_var.set("sk-test")
        app._refresh_key_notice()
        assert not app._key_notice.grid_info()
    finally:
        app.destroy()


def test_save_key_clears_selection_and_focus(tmp_path, monkeypatch):
    monkeypatch.setattr("ahenk.core.config.load_dotenv", lambda: None)
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    app = App()
    try:
        app._open_settings()
        app._key_draft_var.set("sk-test")
        app.key_entry.focus_force()
        app.key_entry.selection_range(0, tk.END)
        app.update()
        assert app.key_entry.selection_present()
        app.save_key()
        app.update()
        assert not app.key_entry.selection_present()
        assert app.focus_get() is not app.key_entry
        assert "kaydedildi" in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_settings_save_reports_only_general_success(monkeypatch):
    app = App()
    try:
        app._open_settings()
        monkeypatch.setattr(app, "_register_global_hotkeys", lambda **_kw: None)
        app._key_draft_var.set("sk-test")

        app._save_settings()
        app.update()

        assert app._save_status["text"] == "✓ Ayarlar kaydedildi."
        assert app._save_status.winfo_rootx() < app.save_key_btn.winfo_rootx()
        assert "kaydedildi" not in app._shortcut_status["text"].lower()
        assert "API anahtarı kaydedildi" not in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_preferences_remembered_across_app_launch(tmp_path, monkeypatch):
    monkeypatch.setattr("ahenk.core.config.load_dotenv", lambda: None)
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    from ahenk.core import config
    config.save_preferences(src_lang="İngilizce", dst_lang="Almanca")

    app = App()
    try:
        assert app.src_var.get() == "İngilizce"
        assert app.dst_var.get() == "Almanca"
    finally:
        app.destroy()


def test_api_key_test_checks_live_access_and_reports_denial(monkeypatch):
    async def deny_live(_key):
        raise RuntimeError("1008 policy violation: project has been denied access")

    monkeypatch.setattr("ahenk.gui.windows.settings_actions.validate_live_api_key", deny_live)
    app = App()
    try:
        app.key_var.set("test_key")
        app._test_api_key()
        deadline = __import__("time").time() + 2
        while "Live erişimi reddedildi" not in app.log.get("1.0", "end") and __import__("time").time() < deadline:
            app.update()
            __import__("time").sleep(0.01)
        assert "Gemini Live erişim testi başarısız" in app.log.get("1.0", "end")
        assert "Live erişimi reddedildi" in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_user_prefs_debounce(monkeypatch):
    saves = []
    monkeypatch.setattr("ahenk.core.config.save_preferences", lambda **kw: saves.append(kw))

    app = App()
    try:
        app.src_var.set("İngilizce")
        app.dst_var.set("Almanca")
        # Right after setting, debounced timer is active, disk save not yet called
        assert len(saves) == 0
        # Flush timer manually
        app._do_save_user_prefs()
        assert len(saves) == 1
        assert saves[0]["src_lang"] == "en"
        assert saves[0]["dst_lang"] == "de"
        assert "window_geom" in saves[0]
    finally:
        app.destroy()


def test_gui_key_mask_toggle():
    app = App()
    try:
        app._open_settings()
        assert app.key_entry.cget("show") == "•"
        app._toggle_key_mask()
        assert app.key_entry.cget("show") == ""
        assert app.mask_btn.kind == "eye_off"
        app._toggle_key_mask()
        assert app.key_entry.cget("show") == "•"
        assert app.mask_btn.kind == "eye"
    finally:
        app.destroy()


def test_settings_dialog_open_and_close():
    app = App()
    try:
        assert app.settings_btn is not None
        assert app._settings is None
        app._open_settings()
        assert app._settings is not None
        assert app._settings.title() == "Ayarlar"
        assert app.key_entry is not None
        first = app._settings
        app._open_settings()
        assert app._settings is first
        app._close_settings()
        assert app._settings is None
        assert app.key_entry is None
    finally:
        app.destroy()


def test_h17_ui_lang_en_applies_to_all_gui_labels(monkeypatch):
    """H17: ui_lang='en' iken arayüz etiketleri İngilizceye çevrilmeli."""
    from ahenk.core import config
    from ahenk.core.i18n import set_ui_lang
    monkeypatch.setattr("ahenk.core.config.load", lambda: config.Settings(api_key="", ui_lang="en"))
    app = App()
    try:
        assert app.status.cget("text") == "Ready"
        assert app.heard_lbl.cget("text") == "Heard"
        assert app.trans_lbl.cget("text") == "Translation"
        assert app.start_btn.cget("text") == "Start"
        assert app.stop_btn.cget("text") == "Stop"
        assert app.overlay_btn.tooltip == "Subtitle"
        assert app.heard_clear.cget("text") == "Clear"
        assert app.heard_export.cget("text") == "Export"
        assert app.refresh_btn.cget("text") == "Refresh"
    finally:
        set_ui_lang("tr")
        app.destroy()


def test_background_level_slider_saves_a_fraction_and_applies_it(monkeypatch):
    from types import SimpleNamespace

    from ahenk.audio.devices import display_input_label
    from ahenk.audio.source_mute import DubPlan

    saved = []
    monkeypatch.setattr("ahenk.core.config.save_preferences", lambda **kwargs: saved.append(kwargs))
    seen = []

    class FakeDub:
        def preview(self, source, output, *, enabled, gain=None):
            seen.append(("preview", enabled, gain))
            if not enabled:
                return DubPlan("idle")
            return DubPlan("mute_endpoint", endpoint_id="spk", gain=gain)

        def engage(self, plan):
            seen.append(("engage", plan.gain))

        def release(self):
            seen.append(("release",))

    app = App()
    try:
        app._open_settings()
        assert str(app._dub_bg_scale.cget("state")) == "disabled"
        assert app._dub_bg_pct_lbl.cget("text") == "17%"
        app._dub_bg_toggle.invoke()
        assert app.dub_background is True
        assert str(app._dub_bg_scale.cget("state")) == "normal"
        app._dub_bg_gain_var.set(35)
        app._on_dub_background_gain("35")
        assert app.dub_background_gain == pytest.approx(0.35)
        assert app._dub_bg_pct_lbl.cget("text") == "35%"
        timer = app._dub_gain_timer
        if timer is not None:
            app.after_cancel(timer)
            app._dub_gain_timer = None
        app._commit_dub_gain()
        assert saved[-1]["dub_background_gain"] == pytest.approx(0.35)

        app._source_dub = FakeDub()
        app._dub_worker.submit = lambda job: job()
        speaker = SimpleNamespace(name="Kulaklık", id="hp")
        source = SimpleNamespace(name="Hoparlör", id="spk", isloopback=True, is_application=False)
        app.outputs = [speaker]
        app.inputs = [source]
        app.out_box["values"] = (NONE_OUTPUT, "Kulaklık")
        app.loop_obj = type("Loop", (), {"set_dub_exclude": lambda self, enabled: None})()
        app.worker = type("Worker", (), {"is_alive": lambda self: True})()
        app._stopping.clear()
        app.in_var.set(display_input_label(source))
        app.out_var.set("Kulaklık")
        seen.clear()
        app._sync_source_dub()
        previews = [item for item in seen if item[0] == "preview"]
        assert previews
        assert previews[-1][1] is True
        assert previews[-1][2] == pytest.approx(0.35)
        engages = [item for item in seen if item[0] == "engage"]
        assert engages[-1][1] == pytest.approx(0.35)
    finally:
        app.destroy()


def test_settings_dub_checkbox_is_saved_immediately(monkeypatch):
    from ahenk.core.i18n import t

    saved = []
    monkeypatch.setattr("ahenk.core.config.save_preferences", lambda **kwargs: saved.append(kwargs))
    app = App()
    try:
        app._open_settings()
        assert app._dub_toggle.cget("text") == t("dub_toggle")
        assert app._dub_var.get() is False
        app._dub_toggle.invoke()
        assert app.dub_mute_source is True
        assert app.dub_background is False
        assert saved[-1]["dub_mute_source"] is True
        assert app._dub_bg_toggle.cget("text") == t("dub_background")
        app._dub_bg_toggle.invoke()
        assert app.dub_background is True
        assert app.dub_mute_source is False
        assert saved[-1]["dub_background"] is True
        app._close_settings()
        app._open_settings()
        assert app._dub_var.get() is False
        assert app._dub_bg_var.get() is True
    finally:
        app.destroy()


def test_ui_language_en_localizes_remaining_settings_and_lists():
    from ahenk.core.i18n import set_ui_lang

    app = App()
    try:
        app._open_settings()
        app._set_ui_language("en")
        app.update()
        assert app._settings_refs["api_title"].cget("text") == "Gemini API Key"
        assert "ui_help" not in app._settings_refs
        assert "api_help" not in app._settings_refs
        assert app._settings_refs["dub_desc"].cget("text") == "Applies only while translation audio plays."
        assert app._shortcut_status.cget("text") == "Press a key combination · Clear: Backspace / Delete"
        assert app._reset_btn.cget("text") == "Reset settings"
        assert app.src_box["values"][0] == "Automatic"
        assert app.dst_box["values"][0] == "English"
        assert app.out_box["values"][0] == "None"
        geom = app._settings.geometry()
        height = int(geom.split("x")[1].split("+")[0])
        y = app._settings.winfo_y()
        assert y + height <= app._settings.winfo_screenheight()
    finally:
        set_ui_lang("tr")
        app.destroy()


def test_language_names_follow_ui_lang_and_keep_canonical_codes():
    from ahenk.core.i18n import set_ui_lang
    from ahenk.core.languages import (
        canonical_name,
        display_language_names,
        display_name,
        display_source_names,
        source_code,
    )

    try:
        set_ui_lang("en")
        assert display_name("Türkçe") == "Turkish"
        assert display_name("İngilizce") == "English"
        assert canonical_name("Turkish") == "Türkçe"
        assert display_source_names()[0] == "Automatic"
        assert display_language_names()[0] == "English"
        assert source_code(canonical_name("English")) == "en"
    finally:
        set_ui_lang("tr")
    assert display_name("Türkçe") == "Türkçe"


def test_input_and_none_labels_localize_and_resolve_across_languages():
    from types import SimpleNamespace

    from ahenk.audio import devices
    from ahenk.core.i18n import set_ui_lang

    mic = SimpleNamespace(id="1", name="Mic 1", isloopback=False)
    speaker = SimpleNamespace(name="Speaker 1")
    try:
        set_ui_lang("en")
        assert devices.display_input_label(mic) == "[Mic] Mic 1"
        assert devices.find_input_by_label([mic], "[Mic] Mic 1") is mic
        assert devices.find_input_by_label([mic], "[Mikrofon] Mic 1") is mic
        assert devices.none_output_label() == "None"
        assert devices.is_none_output("None") is True
        assert devices.find_output_by_label([speaker], "None") is None
    finally:
        set_ui_lang("tr")
    assert devices.display_input_label(mic) == "[Mikrofon] Mic 1"
    assert devices.none_output_label() == "Hiçbiri"


def test_settings_dialog_is_compact_and_groups_related_controls():
    app = App()
    try:
        app._open_settings()
        app.update()
        assert app._settings.winfo_height() <= 580  # İki sekme de kaydırmasız sığar.
        assert app._settings_scroll.winfo_manager() == ""
        title = app._settings_refs["ui_title"]
        assert title.master is app._ui_lang_btns["tr"].master
        assert app.test_key_btn.master.master is app.key_edge.master
        assert app.save_key_btn.master.master.master is app._settings
        assert "shortcuts_desc" not in app._settings_refs
        app.set_theme("light")
        assert title.cget("fg") == C.text
        assert app.save_key_btn.master.master.cget("bg") == C.panel
        app.set_theme("dark")
        assert title.cget("fg") == C.text
    finally:
        app.destroy()


def test_settings_dialog_scrolls_on_a_short_screen(monkeypatch):
    monkeypatch.setattr("ahenk.gui.win32._monitor_work_area", lambda x, y: (0, 0, 1920, 480))

    app = App()
    try:
        app._open_settings()
        app.update()
        assert app._settings_scroll.winfo_manager() == "pack"
        geom = app._settings.geometry()
        height = int(geom.split("x")[1].split("+")[0])
        assert height <= 480
        assert app._settings.winfo_y() + height <= 480
        app._settings_canvas.update_idletasks()
        assert app._settings_canvas.yview() != (0.0, 1.0)
        # Actions stay visible even when the form is scrolled.
        footer = app.save_key_btn.master.master
        footer_y = footer.winfo_rooty()
        app._settings_canvas.yview_moveto(1.0)
        app.update()
        assert footer.winfo_rooty() == footer_y
        assert app.save_key_btn.winfo_viewable()
    finally:
        app.destroy()


def test_ui_language_switch_applies_live_and_persists():
    from ahenk.core.i18n import set_ui_lang

    app = App()
    try:
        app._open_settings()
        assert app._settings.title() == "Ayarlar"
        app._set_ui_language("en")
        assert app.status.cget("text") == "Ready"
        assert app.heard_lbl.cget("text") == "Heard"
        assert app.trans_lbl.cget("text") == "Translation"
        assert app.start_btn.cget("text") == "Start"
        assert app.stop_btn.cget("text") == "Stop"
        assert app.refresh_btn.cget("text") == "Refresh"
        assert app._settings.title() == "Settings"
        assert app._settings_close_btn.cget("text") == "Close"
        assert config.load().ui_lang == "en"
        app._set_ui_language("tr")
        assert app._settings.title() == "Ayarlar"
        assert app.heard_lbl.cget("text") == "Duyulan"
    finally:
        set_ui_lang("tr")
        app.destroy()


def test_shortcut_capture_suspends_hotkeys_and_records_shifted_digit(monkeypatch):
    from ahenk.system import hotkeys

    monkeypatch.setattr(hotkeys.sys, "platform", "win32")
    app = App()
    try:
        app._open_settings()
        calls = []
        monkeypatch.setattr(app._hotkeys, "replace", lambda shortcuts: calls.append(shortcuts) or None)
        app._suspend_global_hotkeys()
        assert app._hotkeys_suspended is True
        assert calls[-1] == {}
        event = SimpleNamespace(keysym="exclam", keycode=0x31, state=0x0004 | 0x0001)
        app._capture_shortcut(event, app._mute_shortcut_var)
        assert app._mute_shortcut_var.get() == "Ctrl+Shift+1"
        assert "Ctrl+Shift+1" in app._shortcut_status.cget("text")
        app._resume_global_hotkeys()
        assert app._hotkeys_suspended is False
        assert calls[-1] == {"mute": app.mute_shortcut, "start_stop": app.start_stop_shortcut}
    finally:
        app.destroy()


def test_pause_hotkey_is_taken_only_while_translating(monkeypatch):
    from ahenk.system import hotkeys

    app = App()
    try:
        monkeypatch.setattr(hotkeys.sys, "platform", "win32")
        replaced, bound, busy = [], [], []
        monkeypatch.setattr(app._hotkeys, "replace", lambda shortcuts: replaced.append(shortcuts))
        monkeypatch.setattr(
            app._hotkeys, "bind",
            lambda action, shortcut: bound.append((action, shortcut)) or (busy[0] if busy and shortcut else None),
        )
        assert app._restore_global_hotkeys() is None
        assert replaced == [{"mute": app.mute_shortcut, "start_stop": app.start_stop_shortcut}]
        assert bound == []

        alive = [True]
        monkeypatch.setattr(app, "_worker_alive", lambda: alive[0])
        app._sync_pause_hotkey()
        app._sync_pause_hotkey()  # Zaten kayıtlı: yeniden kaydetme.
        assert bound == [("pause", "Ctrl+Shift+F8")]
        alive[0] = False
        app.log_queue.put(("__stopped__", app._session_id))
        app._pump_log()
        assert bound[-1] == ("pause", "")

        # Başka uygulamada kayıtlıysa yalnız uyarılır, diğer kısayollar kalır.
        alive[0] = True
        busy.append("Already registered")
        app._sync_pause_hotkey()
        assert app._pause_bound == ""
        assert "Ctrl+P" in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_rejected_saved_shortcut_does_not_block_the_others():
    config.save_preferences(mute_shortcut="Shift+A", pause_shortcut="F8")
    app = App()
    try:
        assert (app.mute_shortcut, app.pause_shortcut) == ("", "F8")
        assert app.start_stop_shortcut == "Ctrl+Shift+Space"
        assert "Shift+A" in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_reset_settings_restores_defaults_and_keeps_api_key(monkeypatch):
    asked = []
    monkeypatch.setattr(
        "tkinter.messagebox.askyesno",
        lambda *args, **kwargs: asked.append(args) or True,
    )
    app = App()
    try:
        monkeypatch.setattr(app, "refresh_devices", lambda async_scan=True: None)
        app._open_settings()
        app._key_draft_var.set("sk-reset")
        app.save_key(report_success=False)
        app.set_theme("light")
        app._set_ui_language("en")
        app.mute_shortcut = "Ctrl+Alt+M"
        app.start_stop_shortcut = "F9"
        app.dub_mute_source = True
        app.dub_background = False

        app._reset_settings()

        cfg = config.load()
        assert asked
        assert cfg.api_key == "sk-reset"
        assert cfg.theme == "dark"
        assert cfg.ui_lang == "tr"
        assert cfg.mute_shortcut == "Ctrl+Shift+M"
        assert cfg.start_stop_shortcut == "Ctrl+Shift+Space"
        assert app._theme == "dark"
        assert app.mute_shortcut == "Ctrl+Shift+M"
        assert app.start_stop_shortcut == "Ctrl+Shift+Space"
        assert app.dub_mute_source is False
        assert app._settings is not None
        assert app._settings.title() == "Ayarlar"
        assert app._mute_shortcut_var.get() == "Ctrl+Shift+M"
    finally:
        from ahenk.core.i18n import set_ui_lang
        set_ui_lang("tr")
        app.destroy()


def test_settings_tabs_fixed_volume_opacity_glossary_and_overlay_wheel(monkeypatch):
    from types import SimpleNamespace

    captured_kwargs = {}

    class DummyLoop:
        def __init__(self, **kwargs):
            captured_kwargs.update(kwargs)

        def request_stop(self):
            pass

    app = App()
    try:
        app._open_settings()
        assert set(app._settings_tab_btns) == {"general", "translation"}
        assert app._pause_shortcut_var.get() == "Ctrl+Shift+F8"
        app._switch_settings_tab("translation")
        app.update()
        assert app._settings_active_tab == "translation"
        assert app._settings_tab_frames["translation"].winfo_manager() == "pack"
        assert app._settings_tab_frames["general"].winfo_manager() == ""

        assert "volume_lbl" not in app._settings_refs
        assert "bu cihazda" in app._settings_refs["history_hint"].cget("text")

        app.toggle_overlay()
        app._overlay_alpha_var.set(65)
        app._on_overlay_alpha_slider("65")
        if app._overlay_alpha_timer is not None:
            app.after_cancel(app._overlay_alpha_timer)
            app._overlay_alpha_timer = None
        app._commit_overlay_alpha()
        assert app.overlay_alpha == pytest.approx(0.65)
        assert app._overlay_alpha_pct_lbl.cget("text") == "65%"
        assert config.load().overlay_alpha == pytest.approx(0.65)

        # Ctrl+Tekerlek opaklık adımı
        app._adjust_overlay_alpha(0.10)
        assert app.overlay_alpha == pytest.approx(0.75)
        assert app._overlay_alpha_pct_lbl.cget("text") == "75%"

        # Özel sözlük kaydı ve SystemAudioLoop'a aktarımı
        monkeypatch.setattr(app, "_register_global_hotkeys", lambda **_kw: None)
        app._key_draft_var.set("sk-glossary")
        app._glossary_text.delete("1.0", tk.END)
        app._glossary_text.insert("1.0", "Ahenk: Ahenk\nCUDA: CUDA")
        glossary = app._glossary_text
        app._switch_settings_tab("general")
        app._switch_settings_tab("translation")
        assert app._glossary_text is glossary
        app._save_settings()
        assert config.load().glossary == "Ahenk: Ahenk\nCUDA: CUDA"

        mic = SimpleNamespace(id="m1", name="Mic 1", isloopback=False)
        app.inputs = [mic]
        app.in_box["values"] = ["[Mikrofon] Mic 1"]
        app.in_var.set("[Mikrofon] Mic 1")
        app.out_var.set(NONE_OUTPUT)
        monkeypatch.setattr("ahenk.gui.panels.session._create_audio_loop", lambda **kw: DummyLoop(**kw))
        monkeypatch.setattr("threading.Thread", lambda **kw: SimpleNamespace(start=lambda: None, is_alive=lambda: False))
        app.start()
        assert captured_kwargs["volume"] == pytest.approx(1.0)
        assert captured_kwargs["glossary"] == ["Ahenk: Ahenk", "CUDA: CUDA"]
    finally:
        app.destroy()


def test_unsaved_key_is_discarded_on_close(monkeypatch):
    config.save_api_key("sk-iyi")
    app = App()
    try:
        used = ready_to_start(app, monkeypatch)
        app._open_settings()
        app._key_draft_var.set("yarim")
        app._close_settings()
        app.start()
        assert used == ["sk-iyi"]
        assert config.load().api_key == "sk-iyi"
        app.worker.join(timeout=5)
        app._open_settings()
        assert app._key_draft_var.get() == "sk-iyi"
        app._key_draft_var.set("sk-yeni")
        assert app.save_key()
        assert app.key_var.get() == config.load().api_key == "sk-yeni"
    finally:
        app.destroy()


def test_environment_key_is_used_but_never_stored(monkeypatch):
    config.save_api_key("sk-kayitli")
    monkeypatch.setenv("GEMINI_API_KEY", "sk-ortam")
    app = App()
    try:
        used = ready_to_start(app, monkeypatch)
        app.start()
        assert used == ["sk-ortam"]
        app.worker.join(timeout=5)
        app._open_settings()
        assert app._key_draft_var.get() == "sk-kayitli"
        assert "GEMINI_API_KEY" in app._settings_status["text"]
        monkeypatch.setattr(app, "_register_global_hotkeys", lambda **_kw: None)
        app._save_settings()
        assert app.key_var.get() == "sk-ortam"
        assert config.load().api_key == "sk-kayitli"
    finally:
        app.destroy()


def test_first_run_does_not_store_automatic_devices(monkeypatch):
    from types import SimpleNamespace

    speaker = SimpleNamespace(id="s", name="Hoparlör", isloopback=True)
    app = App()
    try:
        monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
        app._apply_devices([speaker], [speaker], "Hoparlör")
        app._do_save_user_prefs()
        assert (config.load().input_device, config.load().output_device) == ("", "")
        assert app.out_var.get() == "Hoparlör"
    finally:
        app.destroy()


def test_unreadable_settings_are_reported_and_left_alone(monkeypatch):
    config.save_preferences(theme="light", glossary="Ahenk: Ahenk")
    before = config.config_path().read_bytes()
    monkeypatch.setattr(config, "_IO_RETRY_DELAYS", ())
    real = config.Path.read_bytes

    def locked(self):
        raise PermissionError(13, "kilitli")

    monkeypatch.setattr(config.Path, "read_bytes", locked)
    app = App()
    try:
        monkeypatch.setattr(config.Path, "read_bytes", real)
        assert "Ayar dosyası okunamadı" in app.log.get("1.0", "end")
        app._do_save_user_prefs()
        assert config.config_path().read_bytes() == before
    finally:
        app.destroy()


def test_closing_settings_asks_about_unsaved_changes(monkeypatch):
    answers, asked = [], []
    monkeypatch.setattr(
        "tkinter.messagebox.askyesnocancel", lambda *a, **k: asked.append(a) or answers.pop(0)
    )
    app = App()
    try:
        monkeypatch.setattr(app, "_register_global_hotkeys", lambda **_kw: None)
        app._open_settings()
        app._settings_close_btn.invoke()  # Değişiklik yok: soru da yok.
        assert app._settings is None and not asked

        app._open_settings()
        app._switch_settings_tab("translation")
        app._glossary_text.insert("1.0", "Ahenk")
        answers[:] = [None, True]
        app._settings_close_btn.invoke()
        assert app._settings is not None  # Vazgeç: pencere ve yazılan kalır.
        app._settings_close_btn.invoke()
        assert app._settings is None
        assert config.load().glossary == "Ahenk"

        app._open_settings()
        app._mute_shortcut_var.set("Ctrl+Shift+K")
        answers[:] = [False]
        app._settings_close_btn.invoke()
        assert app._settings is None
        assert config.load().mute_shortcut == app.mute_shortcut == "Ctrl+Shift+M"

        app._open_settings()
        app._mute_shortcut_var.set("Shift+A")  # Kaydedilemiyorsa kapanıp kaybolmasın.
        answers[:] = [True]
        app._settings_close_btn.invoke()
        assert app._settings is not None

        closed = []
        monkeypatch.setattr(app, "_on_close", lambda: closed.append(True))
        answers[:] = [None, False]
        app._request_close()
        assert not closed
        app._request_close()
        assert closed == [True]
    finally:
        app.destroy()


def test_reset_with_settings_open_keeps_separator_lines(monkeypatch):
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *args, **kwargs: True)
    app = App()
    try:
        monkeypatch.setattr(app, "refresh_devices", lambda async_scan=True: None)
        app.set_theme("light")
        app._open_settings()
        edges = [w for w in widgets(app._settings) if isinstance(w, tk.Frame) and w.cget("bg") == C.line]
        assert edges
        app._reset_settings()
        assert C.current == "dark"
        assert {w.cget("bg") for w in edges if w.winfo_exists()} == {C.line}
    finally:
        app.destroy()


@pytest.mark.parametrize("language", ["tr", "en"])
def test_switching_settings_tabs_does_not_move_the_window(language):
    from ahenk.core.i18n import set_ui_lang

    config.save_preferences(ui_lang=language)
    app = App()
    try:
        app._open_settings()
        app.update()
        opened = app._settings.geometry()
        for tab in ("translation", "general", "translation"):
            app._switch_settings_tab(tab)
            app.update()
            assert app._settings.geometry() == opened
            assert not app._settings_scroll.winfo_manager()
    finally:
        set_ui_lang("tr")
        app.destroy()
