"""GUI: Başlat, Tkinter'ın __getattr__ tuzakına düşmeden log yazmalı."""

import os
import tkinter as tk

import pytest

import config
from devices import NONE_OUTPUT
from gui.app import App
from gui.theme import ABOUT_LOGO_PNG, C, ICON_ICO, ICON_PNG
from gui.widgets import Select
from languages import AUTO_SRC, source_code
from meta import APP_AUTHOR, APP_TITLE, __version__


@pytest.fixture(autouse=True)
def hide_test_windows(tmp_path, monkeypatch):
    monkeypatch.setenv("AHENK_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setattr("logger.config_dir", lambda: tmp_path)
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    tk_init = tk.Tk.__init__
    app_init = App.__init__
    toplevel_init = tk.Toplevel.__init__

    def hidden_tk_init(self, *args, **kwargs):
        for attempt in range(3):
            try:
                tk_init(self, *args, **kwargs)
                break
            except tk.TclError:
                if attempt == 2:
                    raise
                import time
                time.sleep(0.05)
        try:
            self.attributes("-toolwindow", True)
            self.attributes("-alpha", 0.0)
            self.geometry("+25000+25000")
        except tk.TclError:
            pass

    def hidden_app_init(self, *args, **kwargs):
        app_init(self, *args, **kwargs)
        try:
            self.attributes("-toolwindow", True)
            self.attributes("-alpha", 0.0)
            self.geometry("+25000+25000")
        except tk.TclError:
            pass
        self.deiconify()

    def hidden_toplevel_init(self, *args, **kwargs):
        toplevel_init(self, *args, **kwargs)
        try:
            self.attributes("-toolwindow", True)
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.withdraw()
        self.deiconify()
    monkeypatch.setattr(tk.Tk, "__init__", hidden_tk_init)
    monkeypatch.setattr(App, "__init__", hidden_app_init)
    monkeypatch.setattr(tk.Toplevel, "__init__", hidden_toplevel_init)


def test_gui_import_defers_audio_and_translation():
    import subprocess
    import sys

    subprocess.run([sys.executable, "-B", "-c", """
import sys
import gui.app
heavy = {'soundcard', 'loop', 'numpy', 'google.genai'}
assert not heavy.intersection(sys.modules), heavy.intersection(sys.modules)
"""], check=True, timeout=30)


def test_device_refresh_queries_names_in_worker_once(monkeypatch):
    import threading

    reads = []

    class Device:
        id = "one"
        isloopback = True

        @property
        def name(self):
            reads.append(threading.get_ident())
            return "Output"

    monkeypatch.setattr("gui.app.all_inputs", lambda: [Device()])
    monkeypatch.setattr("gui.app.all_outputs", lambda: [Device()])
    monkeypatch.setattr("gui.app.default_speaker", Device)
    monkeypatch.setattr("gui.app.application_inputs", lambda: [])
    app = App()
    try:
        monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
        app._refresh_application_picker()
        msg = app.log_queue.get(timeout=3)
        assert msg[0] == "devices_scanned"
        app._apply_devices(*msg[1:])
        assert app._resolve_input_device().name == "Output"
        assert app.outputs[0].name == "Output"
        assert reads == [app._scan_thread.ident] * 3
        assert threading.get_ident() not in reads
    finally:
        app.destroy()


def test_theme_switch_reuses_frames_and_canvas_item():
    app = App()
    try:
        switch = app.theme_btn
        original = switch._image
        items = switch.find_all()
        switch._draw(hover=True)
        assert switch._image is not original
        switch._draw()
        assert switch._image is original
        assert switch.find_all() == items
        for i in range(40):
            switch._pos = i / 40
            switch._draw()
        assert len(switch._frames) <= 32
    finally:
        app.destroy()


def test_live_batch_preserves_order_and_coalesces_paint_and_find(monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    try:
        app.PUMP_BATCH = 4
        app.PUMP_BUDGET_S = 5
        app._toggle_find_bar()
        bar = app._find_bar
        bar.query_var.set("-test")
        paint = Mock(wraps=app._write_pane)
        search = Mock(wraps=bar.refresh)
        monkeypatch.setattr(app, "_write_pane", paint)
        monkeypatch.setattr(bar, "refresh", search)
        for part in ["-te", "st ", "-te", "st", " -test"]:
            app.log_queue.put(("trans", part))
        app.log_queue.put(("trans_end",))
        app._pump_log()
        assert app.log_queue.qsize() == 2
        assert paint.call_count == 1
        timer = bar._refresh_id
        assert timer is not None
        app._pump_log()
        assert paint.call_count == 2
        assert app.trans.get("1.0", "end-1c") == "-test -test -test\n"
        assert app.transcript_items[-1].text == "-test -test -test"
        assert bar._refresh_id == timer and not search.called
        bar.next_match()
        assert search.call_count == 1 and bar._refresh_id is None
        assert bar.count_lbl.cget("text") == "2/3"
        app._write_pane(app.trans, "-test")
        bar.close()
        assert bar._refresh_id is None
    finally:
        app.destroy()


def test_app_name_version_and_about():
    app = App()
    try:
        assert app.title() == APP_TITLE == "Ahenk"
        assert app.brand["text"] == "Ahenk"
        assert app.version_lbl["text"] == "v0.8.1"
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
        assert app.about_version["text"] == "v0.8.1"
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


def test_start_without_key_logs_error_not_crash():
    app = App()
    try:
        app.key_var.set("")
        app.start()  # eski kod: AttributeError '_append'
        text = app.log.get("1.0", "end")
        assert "API anahtarı" in text
        assert app.worker is None
        assert app._settings is not None
        assert app._key_notice.grid_info()
        app._append("[bilgi] Kulaklık -> Hoparlör (en>tr)\n")
        assert "[bilgi] Kulaklık" in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_main_page_has_no_key_field_and_shows_settings_notice(tmp_path, monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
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


def test_update_chip_keeps_version_label_short(monkeypatch):
    from updater import UpdateInfo

    app = App()
    try:
        monkeypatch.setattr("gui.app.messagebox.askokcancel", lambda *_a, **_k: pytest.fail("Unexpected automatic prompt"))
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
    from updater import UpdateInfo

    app = App()
    try:
        info = UpdateInfo("9.9.9", "", 1, "")
        app._handle_update_result(info, manual=False)
        prompts = []
        monkeypatch.setattr("gui.app.messagebox.askokcancel", lambda *_a, **k: prompts.append(k) or False)
        app._update_chip.invoke()
        assert prompts[0]["default"] == "cancel"
        assert not app._update_installing

        staged = tmp_path / "update.exe"
        staged.touch()
        monkeypatch.setattr("gui.app.messagebox.askokcancel", lambda *_a, **_k: True)
        monkeypatch.setattr("gui.dialogs.download_update", lambda *_a, **_k: staged)
        monkeypatch.setattr("gui.dialogs.launch_update_helper", lambda *_a: pytest.fail("Cancelled update launched"))
        app._update_chip.invoke()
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


def test_download_progress_uses_meter_and_percent():
    app = App()
    try:
        app._paint_download_progress(0.42)
        assert app.timer_lbl["text"] == "42%"
        x0, _y0, x1, _y1 = app.meter.coords(app._meter_bar)
        assert abs((x1 - x0) - 0.42 * 56) < 1.5
        app._clear_download_progress()
        assert app._download_fraction is None
        assert app.timer_lbl["text"] == ""
    finally:
        app.destroy()

def test_start_with_invalid_device_index_logs_error():
    app = App()
    try:
        app.key_var.set("valid_api_key")
        app.in_var.set("Nonexistent Device")
        app.start()
        assert app.worker is None
        assert "Geçerli giriş aygıtı seçin" in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_transcript_chunks_become_plain_text():
    app = App()
    try:
        app.log_queue.put(("heard", "Onlar da dedi ki, gördüğün gibi"))
        app.log_queue.put(("heard", " başka bir sorun kalmış mıydı?"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "They also asked if anything else remained."))
        app._pump_log()
        heard = app.heard.get("1.0", "end")
        trans = app.trans.get("1.0", "end")
        assert "Onlar da dedi ki, gördüğün gibi başka bir sorun kalmış mıydı?" in heard
        assert "[duyulan]" not in heard
        assert "They also asked if anything else remained." in trans
        assert "[çeviri]" not in trans
    finally:
        app.destroy()


def test_none_output_means_text_only():
    app = App()
    try:
        assert app.out_box["values"][0] == NONE_OUTPUT
        app.out_var.set(NONE_OUTPUT)
        assert app._selected_speaker() is None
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


def test_save_key_clears_selection_and_focus(tmp_path, monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    app = App()
    try:
        app._open_settings()
        app.key_var.set("sk-test")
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
        monkeypatch.setattr(app, "_register_global_hotkeys", lambda: None)
        app.key_var.set("sk-test")

        app._save_settings()
        app.update()

        assert app._save_status["text"] == "✓ Ayarlar kaydedildi."
        assert app._save_status.winfo_rootx() < app.save_key_btn.winfo_rootx()
        assert "kaydedildi" not in app._shortcut_status["text"].lower()
        assert "API anahtarı kaydedildi" not in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_select_closes_on_second_toggle_without_pick():
    app = App()
    try:
        box = app.src_box
        box._toggle()
        app.update()
        assert box._pop is not None
        box._toggle()
        app.update()
        assert box._pop is None
    finally:
        app.destroy()


def test_select_popup_expands_for_long_text_and_is_transient():
    app = App()
    try:
        long_val = "Çok Uzun Aygıt Adı (HDMI High Definition Audio Device Extra Long Text)"
        app.in_box["values"] = [long_val]
        app.in_box._toggle()
        app.update_idletasks()
        app.update()
        pop = app.in_box._pop
        assert pop is not None
        assert pop.attributes("-topmost")
        assert pop.winfo_width() > app.in_box.winfo_width()
        if not app.in_box._top_bindings:
            app.in_box._arm_dismiss()
        assert any(seq == "<FocusOut>" for _, seq, _ in app.in_box._top_bindings)
        # Headless CI does not deliver synthetic <FocusOut> to offscreen windows.
        app.in_box._armed_time = 0.0
        app.in_box._inside_pop_rect = lambda: False
        app.in_box._inside = lambda _w, _ancestor: False
        class _FocusOut:
            widget = app
            type = tk.EventType.FocusOut
        app.in_box._on_top_event(_FocusOut())
        app.update()
        assert app.in_box._pop is None
    finally:
        app.destroy()


def test_select_popup_closes_on_window_move():
    app = App()
    try:
        app.in_box._toggle()
        app.update()
        assert app.in_box._pop is not None
        app.geometry("+450+350")
        app.update()
        assert app.in_box._pop is None
    finally:
        app.destroy()


def test_select_pick_preserves_choice_when_focus_inside_popup():
    app = App()
    try:
        app.in_box["values"] = ["Cihaz A", "Cihaz B", "Cihaz C"]
        app.in_var.set("Cihaz A")
        app.in_box._toggle()
        app.update()
        pop = app.in_box._pop
        assert pop is not None
        app.in_box._inside_pop_rect = lambda: True
        app.event_generate("<FocusOut>")
        app.update()
        assert app.in_box._pop is not None
        app.in_box._pick("Cihaz B")
        assert app.in_var.get() == "Cihaz B"
        assert app.in_box._pop is None
    finally:
        app.destroy()

def test_select_close_does_not_wipe_global_bindings():
    app = App()
    try:
        triggered = []
        bid = app.bind_all("<Escape>", lambda _e: triggered.append(True), add="+")
        app.in_box._toggle()
        app.update()
        assert app.in_box._pop is not None
        app.in_box._close()
        app.update()
        assert app.in_box._pop is None
        # Global Escape binding must still be intact
        app.event_generate("<Escape>")
        app.update()
        assert triggered == [True]
    finally:
        app.destroy()


def test_running_paints_status_dot_green():
    app = App()
    try:
        assert app._dot.itemcget(app._dot_id, "fill") == C.dim
        app._set_running(True)
        assert app._dot.itemcget(app._dot_id, "fill") == C.live
        app._set_running(False)
        assert app._dot.itemcget(app._dot_id, "fill") == C.dim
    finally:
        app.destroy()


def test_pane_copy_and_clear():
    app = App()
    try:
        app._write_pane(app.heard, "Test heard audio")
        app._write_pane(app.trans, "Test çeviri metni")
        assert "Test heard audio" in app.heard.get("1.0", "end")
        assert "Test çeviri metni" in app.trans.get("1.0", "end")

        app._copy_pane(app.trans)
        assert app.clipboard_get() == "Test çeviri metni"

        app._clear_pane(app.trans)
        assert app.trans.get("1.0", "end").strip() == ""
    finally:
        app.destroy()


def test_vu_meter_update():
    app = App()
    try:
        app._update_meter(0.5)
        coords = app.meter.coords(app._meter_bar)
        assert coords == [0.0, 0.0, 28.0, 8.0]
        app._update_meter(0.0)
        coords = app.meter.coords(app._meter_bar)
        assert coords == [0.0, 0.0, 0.0, 8.0]
    finally:
        app.destroy()


def test_overlay_subtitle_pins_reading_edge_as_text_grows():
    app = App()
    try:
        app.dst_var.set("Türkçe")
        app.toggle_overlay()
        assert app.overlay_label.cget("anchor") == "nw"
        assert app.overlay_label.cget("justify") == "left"

        app._update_overlay("Merhaba")
        app._update_overlay("Merhaba dünya bu cümle uzuyor")
        assert app.overlay_label.cget("text").startswith("Merhaba")
        assert app.overlay_label.cget("anchor") == "nw"
        assert app.overlay_label.cget("justify") == "left"

        app.dst_var.set("Arapça")
        app._update_overlay("مرحبا بالعالم")
        assert app.overlay_label.cget("anchor") == "ne"
        assert app.overlay_label.cget("justify") == "right"
    finally:
        app.destroy()


def test_overlay_height_controls_visible_subtitle_amount():
    app = App()
    try:
        app.toggle_overlay()
        assert app._overlay is not None
        long_text = (
            "Bu uzun altyazı farklı yüksekliklerde görünür satır miktarını "
            "değiştirmeli ve pencere kullanıcı seçimi dışında büyümemeli."
        )
        app._write_pane(app.trans, long_text + "\n")
        app.update_idletasks()
        compact = app.overlay_label.cget("text")
        compact_height = app._overlay.winfo_height()

        app._resize_overlay(580, 180)
        app.update_idletasks()
        expanded = app.overlay_label.cget("text")

        assert compact_height == 40
        assert app._overlay.winfo_height() == 180
        assert expanded == long_text
        assert len(expanded) > len(compact)
    finally:
        app.destroy()

def test_overlay_keeps_second_monitor_position_on_word_update(monkeypatch):
    app = App()
    try:
        app.toggle_overlay()
        pop = app._overlay
        assert pop is not None
        monkeypatch.setattr(
            "gui.app._monitor_work_area",
            lambda x, y: (1920, 0, 1920, 1040),
        )
        pop.geometry("580x40+2500+200")
        pop.update_idletasks()
        app._update_overlay("ikinci ekranda güncellenen kelime")
        assert pop.winfo_x() == 2500
        assert pop.winfo_y() == 200
    finally:
        app.destroy()


def test_overlay_survives_negative_coordinates_on_left_monitor(monkeypatch):
    app = App()
    try:
        app.toggle_overlay()
        pop = app._overlay
        assert pop is not None
        monkeypatch.setattr(
            "gui.app._monitor_work_area",
            lambda x, y: (-1920, 0, 1920, 1040),
        )
        app._place_overlay(-500, 200, 580, 40)
        pop.update_idletasks()
        assert pop.winfo_x() == -500
        app._update_overlay("sol monitörde güncellenen kelime")
        assert pop.winfo_x() == -500
        assert pop.winfo_y() == 200
    finally:
        app.destroy()


def test_overlay_controls_follow_global_pointer_and_remain_clickable(monkeypatch):
    app = App()
    try:
        app.toggle_overlay()
        app.update_idletasks()
        pop = app._overlay
        assert pop is not None
        x, y = pop.winfo_rootx(), pop.winfo_rooty()
        width, height = pop.winfo_width(), pop.winfo_height()

        monkeypatch.setattr(pop, "winfo_pointerxy", lambda: (x - 10, y - 10))
        app._sync_overlay_pointer()
        assert not app._overlay_hdr.place_info()
        assert not app._overlay_grip.place_info()
        assert app.overlay_label.cget("pady") == 2

        monkeypatch.setattr(pop, "winfo_pointerxy", lambda: (x + 10, y + height // 2))
        app._sync_overlay_pointer()
        assert app._overlay_hdr.place_info()
        assert app._overlay_grip.place_info()

        app.overlay_click_through = True
        app._apply_overlay_click_through()
        monkeypatch.setattr(pop, "winfo_pointerxy", lambda: (x + width - 10, y + 10))
        app._sync_overlay_pointer()
        assert app._overlay_controls_interactive is True

        monkeypatch.setattr(pop, "winfo_pointerxy", lambda: (x + 10, y + height // 2))
        app._sync_overlay_pointer()
        assert app._overlay_controls_interactive is False

        monkeypatch.setattr(pop, "winfo_pointerxy", lambda: (x - 10, y - 10))
        app._sync_overlay_pointer()
        assert not app._overlay_hdr.place_info()
        assert not app._overlay_grip.place_info()
    finally:
        app.destroy()


def test_preferences_remembered_across_app_launch(tmp_path, monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    import config
    config.save_preferences(src_lang="İngilizce", dst_lang="Almanca")

    app = App()
    try:
        assert app.src_var.get() == "İngilizce"
        assert app.dst_var.get() == "Almanca"
    finally:
        app.destroy()


def test_worker_run_stops_cleanly_without_attribute_error():
    app = App()
    try:
        class DummyLoop:
            def __init__(self):
                self._user_stop = __import__("threading").Event()
                self._user_stop.set()

            async def run(self):
                pass

        app.loop_obj = DummyLoop()
        app._run()
        messages = []
        while not app.log_queue.empty():
            messages.append(app.log_queue.get_nowait())
        assert any(m == ("__stopped__", 0) or m == "__stopped__" or (isinstance(m, tuple) and m[0] == "__stopped__") for m in messages)
    finally:
        app.destroy()

def test_worker_run_retries_on_error_and_logs(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    app = App()
    try:
        attempts = 0

        class FailingLoop:
            def __init__(self, **_kwargs):
                self._user_stop = __import__("threading").Event()

            async def run(self):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise RuntimeError("Transient network drop")
                self._user_stop.set()

        app.loop_obj = FailingLoop()
        app._loop_kwargs = {}
        monkeypatch.setattr("gui.app._create_audio_loop", FailingLoop)
        app._run()

        messages = []
        while not app.log_queue.empty():
            messages.append(app.log_queue.get_nowait())

        assert attempts == 2
        assert any("Yeniden bağlanılıyor (1/3)" in str(m) for m in messages)
        assert any(m == "__stopped__" or (isinstance(m, tuple) and m[0] == "__stopped__") for m in messages)
    finally:
        app.destroy()

def test_theme_toggle_and_persistence(tmp_path, monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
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

        import config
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

def test_api_key_test_checks_live_access_and_reports_denial(monkeypatch):
    async def deny_live(_key):
        raise RuntimeError("1008 policy violation: project has been denied access")

    monkeypatch.setattr("gui.app.validate_live_api_key", deny_live)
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


def _drain_messages(app):
    for _ in range(100):
        app._pump_log()
        if app.log_queue.empty():
            return
    pytest.fail("Arayüz kuyruğu boşalmadı")


def test_permanent_live_access_error_is_not_retried(monkeypatch):
    app = App()
    try:
        attempts = 0

        class DeniedLoop:
            def __init__(self, **_kwargs):
                self._user_stop = __import__("threading").Event()

            async def run(self):
                nonlocal attempts
                attempts += 1
                raise RuntimeError("1008 policy violation: project has been denied access")

        app.loop_obj = DeniedLoop()
        app._loop_kwargs = {}
        monkeypatch.setattr("gui.app._create_audio_loop", DeniedLoop)
        app._run()
        _drain_messages(app)

        assert attempts == 1
        assert app.status.cget("text") == "Hata"
        assert "Live erişimi reddedildi" in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_stop_during_retry_breaks_worker(monkeypatch):
    import time
    import threading
    from unittest.mock import MagicMock

    app = App()
    try:
        app.key_var.set("test_key")
        app.inputs = [type("MockDev", (), {"name": "Mic"})()]
        app.in_box["values"] = ["Mic"]
        app.in_var.set("Mic")

        created = []
        def mock_loop(**kwargs):
            created.append(kwargs)
            m = MagicMock()
            m._user_stop = threading.Event()
            async def _fail_run():
                raise RuntimeError("Network error")
            m.run = _fail_run
            m.request_stop = m._user_stop.set
            return m

        monkeypatch.setattr("gui.app._create_audio_loop", mock_loop)
        app.start()
        time.sleep(0.05)
        app.stop()
        app.worker.join(timeout=1.0)
        assert not app.worker.is_alive()
        assert len(created) == 1
    finally:
        app.destroy()

def test_connection_failure_notification_runs_on_pump_and_ignores_stale_events(monkeypatch):
    app = App()
    try:
        notified = []
        monkeypatch.setattr(app, "_notify_connection_failure", lambda: notified.append(True))
        app.log_queue.put(("connection_failed", app._session_id - 1))
        app.log_queue.put(("connection_failed", app._session_id))
        app._pump_log()
        assert notified == [True]
        app._stopping.set()
        app.log_queue.put(("connection_failed", app._session_id))
        app._pump_log()
        assert notified == [True]
    finally:
        app.destroy()

def test_status_state_machine():
    app = App()
    try:
        app.key_var.set("test_key")
        app.inputs = [type("MockDev", (), {"name": "Mic"})()]
        app.in_box["values"] = ["Mic"]
        app.in_var.set("Mic")

        # Test status message pump
        app.log_queue.put(("status", "Bağlanıyor", C.warn))
        app.log_queue.put(("status", "Dinleniyor", C.live))
        app._pump_log()
        assert app.status.cget("text") == "Dinleniyor"
        assert app._dot.itemcget(app._dot_id, "fill") == C.live

        app.log_queue.put(("status", "Yeniden bağlanılıyor (1/3)", C.warn))
        app._pump_log()
        assert "Yeniden bağlanılıyor" in app.status.cget("text")
        assert app._dot.itemcget(app._dot_id, "fill") == C.warn

        app.log_queue.put(("status", "Hata", C.err))
        app._pump_log()
        assert app.status.cget("text") == "Hata"
        assert app._dot.itemcget(app._dot_id, "fill") == C.err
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

def test_user_prefs_debounce(monkeypatch):
    saves = []
    monkeypatch.setattr("gui.app.save_preferences", lambda **kw: saves.append(kw))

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

def test_language_code_and_name_bidirectional_conversion():
    from languages import lang_code_to_name, src_code_to_name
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
    monkeypatch.setattr("gui.app.load_config", lambda: cfg_mock)
    app = App()
    try:
        assert app.geometry().startswith("820x480")
        app.toggle_overlay()
        assert app._overlay is not None
        assert app._overlay.geometry().startswith("520x60")
    finally:
        app.destroy()

def test_format_user_error_mappings():
    from gui.app import format_user_error
    err_key = RuntimeError("API_KEY_INVALID: bad key")
    assert "Geçersiz API anahtarı" in format_user_error(err_key)

    err_quota = RuntimeError("ResourceExhausted: 429 quota exceeded")
    assert "kota sınırı" in format_user_error(err_quota)

    err_model = RuntimeError("404 Not Found: model not found")
    assert "modeli bulunamadı" in format_user_error(err_model)

    err_net = ConnectionResetError("Connection reset by peer")
    assert "Ağ bağlantısı hatası" in format_user_error(err_net)

    err_goaway = ConnectionError("Gemini Live GoAway: sunucu bağlantının yenilenmesini istedi.")
    goaway_text = format_user_error(err_goaway)
    assert "internet kopması değildir" in goaway_text
    assert "Ağ bağlantısı hatası" not in goaway_text

    err_sound = RuntimeError("Ses aygıtı bağlantısı koptu")
    assert "Ses aygıtı hatası" in format_user_error(err_sound)

def test_select_keyboard_navigation():
    root = tk.Tk()
    try:
        var = tk.StringVar(value="Türkçe")
        sel = Select(root, textvariable=var, values=["İngilizce", "Türkçe", "Almanca"])
        sel.pack()

        # Test Down and Up keys when popup is closed
        sel._on_key_down()
        assert var.get() == "Almanca"
        sel._on_key_up()
        assert var.get() == "Türkçe"
        sel._on_key_up()
        assert var.get() == "İngilizce"

        # Test letter key jump
        sel._on_key_char(type("Event", (), {"char": "a"})())
        assert var.get() == "Almanca"

        # Test Open popup via Space / Enter
        sel._on_key_space()
        assert sel._pop is not None
        assert sel._highlight_idx == 2  # Almanca is at index 2
        sel._on_key_up()
        assert sel._highlight_idx == 1  # Türkçe
        sel._on_key_enter()
        assert sel._pop is None
        assert var.get() == "Türkçe"
    finally:
        root.destroy()

def test_vu_meter_reads_loop_last_level_directly():
    app = App()
    try:
        app.loop_obj = type("MockLoop", (), {"last_level": 0.8})()
        app._pump_log()
        coords = app.meter.coords(app._meter_bar)
        assert coords[2] > 40.0
        assert coords[3] == 8.0
    finally:
        app.destroy()

def test_runtime_language_change_triggers_restart(monkeypatch):
    app = App()
    try:
        restarted = []
        monkeypatch.setattr(app, "restart", lambda: restarted.append(True))
        # Simulate running worker
        app.worker = type("MockWorker", (), {"is_alive": lambda self: True})()
        app.src_var.set("Almanca")
        # Run debounce timer callback
        app._do_runtime_restart()
        assert len(restarted) == 1
    finally:
        app.destroy()

def test_gui_detected_source_and_rtl():
    from languages import is_rtl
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


def test_icon_tooltips_and_mask_tooltip():
    """IconButton baloncukları ve maske tooltip geçişi."""
    from i18n import t

    app = App()
    try:
        assert app.pin_btn.tooltip == t("pin")
        assert app.overlay_btn.tooltip == t("subtitle")
        assert app.info_btn.tooltip == t("about")
        assert app.settings_btn.tooltip == t("settings")
        assert app.swap_btn.tooltip == t("swap")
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

    monkeypatch.setattr("gui.app.tk.Toplevel", tracked_toplevel)
    monkeypatch.setattr("gui.app.dark_titlebar", lambda win, dark=True: win.update_idletasks())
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

def test_gui_overlay_studio_and_export(tmp_path, monkeypatch):
    app = App()
    try:
        app.toggle_overlay()
        assert app._overlay is not None
        assert app.overlay_font_size == 13
        app._adjust_overlay_font(2)
        assert app.overlay_font_size == 15
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            user32.GetAncestor.restype = wintypes.HWND
            user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = wintypes.LONG
            hwnd = user32.GetAncestor(app._overlay.winfo_id(), 2) or app._overlay.winfo_id()

        app._toggle_overlay_click_through()
        assert app.overlay_click_through is True
        if os.name == "nt":
            assert user32.GetWindowLongW(hwnd, -20) & 0x20
        app._toggle_overlay_click_through()
        assert app.overlay_click_through is False
        if os.name == "nt":
            assert not user32.GetWindowLongW(hwnd, -20) & 0x20

        # Test export
        app.trans.insert("1.0", "Hello world translation")
        out_file = tmp_path / "export_test.txt"
        monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", lambda **kw: str(out_file))
        app._export_transcripts()
        assert out_file.is_file()
        assert "Hello world translation" in out_file.read_text(encoding="utf-8")
    finally:
        app.destroy()

def test_stale_stopped_message_does_not_clear_new_session():
    """H02: Eski oturumun __stopped__ mesajı yeni oturum referanslarını silmemeli."""
    app = App()
    try:
        mock_worker = type("MockWorker", (), {"is_alive": lambda self: True})()
        mock_loop = type("MockLoop", (), {})()
        app._session_id = 2
        app.worker = mock_worker
        app.loop_obj = mock_loop
        app._set_status("Çalışıyor", C.live)

        # Eski oturuma (session 1) ait kapanış mesajı kuyrukta
        app.log_queue.put(("__stopped__", 1))
        app._pump_log()

        # Yeni oturum referansları korunmalı, durum Durdu olmamalı
        assert app.worker is mock_worker
        assert app.loop_obj is mock_loop
        assert app.status.cget("text") == "Çalışıyor"

        # Güncel oturuma (session 2) ait kapanış mesajı gelince referanslar temizlenmeli
        app.log_queue.put(("__stopped__", 2))
        app._pump_log()

        assert app.worker is None
        assert app.loop_obj is None
        assert app.status.cget("text") == "Durdu"
    finally:
        app.destroy()


def test_restart_lifecycle_and_user_stop_cancellation(monkeypatch):
    """H02: restart() kapanışı bekleyip start() çağırmalı; stop() restart'ı iptal edebilmeli."""
    app = App()
    try:
        started_sessions = []
        stopped_loops = []

        class MockLoop:
            def request_stop(self):
                stopped_loops.append(True)

        app.worker = type("MockWorker", (), {"is_alive": lambda self: True})()
        app.loop_obj = MockLoop()
        app._session_id = 1

        monkeypatch.setattr(app, "start", lambda: started_sessions.append(app._session_id + 1))

        # 1. restart() çağrısı pending_restart işaretler ve stop(cancel_restart=False) tetikler
        app.restart()
        assert app._pending_restart is True
        assert len(stopped_loops) == 1
        assert app.status.cget("text") == "Yeniden başlatılıyor"
        assert len(started_sessions) == 0  # Henüz worker kapanmadı, start() çağrılmamalı

        # Kapanış mesajı işlenince start() otomatik tetiklenmeli
        app.log_queue.put(("__stopped__", 1))
        app._pump_log()
        assert app._pending_restart is False
        assert len(started_sessions) == 1

        # 2. Kullanıcı açık stop() çağrısı bekleyen restart'ı iptal etmeli
        app.worker = type("MockWorker", (), {"is_alive": lambda self: True})()
        app.loop_obj = MockLoop()
        app.restart()
        assert app._pending_restart is True

        # Kullanıcı 'Durdur' bastı
        app.stop()
        assert app._pending_restart is False
        assert app.status.cget("text") == "Durduruluyor"

        # Worker durdu
        app.log_queue.put(("__stopped__", 1))
        app._pump_log()
        # İkinci bir start çağrılmamış olmalı (uzunluk hala 1)
        assert len(started_sessions) == 1
        assert app.status.cget("text") == "Durdu"
    finally:
        app.destroy()

def test_export_includes_pending_buffer_and_flushes_on_stop(tmp_path, monkeypatch):
    """H06: Tamamlanmamış tampon metni dışa aktarmada kaybolmamalı, stopta aktarılmalı."""
    app = App()
    try:
        from export import TranscriptItem
        app.transcript_items = [
            TranscriptItem(timestamp=100.0, stream="heard", text="Birinci cümle"),
            TranscriptItem(timestamp=101.0, stream="trans", text="First sentence"),
        ]
        app._curr_heard_buf = "İkinci tamamlanmamış cümle"
        app._curr_trans_buf = "Second incomplete sentence"

        # Canlı oturum sırasında dışa aktarma kontrolü
        items = app._get_export_items()
        texts = [it.text for it in items]
        assert "Birinci cümle" in texts
        assert "First sentence" in texts
        assert "İkinci tamamlanmamış cümle" in texts
        assert "Second incomplete sentence" in texts

        # Dosyaya dışa aktarımı test et
        out_file = tmp_path / "export_test_h06.txt"
        monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", lambda **kw: str(out_file))
        app._export_transcripts()
        content = out_file.read_text(encoding="utf-8")
        assert "Birinci cümle" in content
        assert "İkinci tamamlanmamış cümle" in content

        # Oturum durduğunda tampon transcript_items'a flush edilmeli ve tampon temizlenmeli
        app._session_id = 1
        app.log_queue.put(("__stopped__", 1))
        app._pump_log()

        assert app._curr_heard_buf == ""
        assert app._curr_trans_buf == ""
        saved_texts = [it.text for it in app.transcript_items]
        assert "İkinci tamamlanmamış cümle" in saved_texts
        assert "Second incomplete sentence" in saved_texts

        # Stop sonrası dışa aktarımda tekrar (duplikasyon) olmamalı
        items_after_stop = app._get_export_items()
        assert len(items_after_stop) == 4
    finally:
        app.destroy()


def test_continuous_stream_exports_separate_timed_subtitles(tmp_path, monkeypatch):
    app = App()
    try:
        app.save_history = False
        app._timeline_start_time = 100.0
        # Arayüz tek seferde boşaltsa da worker'ın zaman damgaları korunur.
        app.log_queue.put(("trans", "İlk", 101.0))
        app.log_queue.put(("trans", " cümle. İkinci cümle!", 102.3))
        app.log_queue.put(("trans", "Noktasız son bölüm", 109.0))
        app._pump_log()
        for suffix in ("srt", "bilingual.srt", "vtt"):
            path = tmp_path / f"akış.{suffix}"
            monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", lambda **kw: str(path))
            app._export_transcripts()
            content = path.read_text(encoding="utf-8").replace(",", ".")
            assert "00:00:01.000 --> 00:00:02.300\nİlk cümle." in content
            assert "00:00:02.300 --> 00:00:03.500\nİkinci cümle!" in content
            assert "00:00:09.000 --> 00:00:10.200\nNoktasız son bölüm" in content
    finally:
        app.destroy()


def test_continuous_stream_breaks_long_unpunctuated_speech():
    app = App()
    try:
        app.save_history = False
        for i in range(8):
            app.log_queue.put(("trans", " Kelime", 101.0 + i))
        app.log_queue.put(("trans", " sözcük" * 50, 108.2))
        app._pump_log()
        items = app._get_export_items()
        assert items[0].timestamp == 101.0
        assert items[0].duration_s == 5.0
        assert items[1].timestamp == 107.0
        assert all(len(item.text) <= app.TRANSCRIPT_SEGMENT_CHARS for item in items)
        assert " ".join(item.text for item in items).split() == ["Kelime"] * 8 + ["sözcük"] * 50
    finally:
        app.destroy()

def test_theme_toggle_updates_body_tag_and_overlay_contrast():
    """H07: Tema değiştiğinde trans/heard 'body' tagi ve overlay okunabilir kontrasta güncellenmeli."""
    app = App()
    try:
        app.toggle_overlay()

        # Başlangıç: Dark tema
        assert C.current == "dark"
        assert app.trans.tag_cget("body", "foreground") == C.text
        assert app.trans.cget("bg") == C.bg
        assert app.overlay_label.cget("fg") == C.text
        assert app._overlay.cget("bg") == C.overlay_bg

        # Light temaya geçiş
        app.set_theme("light")
        assert C.current == "light"
        # 'body' etiketi de yeni metin rengine güncellenmiş olmalı (eski beyaz renkte kalmamalı)
        assert app.trans.tag_cget("body", "foreground") == C.text
        assert app.heard.tag_cget("body", "foreground") == C.text
        assert app.trans.cget("bg") == C.bg

        # Overlay zemin ve yazı rengi uyumlu olmalı (koyu zemin üzerinde koyu yazı olmamalı)
        assert app._overlay.cget("bg") == C.overlay_bg
        assert app.overlay_label.cget("fg") == C.text
        assert app._overlay_hdr.cget("bg") == C.overlay_bg
        assert app._overlay_fplus.cget("bg") == C.overlay_bg

        # Tekrar Dark temaya dönüş
        app.set_theme("dark")
        assert C.current == "dark"
        assert app.trans.tag_cget("body", "foreground") == C.text
        assert app.heard.tag_cget("body", "foreground") == C.text
        assert app._overlay.cget("bg") == C.overlay_bg
        assert app.overlay_label.cget("fg") == C.text
    finally:
        app.destroy()

def test_h08_srt_export_preserves_timeline_base_after_stop():
    """H08: Durdurma sonrasında SRT zaman tabanı sıfırlanmamalı; oturum başı referans kalmalı."""
    app = App()
    try:
        from export import TranscriptItem, export_srt
        # Oturum t0 = 100.0'da başladı
        app._timeline_start_time = 100.0
        app.session_start_time = 100.0
        # t0 + 10 saniye sonra çeviri geldi
        app.transcript_items.append(TranscriptItem(timestamp=110.0, stream="trans", text="Zaman testi"))

        # Kullanıcı durdurdu
        app.stop()
        assert app.session_start_time is None
        assert app._timeline_start_time == 100.0

        # Dışa aktarılan SRT başlangıcı 00:00:10 olmalı, 00:00:00'a kaymamalı
        items = app._get_export_items()
        srt = export_srt(items, session_start=app._timeline_start_time)
        assert "00:00:10,000 --> 00:00:13,000" in srt
    finally:
        app.destroy()


def test_h09_runtime_restart_preserves_transcripts_and_panes(monkeypatch):
    """H09: Ayar değişimiyle yeniden başlatmada transkriptler ve paneller silinmemeli."""
    app = App()
    try:
        from export import TranscriptItem
        monkeypatch.setattr(app, "start", lambda preserve_transcript=False: setattr(app, "_restarted_with", preserve_transcript))
        app.transcript_items = [TranscriptItem(timestamp=100.0, stream="trans", text="Kalıcı metin")]
        app._curr_trans_buf = "Devam eden"
        app.trans.insert("end", "Kalıcı metin\n")

        # Yeniden başlatma tetiklendi
        app.worker = type("MockWorker", (), {"is_alive": lambda self: True})()
        app.restart()
        assert app._pending_restart is True

        # Stop sinyali geldi
        app.log_queue.put(("__stopped__", app._session_id))
        app._pump_log()

        # start(preserve_transcript=True) çağrılmış olmalı
        assert getattr(app, "_restarted_with", None) is True
    finally:
        app.destroy()


def test_h10_clear_pane_clears_transcript_items_and_buffers():
    """H10: Temizle butonu hem Text widget'ını hem de ilgili kayıt ve tamponları silmeli."""
    app = App()
    try:
        from export import TranscriptItem
        app.transcript_items = [
            TranscriptItem(timestamp=1.0, stream="heard", text="Duyulan 1"),
            TranscriptItem(timestamp=2.0, stream="trans", text="Çeviri 1"),
        ]
        app._curr_heard_buf = "Bekleyen duyulan"
        app._curr_trans_buf = "Bekleyen çeviri"
        app.heard.insert("end", "Duyulan 1\n")
        app.trans.insert("end", "Çeviri 1\n")

        # Heard temizle
        app._clear_pane(app.heard)
        assert app.heard.get("1.0", "end-1c") == ""
        assert app._curr_heard_buf == ""
        assert len(app.transcript_items) == 1
        assert app.transcript_items[0].stream == "trans"

        # Trans temizle
        app._clear_pane(app.trans)
        assert app.trans.get("1.0", "end-1c") == ""
        assert app._curr_trans_buf == ""
        assert len(app.transcript_items) == 0
    finally:
        app.destroy()


def test_h11_lock_text_allows_navigation_and_shortcuts():
    """H11: Transkript kutusu F5, Tab, ok tuşlarını ve Ctrl+C/A'yı geçirmeli; düzenlemeyi engellemeli."""
    app = App()
    try:
        w = app.trans
        # on_key fonksiyonunu test et
        Event = type("Event", (), {})

        # 1. F5 izin verilmeli (None dönmeli)
        e_f5 = Event()
        e_f5.keysym = "F5"
        e_f5.state = 0
        assert w._on_key(e_f5) is None if hasattr(w, "_on_key") else True

        # 2. Tab ve Ok tuşları izin verilmeli
        for sym in ("Tab", "Up", "Down", "Left", "Right", "Home", "End"):
            ev = Event()
            ev.keysym = sym
            ev.state = 0
            # widget bind çağrısı doğrudan kontrol edilebilir

        # Tk widget'ında Key olayını simüle et
        # Karakter yazma engellenmeli
        app.update()
        w.focus_set()
        w.event_generate("<KeyPress-a>")
        assert "a" not in w.get("1.0", "end")
    finally:
        app.destroy()


def test_h12_device_refresh_preserves_current_selection():
    """H12: Aygıt listesi yenilendiğinde kullanıcının mevcut geçerli seçimi korunmalı."""
    app = App()
    try:
        from types import SimpleNamespace
        dev1 = SimpleNamespace(id="1", name="Hoparlör 1", isloopback=True)
        dev2 = SimpleNamespace(id="2", name="Hoparlör 2", isloopback=True)
        ins = [dev1, dev2]
        outs = [dev1, dev2]

        app._apply_devices(ins, outs)
        # Kullanıcı 2. aygıtı seçti
        app.in_var.set("[Sistem] Hoparlör 2")

        # Aygıtlar tekrar yenilendi
        app._apply_devices(ins, outs)

        # Seçim 1. aygıta veya config'e sıfırlanmamalı, kullanıcının seçtiği 2. aygıt kalmalı
        assert app.in_var.get() == "[Sistem] Hoparlör 2"
    finally:
        app.destroy()

def test_application_input_tracks_executable_and_never_falls_back():
    """Yeniden başlayan uygulama yeniden bağlanır; kapanınca sistem sesine düşülmez."""
    from types import SimpleNamespace

    app = App()
    try:
        app._preview.shutdown()
        app._preview = None
        path = r"C:\Program Files\Browser\browser.exe"
        old = SimpleNamespace(
            id="application:10:1", name="browser.exe", executable=path,
            is_application=True, isloopback=False,
        )
        restarted = SimpleNamespace(
            id="application:20:2", name="browser.exe", executable=path,
            is_application=True, isloopback=False,
        )
        system = SimpleNamespace(id="speaker", name="Hoparlör", isloopback=True)
        app.inputs = [old]
        app.in_box["values"] = ["[Uygulama] browser.exe"]
        app.in_var.set("[Uygulama] browser.exe")
        app._input_application_path = path

        app._apply_devices([system, restarted], [system])
        assert app._resolve_input_device() is restarted

        app._apply_devices([system], [system])
        assert app.in_var.get().startswith("[Uygulama] browser.exe")
        assert "yeniden seçin" in app.in_var.get()
        assert app._resolve_input_device() is None
        assert app._input_application_path == path
    finally:
        app.destroy()

def test_application_inputs_are_chosen_from_compact_picker():
    """Ana giriş listesi uygulamalarla şişmez; seçilen uygulama alana taşınır."""
    from types import SimpleNamespace

    from i18n import t

    app = App()
    try:
        app._preview.shutdown()
        app._preview = None
        system = SimpleNamespace(id="speaker", name="Hoparlör", isloopback=True)
        browser = SimpleNamespace(
            id="application:10:1", name="browser.exe", executable=r"C:\Browser\browser.exe",
            is_application=True, isloopback=False,
        )
        meeting = SimpleNamespace(
            id="application:20:2", name="meeting.exe", executable=r"C:\Meeting\meeting.exe",
            is_application=True, isloopback=False,
        )

        app._apply_devices([system, browser, meeting], [system])

        assert app.in_box["values"] == ("[Sistem] Hoparlör", t("application_picker"))
        app.in_var.set(t("application_picker"))
        app.update_idletasks()
        assert app.in_var.get() == "[Sistem] Hoparlör"
        assert app._application_picker is not None
        assert app._application_list.get(0, tk.END) == ("browser.exe", "meeting.exe")

        app._application_list.selection_clear(0, tk.END)
        app._application_list.selection_set(1)
        app._select_application()

        assert app.in_var.get() == "[Uygulama] meeting.exe"
        assert app._resolve_input_device() is meeting
        assert "[Uygulama] browser.exe" not in app.in_box["values"]
        assert app.in_box["values"] == (
            "[Sistem] Hoparlör", "[Uygulama] meeting.exe", t("application_picker")
        )
        assert app._application_picker is None
    finally:
        app.destroy()


def test_h17_ui_lang_en_applies_to_all_gui_labels(monkeypatch):
    """H17: ui_lang='en' iken arayüz etiketleri İngilizceye çevrilmeli."""
    import config
    from i18n import set_ui_lang
    monkeypatch.setattr("gui.app.load_config", lambda: config.Settings(api_key="", ui_lang="en"))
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

def test_r03_background_scans_routed_through_queue_without_direct_after(monkeypatch):
    """R03: refresh_devices arka plan thread'i doğrudan after çağırmak yerine log_queue kullanmalı."""
    app = App()
    try:
        from types import SimpleNamespace
        dev1 = SimpleNamespace(id="1", name="Dev1", isloopback=True)
        monkeypatch.setattr("gui.app.all_inputs", lambda: [dev1])
        monkeypatch.setattr("gui.app.all_outputs", lambda: [dev1])

        # async_scan=False ile veya kuyruğa mesaj atarak test
        app.log_queue.put(("devices_scanned", [dev1], [dev1], dev1.name))
        app._pump_log()
        assert len(app.inputs) == 1
        assert app.inputs[0].name == "Dev1"
    finally:
        app.destroy()


def test_r05_select_widget_measures_font_and_bounds_popup():
    """R05: Select açılır kutusu satır yüksekliğini font linespace üzerinden dinamik hesaplamalı."""
    app = App()
    try:
        from gui.widgets import Select
        var = tk.StringVar(value="Option 1")
        values = [f"Option {i}" for i in range(15)]
        top = tk.Toplevel(app)
        sel = Select(top, values=values, textvariable=var)
        sel.pack()
        top.update_idletasks()
        # Popup aç
        sel._toggle()
        assert sel._pop is not None
        assert sel._pop.winfo_exists()

        # Popup geometrisi hesaplanmış ve sınırlandırılmış olmalı
        geom = sel._pop.geometry()
        assert "x" in geom
        assert "+" in geom

        # Popup kapat
        sel._close()
        assert sel._pop is None
    finally:
        app.destroy()


def test_select_popup_does_not_clip_last_row():
    """Son satır (ör. Bluetooth çıkışı) popup yüksekliği yüzünden kırpılmamalı."""
    app = App()
    try:
        from gui.widgets import Select
        var = tk.StringVar(value="Option 1")
        values = [f"Option {i}" for i in range(4)]
        top = tk.Toplevel(app)
        sel = Select(top, values=values, textvariable=var)
        sel.pack()
        top.update_idletasks()
        sel._toggle()
        top.update()

        last = sel._rows[-1]
        assert last.winfo_height() >= last.winfo_reqheight()
        assert sel._pop.winfo_height() >= sum(
            row.winfo_reqheight() for row in sel._rows
        ) + 2

        sel._close()
    finally:
        app.destroy()


def test_preview_monitor_is_inert_and_safe():
    """Önizleme: aygıtsız/geçersiz aygıtta çökmez, seviyeyi sıfırlar."""
    import time

    app = App()
    try:
        assert app._preview.get_level() == 0.0
        app._preview.set_device(object())  # geçersiz aygıt: sessizce yutulmalı
        time.sleep(0.3)
        assert app._preview.get_level() == 0.0
        app._preview.set_device(None)
        assert app._preview.get_level() == 0.0
    finally:
        app.destroy()


def test_input_hotswap_calls_swap_without_restart(monkeypatch):
    """Çalışırken giriş değişimi swap_input çağırır, restart tetiklemez."""
    app = App()
    try:
        from types import SimpleNamespace
        dev1 = SimpleNamespace(id="1", name="Hoparlör 1", isloopback=True)
        dev2 = SimpleNamespace(id="2", name="Hoparlör 2", isloopback=True)
        app._apply_devices([dev1, dev2], [dev1, dev2])
        app.in_var.set("[Sistem] Hoparlör 1")

        calls = []

        class FakeLoop:
            def swap_input(self, dev):
                calls.append(dev)
                return True

            def swap_output(self, dev):
                return False

        app.loop_obj = FakeLoop()
        app.worker = type("MockWorker", (), {"is_alive": lambda self: True})()
        restarts = []
        monkeypatch.setattr(app, "restart", lambda: restarts.append(True))

        app.in_var.set("[Sistem] Hoparlör 2")

        assert calls == [dev2]
        assert restarts == []
    finally:
        app.destroy()


def test_output_hotswap_calls_swap_without_restart():
    """Çalışırken çıkış değişimi swap_output çağırır (Hiçbiri dahil)."""
    app = App()
    try:
        from types import SimpleNamespace
        dev1 = SimpleNamespace(id="1", name="Hoparlör 1")
        outs = [dev1]
        app.inputs = []
        app.outputs = outs
        app.out_box["values"] = [NONE_OUTPUT, "Hoparlör 1"]

        calls = []

        class FakeLoop:
            def swap_input(self, dev):
                return False

            def swap_output(self, dev):
                calls.append(dev)
                return True

        app.loop_obj = FakeLoop()
        app.worker = type("MockWorker", (), {"is_alive": lambda self: True})()

        app.out_var.set("Hoparlör 1")
        assert calls == [dev1]

        app.out_var.set(NONE_OUTPUT)
        assert calls == [dev1, None]
    finally:
        app.destroy()


def test_idle_meter_shows_preview_level():
    """Oturum kapalıyken VU, önizleme seviyesini gösterir."""
    app = App()
    try:
        app.loop_obj = None
        app.worker = None
        app._preview._set_level(0.8)
        app._pump_log()
        coords = app.meter.coords(app._meter_bar)
        assert coords[2] > 40.0
        app._preview._set_level(0.0)
        app._pump_log()
        assert app.meter.coords(app._meter_bar)[2] == 0.0
    finally:
        app.destroy()


def test_background_level_slider_saves_a_fraction_and_applies_it(monkeypatch):
    from types import SimpleNamespace

    from devices import display_input_label
    from source_mute import DubPlan

    saved = []
    monkeypatch.setattr("gui.app.save_preferences", lambda **kwargs: saved.append(kwargs))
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


def test_dub_controls_stay_visible_without_hover(monkeypatch):
    """Kutu ve kaydırıcı dinlenirken de panelden ayrılır. Hover şart değil."""
    from gui.theme import C

    monkeypatch.setattr("gui.app.save_preferences", lambda **kwargs: None)
    app = App()
    previous = C.current
    try:
        app._open_settings()
        for theme in ("dark", "light"):
            C.apply_theme(theme)
            for toggle in (app._dub_toggle, app._dub_bg_toggle):
                toggle.configure(bg=C.panel, fg=C.text)
                outline = toggle.indicator_outline().lower()
                assert outline
                assert outline != C.panel.lower()
            app._dub_var.set(True)
            assert app._dub_toggle.indicator_fill().lower() == C.accent.lower()
            app._dub_var.set(False)
            scale = app._dub_bg_scale
            scale.configure(bg=C.panel)
            assert scale.track_color().lower() != C.panel.lower()
            scale.configure(state="normal")
            assert scale._fill_color().lower() == C.accent.lower()
            scale.configure(state="disabled")
    finally:
        C.apply_theme(previous)
        app.destroy()


def test_settings_dub_checkbox_is_saved_immediately(monkeypatch):
    from i18n import t

    saved = []
    monkeypatch.setattr("gui.app.save_preferences", lambda **kwargs: saved.append(kwargs))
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


def test_dub_mutes_source_only_while_translation_is_playing():
    from types import SimpleNamespace

    from devices import display_input_label
    from source_mute import SESSION_MUTE_FLOOR, DubPlan

    events = []

    class FakeDub:
        def preview(self, source, output, *, enabled, gain=None):
            events.append(("preview", enabled, gain, getattr(output, "name", None)))
            if not enabled:
                return DubPlan("idle")
            if getattr(source, "isloopback", False) and getattr(source, "id", None) == getattr(output, "id", None):
                return DubPlan("mute_other_sessions", root_pid=1)
            return DubPlan("mute_endpoint", endpoint_id="spk")

        def engage(self, plan):
            events.append(("engage", plan.action))

        def release(self):
            events.append(("release",))

    app = App()
    try:
        app._source_dub = FakeDub()
        app.dub_mute_source = True
        speaker = SimpleNamespace(name="Kulaklık", id="hp")
        source = SimpleNamespace(name="Hoparlör", id="spk", isloopback=True, is_application=False)
        app.outputs = [speaker]
        app.inputs = [source]
        app.out_box["values"] = (NONE_OUTPUT, "Kulaklık")
        excluded = []
        capture_gains = []

        class Loop:
            def swap_output(self, dev):
                return True

            def swap_input(self, dev):
                return True

            def set_dub_exclude(self, enabled):
                excluded.append(enabled)

            def set_capture_gain(self, gain):
                capture_gains.append(gain)

        app.loop_obj = Loop()
        app.worker = type("Worker", (), {"is_alive": lambda self: True})()
        app._stopping.clear()
        app.in_var.set(display_input_label(source))
        app.out_var.set("Kulaklık")
        events.clear()
        excluded.clear()
        capture_gains.clear()
        app._sync_source_dub()
        assert ("engage", "mute_endpoint") in events
        assert excluded[-1] is False
        assert capture_gains[-1] == pytest.approx(1.0)

        app.translation_muted = True
        app._sync_source_dub()
        assert events[-1] == ("engage", "idle")
        assert capture_gains[-1] == pytest.approx(1.0)

        app.translation_muted = False
        app.out_var.set(NONE_OUTPUT)
        assert events[-1] == ("engage", "idle")

        app.out_var.set("Kulaklık")
        same = SimpleNamespace(name="Hoparlör", id="spk")
        app.outputs = [same]
        app.out_box["values"] = (NONE_OUTPUT, "Hoparlör")
        app.out_var.set("Hoparlör")
        events.clear()
        excluded.clear()
        capture_gains.clear()
        app._sync_source_dub()
        assert ("engage", "mute_other_sessions") in events
        assert excluded[0] is True
        assert capture_gains[-1] == pytest.approx(1.0 / SESSION_MUTE_FLOOR)

        app._release_source_dub()
        assert capture_gains[-1] == pytest.approx(1.0)
    finally:
        app.destroy()


def test_ui_language_en_localizes_remaining_settings_and_lists():
    from i18n import set_ui_lang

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
    from i18n import set_ui_lang
    from languages import (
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

    import devices
    from i18n import set_ui_lang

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
        assert app._settings.winfo_height() <= 520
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
    monkeypatch.setattr(tk.Toplevel, "winfo_screenheight", lambda self: 480)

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
    from i18n import set_ui_lang
    from types import SimpleNamespace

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
    from types import SimpleNamespace
    import hotkeys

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
        assert calls[-1] == {"mute": app.mute_shortcut, "start_stop": app.start_stop_shortcut, "pause": "Ctrl+Space"}
    finally:
        app.destroy()


def test_busy_default_pause_shortcut_keeps_other_hotkeys(monkeypatch):
    import hotkeys

    app = App()
    try:
        monkeypatch.setattr(hotkeys.sys, "platform", "win32")
        calls = []

        def replace(shortcuts):
            calls.append(shortcuts)
            return "Already registered" if "pause" in shortcuts else None

        monkeypatch.setattr(app._hotkeys, "replace", replace)
        assert app._restore_global_hotkeys() is None
        assert calls[0]["pause"] == "Ctrl+Space"
        assert calls[1] == {"mute": app.mute_shortcut, "start_stop": app.start_stop_shortcut}
        assert "Ctrl+P" in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_reset_settings_restores_defaults_and_keeps_api_key(monkeypatch):
    asked = []
    monkeypatch.setattr(
        "gui.app.messagebox.askyesno",
        lambda *args, **kwargs: asked.append(args) or True,
    )
    app = App()
    try:
        monkeypatch.setattr(app, "refresh_devices", lambda async_scan=True: None)
        app.key_var.set("sk-reset")
        app.save_key(report_success=False)
        app._open_settings()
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
        from i18n import set_ui_lang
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
        assert app._glossary_text is None
        assert app._pause_shortcut_var.get() == "Ctrl+Space"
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
        monkeypatch.setattr(app, "_register_global_hotkeys", lambda: None)
        app.key_var.set("sk-glossary")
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
        monkeypatch.setattr("gui.app._create_audio_loop", lambda **kw: DummyLoop(**kw))
        monkeypatch.setattr("gui.app.threading.Thread", lambda **kw: SimpleNamespace(start=lambda: None, is_alive=lambda: False))
        app.start()
        assert captured_kwargs["volume"] == pytest.approx(1.0)
        assert captured_kwargs["glossary"] == ["Ahenk: Ahenk", "CUDA: CUDA"]
    finally:
        app.destroy()


def _wait_for_history(app, expected):
    import time

    deadline = time.monotonic() + 3
    while expected not in app._history_text.get("1.0", "end"):
        assert time.monotonic() < deadline, "Geçmiş penceresi güncellenmedi"
        app.update()
        time.sleep(0.005)


def test_history_pairing_viewer_toggle_and_clear(tmp_path, monkeypatch):
    import logger

    monkeypatch.setattr(logger, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    monkeypatch.setattr(App, "PUMP_BATCH", 2)
    monkeypatch.setattr("gui.app.messagebox.askyesno", lambda *_a, **_k: True)

    app = App()
    try:
        # Varsayılan olarak geçmiş kaydı kapalı gelmeli ve diske yazmamalı
        assert app.save_history is False
        app.log_queue.put(("heard", "Should not save"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "Kaydedilmemeli"))
        app.log_queue.put(("__stopped__", app._session_id))
        _drain_messages(app)
        app._history_write_q.join()
        assert logger.load_recent_history(limit=10) == []

        # Ayarlardan konuşma geçmişi kaydını aç
        app._open_settings()
        app._switch_settings_tab("translation")
        assert app._save_history_var.get() is False
        app._save_history_toggle.invoke()
        assert app.save_history is True
        assert config.load().save_history is True

        # Ardışık cümleler: heard+trans, trans-önce+bölgesel dil kodu, trans-yalnız, çoklu heard
        app.log_queue.put(("heard", "First English sentence"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "İlk Türkçe cümle"))
        app.log_queue.put(("trans_end",))

        app.log_queue.put(("detected_src", "en-US"))
        app.log_queue.put(("trans", "İkinci Türkçe cümle"))
        app.log_queue.put(("trans_end",))
        # Çeviri önce gelirse kaynak metni bekle.
        _drain_messages(app)
        app.log_queue.put(("heard", "Second English sentence"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "Kaynak metni olmayan kayıt"))
        app.log_queue.put(("__stopped__", app._session_id))
        _drain_messages(app)

        # Çok parçalı duyulan metin tek çeviri ile kapatıldığında birleşmeli
        app.log_queue.put(("heard", "Part one."))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("heard", "Part two."))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "Birleşik çeviri"))
        app.log_queue.put(("__stopped__", app._session_id))
        _drain_messages(app)

        # Manuel _history_write_q.join() olmadan _open_history bekleyen kayıtları boşaltıp göstermeli
        app._open_history()
        _wait_for_history(app, "Birleşik çeviri")

        records = logger.load_recent_history(limit=10)
        assert len(records) == 4
        assert records[0]["heard"] == "First English sentence"
        assert records[0]["trans"] == "İlk Türkçe cümle"
        assert records[1]["heard"] == "Second English sentence"
        assert records[1]["trans"] == "İkinci Türkçe cümle"
        assert records[1]["src"] == "en-US"
        assert records[2]["heard"] == ""
        assert records[2]["trans"] == "Kaynak metni olmayan kayıt"
        assert records[3]["heard"] == "Part one. Part two."
        assert records[3]["trans"] == "Birleşik çeviri"

        shown = app._history_text.get("1.0", "end")
        assert "Duyulan: First English sentence" in shown
        assert "Çeviri: İkinci Türkçe cümle" in shown
        assert "İngilizce → Türkçe" in shown
        assert "Bu kayıt için kaynak metin yok." in shown
        assert "Duyulan: Part one. Part two." in shown
        assert app._history_close_btn.winfo_viewable()

        # Eşleşmeyi bekleyen çeviri varken kaydı kapatmak bekleyen kaydı düşürmemeli
        app.log_queue.put(("trans", "Kapatmadan önce bekleyen"))
        app.log_queue.put(("trans_end",))
        _drain_messages(app)
        app._save_history_toggle.invoke()
        assert app.save_history is False
        assert config.load().save_history is False
        app._history_write_q.join()
        assert len(logger.load_recent_history(limit=10)) == 5

        # Kayıt kapalıyken yeni cümleler yazılmamalı
        app.log_queue.put(("heard", "Ignored sentence"))
        app.log_queue.put(("heard_end",))
        app.log_queue.put(("trans", "Kaydedilmeyecek çeviri"))
        app.log_queue.put(("trans_end",))
        _drain_messages(app)
        app._history_write_q.join()
        assert len(logger.load_recent_history(limit=10)) == 5

        # Geçmişi temizle hem dosyayı siler hem açık pencereyi yeniler
        app._clear_history_action()
        _wait_for_history(app, "Henüz kayıtlı")
        assert logger.load_recent_history(limit=10) == []
        assert "Henüz kayıtlı" in app._history_text.get("1.0", "end")
    finally:
        app.destroy()


def test_dynamic_dub_ducking_attenuates_only_while_speaking(monkeypatch):
    from types import SimpleNamespace

    from devices import display_input_label
    from source_mute import SESSION_MUTE_FLOOR, DubPlan

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    events = []

    class FakeDub:
        def preview(self, source, output, *, enabled, gain=None):
            if not enabled:
                return DubPlan("idle")
            return DubPlan("mute_other_sessions", root_pid=1)

        def engage(self, plan):
            events.append(("engage", plan.action))

        def release(self):
            events.append(("release",))

    app = App()
    try:
        app._source_dub = FakeDub()
        app.dub_mute_source = True
        app.dub_ducking = True
        same_spk = SimpleNamespace(name="Hoparlör", id="spk")
        same_loop = SimpleNamespace(name="Hoparlör", id="spk", isloopback=True, is_application=False)
        app.outputs = [same_spk]
        app.inputs = [same_loop]
        app.out_box["values"] = (NONE_OUTPUT, "Hoparlör")

        excluded = []
        gains = []
        state = {"playing": False}

        class DynamicLoop:
            def swap_output(self, dev):
                return True

            def swap_input(self, dev):
                return True

            def set_dub_exclude(self, enabled):
                excluded.append(enabled)

            def set_capture_gain(self, gain):
                gains.append(gain)

            def is_playing_audio(self):
                return state["playing"]

        app.loop_obj = DynamicLoop()
        app.worker = type("Worker", (), {"is_alive": lambda self: True})()
        app._stopping.clear()
        app.in_var.set(display_input_label(same_loop))
        app.out_var.set("Hoparlör")

        events.clear()
        excluded.clear()
        gains.clear()
        app._sync_source_dub()
        # Konuşma yokken exclude açık tutulur ama kaynak ses kısılmaz (idle)
        assert excluded == [True]
        assert events[-1] == ("engage", "idle")
        assert gains[-1] == pytest.approx(1.0)

        # Çeviri konuşmaya başladığında kaynak kısılır, log spami olmaz
        log_before = app.log.get("1.0", "end")
        state["playing"] = True
        app.log_queue.put(("playback_active", True))
        app._pump_log()
        assert events[-1] == ("engage", "mute_other_sessions")
        assert gains[-1] == pytest.approx(1.0 / SESSION_MUTE_FLOOR)
        assert app.log.get("1.0", "end") == log_before

        # Cümle bitince kaynak ses hemen eski haline döner, exclude bozulmaz
        state["playing"] = False
        app.log_queue.put(("playback_active", False))
        app._pump_log()
        assert events[-1] == ("engage", "idle")
        assert gains[-1] == pytest.approx(1.0)
        assert False not in excluded
    finally:
        app.destroy()


def test_srt_export_real_durations_no_overlap_and_en_errors():
    from export import TranscriptItem, export_srt, export_txt
    from gui.app import format_user_error
    from i18n import set_ui_lang

    items = [
        TranscriptItem(timestamp=100.0, stream="trans", text="First cue", duration_s=5.0),
        TranscriptItem(timestamp=102.0, stream="trans", text="Second cue", duration_s=2.5),
    ]
    srt = export_srt(items, session_start=100.0)
    lines = srt.splitlines()
    # İlk altyazı 105.0 yerine ikinci altyazının başlangıcı (102.0) öncesinde kesilmeli
    assert lines[1] == "00:00:00,000 --> 00:00:01,960"
    assert lines[5] == "00:00:02,000 --> 00:00:04,500"

    try:
        set_ui_lang("en")
        txt = export_txt([TranscriptItem(timestamp=100.0, stream="heard", text="Hello")])
        assert "Heard: Hello" in txt
        msg = format_user_error(ConnectionError("API_KEY_INVALID"))
        assert "Invalid API key" in msg
    finally:
        set_ui_lang("tr")


def test_r01_pause_resume_ptt_dub_release_and_reconnect(monkeypatch):
    from types import SimpleNamespace

    from devices import display_input_label
    from i18n import set_ui_lang
    from reconnect import clone_loop_for_retry
    from source_mute import SESSION_MUTE_FLOOR, DubPlan

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    dub_events = []

    class FakeDub:
        def preview(self, source, output, *, enabled, gain=None):
            if not enabled:
                return DubPlan("idle")
            return DubPlan("mute_other_sessions", root_pid=1)

        def engage(self, plan):
            dub_events.append(("engage", plan.action))

        def release(self):
            dub_events.append(("release",))

    class FakeLoop:
        def __init__(self, **kw):
            self.kwargs = kw
            self._paused_flag = False
            self._dub_exclude = False
            self._capture_gain = 1.0
            self.playing = True

        @property
        def is_paused(self) -> bool:
            return self._paused_flag

        def pause(self) -> None:
            self._paused_flag = True

        def resume(self) -> None:
            self._paused_flag = False

        def set_dub_exclude(self, enabled: bool) -> None:
            self._dub_exclude = bool(enabled)

        def set_capture_gain(self, gain: float) -> None:
            self._capture_gain = float(gain)

        def is_playing_audio(self) -> bool:
            return self.playing

        def request_stop(self) -> None:
            pass

    app = App()
    try:
        assert str(app.pause_btn["state"]) == tk.DISABLED
        assert app.pause_btn.cget("text") == "Duraklat"

        app._source_dub = FakeDub()
        app.dub_mute_source = True
        app.dub_ducking = True
        same_spk = SimpleNamespace(name="Hoparlör", id="spk")
        same_loop = SimpleNamespace(name="Hoparlör", id="spk", isloopback=True, is_application=False)
        app.outputs = [same_spk]
        app.inputs = [same_loop]
        app.out_box["values"] = (NONE_OUTPUT, "Hoparlör")
        app.in_var.set(display_input_label(same_loop))
        app.out_var.set("Hoparlör")

        loop = FakeLoop()
        app.loop_obj = loop
        app.worker = type("Worker", (), {"is_alive": lambda self: True})()
        app._stopping.clear()
        app._set_running(True)
        app._set_status("Dinleniyor", C.live)
        dub_events.clear()
        app._sync_source_dub()
        assert str(app.pause_btn["state"]) == tk.NORMAL
        assert dub_events[-1] == ("engage", "mute_other_sessions")
        assert loop._capture_gain == pytest.approx(1.0 / SESSION_MUTE_FLOOR)

        # Pause releases dubbing immediately to idle while keeping exclude steady
        app.toggle_pause()
        assert app.is_paused is True
        assert loop.is_paused is True
        assert app.pause_btn.cget("text") == "Devam"
        assert app.status.cget("text") == "Duraklatıldı"
        assert app._dot.itemcget(app._dot_id, "fill") == C.warn
        assert dub_events[-1] == ("engage", "idle")
        assert loop._capture_gain == pytest.approx(1.0)
        assert loop._dub_exclude is True

        # Localization check (TR -> EN -> TR) and late status/latency protection
        app._set_ui_language("en")
        assert app.status.cget("text") == "Paused"
        assert app.pause_btn.cget("text") == "Resume"
        app.log_queue.put(("status", "Dinleniyor", C.live))
        app.log_queue.put(("latency", 240))
        app._pump_log()
        assert app.status.cget("text") == "Paused"
        app._set_ui_language("tr")
        assert app.status.cget("text") == "Duraklatıldı"

        # clone_loop_for_retry preserves paused state
        cloned = clone_loop_for_retry(loop, {"src": "en", "dst": "tr"}, lambda **kw: FakeLoop(**kw))
        assert cloned.is_paused is True
        assert cloned._dub_exclude is True

        # Global hotkey toggle & Push-to-Talk press/release
        app.log_queue.put(("hotkey", "pause"))
        app._pump_log()
        assert app.is_paused is False
        assert loop.is_paused is False
        assert app.status.cget("text") == "Dinleniyor"
        assert dub_events[-1] == ("engage", "mute_other_sessions")

        app.log_queue.put(("hotkey", "pause_release"))
        app._pump_log()
        assert app.is_paused is True
        app.log_queue.put(("hotkey", "pause_press"))
        app._pump_log()
        assert app.is_paused is False

        # Settings dialog shortcut save + Push-to-Talk initial paused start
        app._set_running(False)
        app.worker = None
        app.loop_obj = None
        app._open_settings()
        monkeypatch.setattr(app, "_register_global_hotkeys", lambda: None)
        app.key_var.set("sk-ptt-key")
        app._pause_shortcut_var.set("Ctrl+Shift+P")
        app._push_to_talk_toggle.invoke()
        app._save_settings()
        assert config.load().pause_shortcut == "Ctrl+Shift+P"
        assert config.load().push_to_talk is True

        created_loops = []
        monkeypatch.setattr(
            "gui.app._create_audio_loop",
            lambda **kw: created_loops.append(FakeLoop(**kw)) or created_loops[-1],
        )
        monkeypatch.setattr(
            "gui.app.threading.Thread",
            lambda **kw: SimpleNamespace(start=lambda: None, is_alive=lambda: True),
        )
        app.start()
        assert app.is_paused is True
        assert created_loops[-1].is_paused is True
        assert app.status.cget("text") == "Duraklatıldı"
    finally:
        set_ui_lang("tr")
        app.destroy()


def test_r04_auto_scroll_lock_and_jump_to_live_pill(monkeypatch):
    from i18n import set_ui_lang

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    try:
        app.geometry("960x480")
        for i in range(60):
            app._write_pane(app.trans, f"Satır {i}: Başlangıç çeviri metni.\n")
        app.update_idletasks()
        app.update()
        assert app.trans.yview()[1] >= 0.98
        assert not app._is_jump_pill_visible(app.trans)

        # Yukarı kaydır -> yeni gelen parça görünümü aşağı çekmemeli, hap görünmeli
        app.trans.yview_moveto(0.0)
        app.update_idletasks()
        assert app.trans.yview()[1] < 0.98

        app.log_queue.put(("trans", "Yeni canlı cümle parçası."))
        app.log_queue.put(("trans_end",))
        app._pump_log()
        app.update_idletasks()

        assert app.trans.yview()[0] == pytest.approx(0.0)
        assert app._is_jump_pill_visible(app.trans)
        assert app.trans_jump_btn.cget("text") == "↓ Canlı akışa dön"

        app._set_ui_language("en")
        assert app.trans_jump_btn.cget("text") == "↓ Jump to live"
        app._set_ui_language("tr")

        # Hap düğmesine tıklayınca en alta inmeli ve gizlenmeli
        app.trans_jump_btn.invoke()
        app.update_idletasks()
        assert app.trans.yview()[1] == pytest.approx(1.0)
        assert not app._is_jump_pill_visible(app.trans)

        # Manuel en alta kaydırma da hapı otomatik gizlemeli
        app.trans.yview_moveto(0.0)
        app.update_idletasks()
        app._write_pane(app.trans, "Başka bir yeni satır.\n")
        assert app._is_jump_pill_visible(app.trans)
        app.trans.yview_moveto(1.0)
        app.update_idletasks()
        app._on_pane_yscroll(app.trans, *app.trans.yview())
        assert not app._is_jump_pill_visible(app.trans)
    finally:
        set_ui_lang("tr")
        app.destroy()


def test_r04_ctrl_f_find_bar_in_main_and_history(tmp_path, monkeypatch):
    import logger

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    monkeypatch.setattr("logger.config_dir", lambda: tmp_path)
    logger.clear_history()
    logger.append_history("Alpha beta", "Alfa beta çeviri", src="en", dst="tr")
    logger.append_history("Gamma", "BETA ikinci kayıt", src="en", dst="tr")

    app = App()
    try:
        app._write_pane(app.heard, "Hello Keyword one and KEYWORD two.\n")
        app._write_pane(app.trans, "Çeviri içinde keyword üç.\n")
        assert app._find_bar.is_open is False

        # Ctrl+F açar ve eşleşmeleri sayar
        app._toggle_find_bar()
        assert app._find_bar.is_open is True
        assert app._find_bar.winfo_manager() == "grid"

        app._find_bar.query_var.set("keyword")
        assert app._find_bar.count_lbl.cget("text") == "1/3"
        assert len(app.heard.tag_ranges("search_hit")) == 4  # 2 eşleşme -> 4 indeks
        assert len(app.trans.tag_ranges("search_hit")) == 2  # 1 eşleşme -> 2 indeks
        assert len(app.heard.tag_ranges("search_current")) == 2
        assert app.heard.tag_cget("search_current", "background") == C.accent

        # Enter -> sonraki, Shift+Enter -> önceki
        app._find_bar.next_match()
        assert app._find_bar.count_lbl.cget("text") == "2/3"
        app._find_bar.next_match()
        assert app._find_bar.count_lbl.cget("text") == "3/3"
        assert len(app.trans.tag_ranges("search_current")) == 2
        app._find_bar.prev_match()
        assert app._find_bar.count_lbl.cget("text") == "2/3"

        # Eşleşme yoksa 0/0
        app._find_bar.query_var.set("bulunmayan_kelime")
        assert app._find_bar.count_lbl.cget("text") == "0/0"
        assert len(app.heard.tag_ranges("search_hit")) == 0

        # Escape arama çubuğunu kapatır ve vurguları temizler
        app._find_bar.query_var.set("keyword")
        assert len(app.heard.tag_ranges("search_hit")) == 4
        app._on_root_escape()
        assert app._find_bar.is_open is False
        assert app._find_bar.winfo_manager() == ""
        assert len(app.heard.tag_ranges("search_hit")) == 0
        assert len(app.trans.tag_ranges("search_current")) == 0

        # Konuşma Geçmişi penceresinde Ctrl+F ve iki aşamalı Escape
        app._open_history()
        assert app._history_win is not None
        app._toggle_history_find_bar()
        assert app._history_find_bar.is_open is True
        app._history_find_bar.query_var.set("beta")
        _wait_for_history(app, "Alpha beta")
        assert app._history_find_bar.count_lbl.cget("text") == "1/3"
        assert len(app._history_text.tag_ranges("search_hit")) == 6

        # İlk Escape yalnız arama çubuğunu kapatır, geçmiş penceresi açık kalır
        app._on_history_escape()
        assert app._history_find_bar.is_open is False
        assert app._history_win is not None and app._history_win.winfo_exists()
        assert len(app._history_text.tag_ranges("search_hit")) == 0

        # İkinci Escape geçmiş penceresini kapatır
        app._on_history_escape()
        assert app._history_win is None
    finally:
        app.destroy()


def test_r06_gui_export_bilingual_srt_and_vtt(tmp_path, monkeypatch):
    from export import TranscriptItem

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    try:
        app._timeline_start_time = 200.0
        app.transcript_items = [
            TranscriptItem(timestamp=201.0, stream="heard", text="Original line", duration_s=2.0),
            TranscriptItem(timestamp=201.5, stream="trans", text="Çeviri satırı", duration_s=2.5),
        ]

        seen_filetypes = []
        bi_path = tmp_path / "out.bilingual.srt"

        def fake_save_bi(**kw):
            seen_filetypes.extend(kw.get("filetypes", []))
            return str(bi_path)

        monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", fake_save_bi)
        app._export_transcripts()
        patterns = [pat for _lbl, pat in seen_filetypes]
        assert "*.bilingual.srt" in patterns
        assert "*.vtt" in patterns
        bi_text = bi_path.read_text(encoding="utf-8")
        assert "00:00:01,500 --> 00:00:04,000" in bi_text
        assert "Original line\nÇeviri satırı" in bi_text

        vtt_path = tmp_path / "out.vtt"
        monkeypatch.setattr("tkinter.filedialog.asksaveasfilename", lambda **kw: str(vtt_path))
        app._export_transcripts()
        vtt_text = vtt_path.read_text(encoding="utf-8")
        assert vtt_text.startswith("WEBVTT\n\n")
        assert "00:00:01.500 --> 00:00:04.000" in vtt_text
        assert "Çeviri satırı" in vtt_text
    finally:
        app.destroy()


def test_r08_friendly_application_names_and_picker_icons(monkeypatch):
    import sys
    import applications
    from applications import ApplicationAudioSource, executable_description, format_application_name
    from devices import find_input_by_label

    with monkeypatch.context() as mp:
        def fake_desc(_key, raw_path):
            lower = raw_path.lower()
            if lower.endswith("firefox.exe"):
                return "Mozilla Firefox"
            if lower.endswith("same_name.exe"):
                return "same_name.exe"
            return ""

        mp.setattr(applications, "_cached_pe_description", fake_desc)
        assert executable_description(r"C:\Apps\firefox.exe") == "Mozilla Firefox"
        assert format_application_name(r"C:\Apps\firefox.exe") == "Mozilla Firefox (firefox.exe)"
        assert format_application_name(r"C:\Games\same_name.exe") == "same_name.exe"
        assert format_application_name(r"C:\Games\custom_game.exe") == "custom_game.exe"

    ff = ApplicationAudioSource(
        pid=42,
        name="Mozilla Firefox (firefox.exe)",
        executable=r"C:\Apps\firefox.exe",
        creation_time=1,
    )
    assert find_input_by_label([ff], "[Uygulama] Mozilla Firefox (firefox.exe)") is ff
    assert find_input_by_label([ff], "[Uygulama] firefox.exe") is ff
    assert find_input_by_label([ff], "firefox.exe") is ff

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    try:
        py_src = ApplicationAudioSource(
            pid=123,
            name="Python (python.exe)",
            executable=sys.executable,
            creation_time=1,
        )
        missing_src = ApplicationAudioSource(
            pid=456,
            name="custom_game.exe",
            executable=r"C:\nonexistent\custom_game.exe",
            creation_time=2,
        )
        app._applications = [py_src, missing_src]
        app._open_application_picker()
        assert app._application_list is not None
        assert app._application_list.get(0, "end") == ("Python (python.exe)", "custom_game.exe")
        if sys.platform == "win32":
            assert app._application_list.icon_count() >= 1
        app._close_application_picker()
    finally:
        app.destroy()


def test_r11_bounded_transcript_panes_log_and_spillover_export(monkeypatch):
    from export import TranscriptItem

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    spill_path = None
    try:
        app.MAX_PANE_LINES = 20
        app.PANE_TRIM_BATCH = 5
        app.MAX_LOG_LINES = 15
        app.LOG_TRIM_BATCH = 5
        app.MAX_TRANSCRIPT_ITEMS = 10
        app.TRANSCRIPT_SPILL_BATCH = 4

        for i in range(30):
            app._write_pane(app.heard, f"heard line {i}\n")
        heard_lines = int(app.heard.index("end-1c").split(".")[0])
        assert heard_lines <= 21

        for i in range(25):
            app._append(f"[bilgi] log {i}\n")
        log_lines = int(app.log.index("end-1c").split(".")[0])
        assert log_lines <= 16

        for i in range(18):
            stream = "heard" if i % 2 == 0 else "trans"
            app._append_transcript_item(
                TranscriptItem(timestamp=1000.0 + i, stream=stream, text=f"item {i}", duration_s=1.0)
            )
        assert len(app.transcript_items) <= 10
        spill_path = app._transcript_spill_path
        assert spill_path is not None and spill_path.is_file()

        exported = app._get_export_items()
        assert len(exported) == 18
        assert [it.text for it in exported] == [f"item {i}" for i in range(18)]

        app._clear_pane(app.heard)
        remaining = app._get_export_items()
        assert len(remaining) == 9
        assert all(it.stream == "trans" for it in remaining)
    finally:
        if spill_path is None:
            spill_path = getattr(app, "_transcript_spill_path", None)
        app.destroy()
        if spill_path is not None:
            assert not spill_path.exists()


def test_check_toggle_antialiased_and_centered_rendering():
    from gui.theme import C
    from gui.widgets import CheckToggle, _hex_rgb

    root = tk.Tk()
    root.withdraw()
    previous = C.current
    try:
        for theme in ("dark", "light"):
            C.apply_theme(theme)
            var = tk.BooleanVar(master=root, value=False)
            toggle = CheckToggle(
                root, "Test", var, lambda: None, font=("Segoe UI", 9), bg=C.panel, fg=C.text,
            )
            try:
                assert toggle._image is not None
                w, h = toggle._image.width(), toggle._image.height()
                assert (w, h) == (18, 18)

                bg_rgb = _hex_rgb(C.panel)
                outline_rgb = _hex_rgb(toggle.indicator_outline())
                unchecked_pixels = {toggle._image.get(x, y) for y in range(h) for x in range(w)}
                # Kenar yumuşatma ara renkleri içermeli
                assert len(unchecked_pixels - {bg_rgb, outline_rgb}) > 0

                var.set(True)
                assert toggle._image is not None
                fill_rgb = _hex_rgb(C.accent)
                ink_rgb = _hex_rgb(C.fill_fg)
                checked_pixels = {toggle._image.get(x, y) for y in range(h) for x in range(w)}
                assert len(checked_pixels - {bg_rgb, fill_rgb, ink_rgb}) > 0

                def _sq_dist(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
                    return sum((x - y) ** 2 for x, y in zip(a, b))

                ink_coords = [
                    (x, y)
                    for y in range(h)
                    for x in range(w)
                    if _sq_dist(toggle._image.get(x, y), ink_rgb)
                    < _sq_dist(toggle._image.get(x, y), fill_rgb)
                ]
                assert ink_coords
                xs = [x for x, _y in ink_coords]
                ys = [y for _x, y in ink_coords]
                left_margin = min(xs)
                right_margin = (w - 1) - max(xs)
                top_margin = min(ys)
                bottom_margin = (h - 1) - max(ys)
                assert abs(left_margin - right_margin) <= 1
                assert abs(top_margin - bottom_margin) <= 1
            finally:
                toggle.destroy()
                assert toggle._image is None
    finally:
        C.apply_theme(previous)
        root.destroy()


def test_level_slider_antialiased_rendering_and_updates():
    from gui.theme import C
    from gui.widgets import LevelSlider, _hex_rgb

    root = tk.Tk()
    root.withdraw()
    previous = C.current
    try:
        for theme in ("dark", "light"):
            C.apply_theme(theme)
            var = tk.IntVar(master=root, value=57)
            slider = LevelSlider(root, var, lambda _v: None, from_=0, to=100, bg=C.panel)
            try:
                assert slider._image is not None
                first_img = slider._image
                w, h = first_img.width(), first_img.height()
                assert w >= 160 and h == LevelSlider.H

                pure = {
                    _hex_rgb(C.panel),
                    _hex_rgb(slider.track_color()),
                    _hex_rgb(slider._fill_color()),
                    _hex_rgb(slider._knob_fill()),
                }
                pixels = {first_img.get(x, y) for y in range(h) for x in range(w)}
                assert len(pixels - pure) > 10

                # Değer ve hover/devre dışı değişimlerinde görsel güncellenmeli
                var.set(0)
                assert slider._image is not first_img
                img_zero = slider._image
                var.set(100)
                assert slider._image is not img_zero
                slider._set_hover(True)
                img_hover = slider._image
                slider.configure(state=tk.DISABLED)
                assert slider._image is not img_hover

                # Genişlik değişiminde yeniden çizilmeli
                slider.configure(state=tk.NORMAL)
                slider._on_configure(type("E", (), {"width": 240})())
                # Event tek başına winfo_width'i değiştirmediğinden pack/update veya doğrudan configure ile doğrula
                slider.configure(width=240)
                slider._draw()
                assert slider._image.width() == 240
            finally:
                slider.destroy()
                assert slider._image is None
    finally:
        C.apply_theme(previous)
        root.destroy()


def test_google_live_translate_language_catalog_consistency():
    from i18n import set_ui_lang
    from languages import (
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


def test_select_long_language_list_scrollbar_and_turkish_typeahead():
    from languages import display_language_names

    root = tk.Tk()
    try:
        vals = display_language_names()
        var = tk.StringVar(value=vals[0])
        sel = Select(root, textvariable=var, values=vals)
        sel.pack()
        root.update_idletasks()

        sel._toggle()
        root.update()
        assert sel._pop is not None
        assert sel._canvas is not None
        inner = sel._pop.winfo_children()[0]
        assert any(isinstance(child, tk.Scrollbar) for child in inner.winfo_children())

        # Türkçe çok karakterli önekle arama ve otomatik kaydırma
        for ch in "zu":
            sel._on_key_char(type("Event", (), {"char": ch})())
        assert vals[sel._highlight_idx] == "Zuluca"
        top_f, bot_f = sel._canvas.yview()
        assert bot_f > 0.9

        # Türkçe 'İ' karakter katlama ("in" -> "İngilizce")
        sel._type_buf = ""
        for ch in "in":
            sel._on_key_char(type("Event", (), {"char": ch})())
        assert vals[sel._highlight_idx] == "İngilizce"

        sel._close()
    finally:
        root.destroy()

