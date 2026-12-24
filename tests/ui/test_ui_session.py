"""Oturum: başlatma, durdurma, yeniden bağlanma ve dublaj."""

import asyncio
import threading
import tkinter as tk

import pytest

from ahenk.audio.devices import NONE_OUTPUT
from ahenk.core import config
from ahenk.core.i18n import Status
from ahenk.gui.app import App
from ahenk.gui.theme import C
from support import drain_messages, ready_to_start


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


def test_status_dot_color_follows_status_and_theme():
    app = App()
    previous = C.current
    try:
        def dot():
            return app._dot.itemcget(app._dot_id, "fill")

        assert dot() == C.dim
        app._set_status(Status.LISTENING)
        assert dot() == C.live
        app._set_status(Status.ERROR)
        assert dot() == C.err
        app.set_theme("light" if previous == "dark" else "dark")
        assert dot() == C.err  # Tema değişince hata rengi kaybolmasın.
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
        monkeypatch.setattr("ahenk.gui.panels.session._create_audio_loop", FailingLoop)
        app._run()

        messages = []
        while not app.log_queue.empty():
            messages.append(app.log_queue.get_nowait())

        assert attempts == 2
        assert any("Yeniden bağlanılıyor (1/11)" in str(m) for m in messages)
        assert any(m == "__stopped__" or (isinstance(m, tuple) and m[0] == "__stopped__") for m in messages)
    finally:
        app.destroy()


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
        monkeypatch.setattr("ahenk.gui.panels.session._create_audio_loop", DeniedLoop)
        app._run()
        drain_messages(app)

        assert attempts == 1
        assert app.status.cget("text") == "Hata"
        assert "Live erişimi reddedildi" in app.log.get("1.0", "end")
    finally:
        app.destroy()


def test_stop_during_retry_breaks_worker(monkeypatch):
    import threading
    import time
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

        monkeypatch.setattr("ahenk.gui.panels.session._create_audio_loop", mock_loop)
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
        app.log_queue.put(("status", Status.CONNECTING))
        app.log_queue.put(("status", Status.LISTENING))
        app._pump_log()
        assert app.status.cget("text") == "Dinleniyor"
        assert app._dot.itemcget(app._dot_id, "fill") == C.live

        app.log_queue.put(("reconnecting", 1, 11, 0.0))
        app._pump_log()
        assert "Yeniden bağlanılıyor" in app.status.cget("text")
        assert app._dot.itemcget(app._dot_id, "fill") == C.warn

        app.log_queue.put(("status", Status.ERROR))
        app._pump_log()
        assert app.status.cget("text") == "Hata"
        assert app._dot.itemcget(app._dot_id, "fill") == C.err
    finally:
        app.destroy()


def test_format_user_error_mappings():
    from ahenk.core.errors import AudioDeviceError
    from ahenk.translation.reconnect import format_user_error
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

    err_sound = AudioDeviceError("Hoparlör bağlantısı koptu")
    assert "Ses aygıtı hatası" in format_user_error(err_sound)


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


def test_stale_stopped_message_does_not_clear_new_session():
    """H02: Eski oturumun __stopped__ mesajı yeni oturum referanslarını silmemeli."""
    app = App()
    try:
        mock_worker = type("MockWorker", (), {"is_alive": lambda self: True})()
        mock_loop = type("MockLoop", (), {})()
        app._session_id = 2
        app.worker = mock_worker
        app.loop_obj = mock_loop
        app._set_status(Status.LISTENING)

        # Eski oturuma (session 1) ait kapanış mesajı kuyrukta
        app.log_queue.put(("__stopped__", 1))
        app._pump_log()

        # Yeni oturum referansları korunmalı, durum Durdu olmamalı
        assert app.worker is mock_worker
        assert app.loop_obj is mock_loop
        assert app.status.cget("text") == "Dinleniyor"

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

        monkeypatch.setattr(app, "start", lambda preserve_transcript: started_sessions.append(app._session_id + 1))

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


def test_h09_runtime_restart_preserves_transcripts_and_panes(monkeypatch):
    """H09: Ayar değişimiyle yeniden başlatmada transkriptler ve paneller silinmemeli."""
    app = App()
    try:
        from ahenk.translation.export import TranscriptItem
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


def test_dub_controls_stay_visible_without_hover(monkeypatch):
    """Kutu ve kaydırıcı dinlenirken de panelden ayrılır. Hover şart değil."""
    from ahenk.gui.theme import C

    monkeypatch.setattr("ahenk.core.config.save_preferences", lambda **kwargs: None)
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


def test_dub_mutes_source_only_while_translation_is_playing():
    from types import SimpleNamespace

    from ahenk.audio.devices import display_input_label
    from ahenk.audio.source_mute import SESSION_MUTE_FLOOR, DubPlan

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
        app._dub_worker.submit = lambda job: job()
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


def test_dynamic_dub_ducking_attenuates_only_while_speaking(monkeypatch):
    from types import SimpleNamespace

    from ahenk.audio.devices import display_input_label
    from ahenk.audio.source_mute import SESSION_MUTE_FLOOR, DubPlan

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
        app._dub_worker.submit = lambda job: job()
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


def test_r01_pause_resume_ptt_dub_release_and_reconnect(monkeypatch):
    from types import SimpleNamespace

    from ahenk.audio.devices import display_input_label
    from ahenk.audio.source_mute import SESSION_MUTE_FLOOR, DubPlan
    from ahenk.core.i18n import set_ui_lang
    from ahenk.translation.reconnect import clone_loop_for_retry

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
        app._dub_worker.submit = lambda job: job()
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
        app._set_status(Status.LISTENING)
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
        app.log_queue.put(("status", Status.LISTENING))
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
        monkeypatch.setattr(app, "_register_global_hotkeys", lambda **_kw: None)
        app._key_draft_var.set("sk-ptt-key")
        app._pause_shortcut_var.set("Ctrl+Shift+P")
        app._push_to_talk_toggle.invoke()
        app._save_settings()
        assert config.load().pause_shortcut == "Ctrl+Shift+P"
        assert config.load().push_to_talk is True

        created_loops = []
        monkeypatch.setattr(
            "ahenk.gui.panels.session._create_audio_loop",
            lambda **kw: created_loops.append(FakeLoop(**kw)) or created_loops[-1],
        )
        monkeypatch.setattr(
            "threading.Thread",
            lambda **kw: SimpleNamespace(start=lambda: None, is_alive=lambda: True),
        )
        app.start()
        assert app.is_paused is True
        assert created_loops[-1].is_paused is True
        assert app.status.cget("text") == "Duraklatıldı"
    finally:
        set_ui_lang("tr")
        app.destroy()


def test_reconnect_shows_countdown_and_retries_on_click(monkeypatch):
    import time

    app = App()
    try:
        app.log_queue.put(("reconnecting", 3, 11, time.monotonic() + 7.5))
        app._pump_log()
        assert app.status.cget("text") == "Bağlantı yok · 8 sn"
        assert app.retry_btn.winfo_manager() == "pack"
        assert app.meter.winfo_manager() == ""
        app.update()
        assert app.retry_btn.winfo_width() >= app.retry_btn.winfo_reqwidth()

        app.retry_btn.invoke()
        assert app._retry_now.is_set()
        assert app.status.cget("text") == "Yeniden bağlanılıyor (3/11)"
        assert app.retry_btn.winfo_manager() == ""

        app.log_queue.put(("status", Status.LISTENING))
        app._pump_log()
        assert app._reconnect is None
        assert app.status.cget("text") == "Dinleniyor"
        assert app.meter.winfo_manager() == app.timer_lbl.winfo_manager() == "pack"
    finally:
        app.destroy()


def test_starting_right_after_stopping_ignores_the_old_sessions_end(monkeypatch):
    app = App()
    loops = []

    class Loop:
        muted = False

        def __init__(self, **_kwargs):
            self.ended = threading.Event()
            loops.append(self)

        async def run(self):
            while not self.ended.is_set():
                await asyncio.sleep(0.005)

        def request_stop(self):
            self.ended.set()

    try:
        ready_to_start(app, monkeypatch, run=True)
        app.key_var.set("key")
        monkeypatch.setattr("ahenk.gui.panels.session._create_audio_loop", Loop)
        app.start()
        app.stop()
        app.worker.join(5)
        assert not app.worker.is_alive()
        app.start()  # Eski oturumun "bitti" iletisi hâlâ kuyrukta.
        worker = app.worker
        drain_messages(app)
        assert app.worker is worker and worker.is_alive()
        assert app.loop_obj is loops[1]

        app.stop()
        worker.join(5)
        drain_messages(app)
        assert app.worker is None and app.loop_obj is None
        assert app.status.cget("text") == "Durdu"
    finally:
        for loop in loops:
            loop.ended.set()
        app.destroy()


def test_an_old_latency_figure_does_not_stay_on_screen(monkeypatch):
    app = App()
    try:
        monkeypatch.setattr(app, "_worker_alive", lambda: True)
        app.log_queue.put(("latency", 2400))
        app._pump_log()
        assert "2400" in app.status.cget("text")
        app._latency_at -= 60
        app._pump_log()
        assert app.status.cget("text") == "Dinleniyor"
    finally:
        app.destroy()
