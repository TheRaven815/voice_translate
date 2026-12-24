"""Aygıtlar, uygulama sesi ve ön dinleme."""

import os
import time
import tkinter as tk
from types import SimpleNamespace

import pytest

from ahenk.audio.devices import NONE_OUTPUT
from ahenk.core import config
from ahenk.gui.app import App
from support import (
    fake_input,
    icon_count,
)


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

    monkeypatch.setattr("ahenk.gui.panels.device_panel.all_inputs", lambda: [Device()])
    monkeypatch.setattr("ahenk.gui.panels.device_panel.all_outputs", lambda: [Device()])
    monkeypatch.setattr("ahenk.gui.panels.device_panel.default_speaker", Device)
    monkeypatch.setattr("ahenk.gui.panels.device_panel.application_inputs", lambda: [])
    app = App()
    try:
        monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
        app._refresh_application_picker()
        msg = app.log_queue.get(timeout=3)
        assert msg[0] == "devices_scanned"
        app._apply_devices(*msg[1:])
        assert app._resolve_input_device().name == "Output"
        assert app.outputs[0].name == "Output"
        assert reads == [app._scan_thread.ident] * 2
        assert threading.get_ident() not in reads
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


def test_vu_meter_reads_loop_last_level_directly():
    app = App()
    try:
        app.loop_obj = type("MockLoop", (), {"last_level": 0.8})()
        app.update()
        app._tick_meter()
        coords = app.meter.coords(app._meter_bar)
        assert coords[2] > 40.0
        assert coords[3] == 8.0
    finally:
        app.destroy()


def test_h12_device_refresh_preserves_current_selection():
    """H12: Aygıt listesi yenilendiğinde kullanıcının mevcut geçerli seçimi korunmalı."""
    app = App()
    try:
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


def test_application_input_tracks_executable_and_never_falls_back(monkeypatch):
    """Yeniden başlayan uygulama yeniden bağlanır; kapanınca sistem sesine düşülmez."""
    from types import SimpleNamespace

    app = App()
    try:
        app._preview.shutdown()
        monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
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


def test_application_inputs_are_chosen_from_compact_picker(monkeypatch):
    """Ana giriş listesi uygulamalarla şişmez; seçilen uygulama alana taşınır."""
    from types import SimpleNamespace

    from ahenk.core.i18n import t

    app = App()
    try:
        app._preview.shutdown()
        monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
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


def test_r03_background_scans_routed_through_queue_without_direct_after(monkeypatch):
    """R03: refresh_devices arka plan thread'i doğrudan after çağırmak yerine log_queue kullanmalı."""
    app = App()
    try:
        dev1 = SimpleNamespace(id="1", name="Dev1", isloopback=True)
        monkeypatch.setattr("ahenk.gui.panels.device_panel.all_inputs", lambda: [dev1])
        monkeypatch.setattr("ahenk.gui.panels.device_panel.all_outputs", lambda: [dev1])

        # async_scan=False ile veya kuyruğa mesaj atarak test
        app.log_queue.put(("devices_scanned", [dev1], [dev1], dev1.name))
        app._pump_log()
        assert len(app.inputs) == 1
        assert app.inputs[0].name == "Dev1"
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
        app.update()
        app._preview._set_level(0.8)
        app._tick_meter()
        coords = app.meter.coords(app._meter_bar)
        assert coords[2] > 40.0
        app._preview._set_level(0.0)
        app._tick_meter()
        assert app.meter.coords(app._meter_bar)[2] == 0.0
    finally:
        app.destroy()


def test_r08_friendly_application_names_and_picker_icons(monkeypatch):
    import sys

    from ahenk.audio import applications
    from ahenk.audio.applications import ApplicationAudioSource, executable_description, format_application_name
    from ahenk.audio.devices import find_input_by_label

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
            assert icon_count(app) == 0  # Liste simgeleri beklemez.
            app._application_list.selection_set(1)
            deadline = time.time() + 5
            while icon_count(app) < 1 and time.time() < deadline:
                app._pump_log()
                time.sleep(0.01)
            assert icon_count(app) == 1
            assert app._application_list.curselection() == (1,)
            app._fill_application_picker(app._applications)
            assert icon_count(app) == 1  # Yenileyince hazır gelir.
        app._close_application_picker()
    finally:
        app.destroy()


def test_missing_devices_keep_the_saved_choice_and_return(monkeypatch):
    from types import SimpleNamespace

    def dev(name, loop):
        return SimpleNamespace(id=name + str(loop), name=name, isloopback=loop)

    speaker_in, headset_in = dev("Hoparlör", True), dev("Kulaklık", True)
    speaker, headset = dev("Hoparlör", False), dev("Kulaklık", False)
    config.save_preferences(input_device="[Sistem] Kulaklık", output_device="Kulaklık")
    app = App()
    try:
        monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
        app._apply_devices([speaker_in], [speaker], "Hoparlör")
        assert (app.in_var.get(), app.out_var.get()) == ("[Sistem] Hoparlör", "Hoparlör")
        app._do_save_user_prefs()
        saved = config.load()
        assert (saved.input_device, saved.output_device) == ("[Sistem] Kulaklık", "Kulaklık")

        app._apply_devices([speaker_in, headset_in], [speaker, headset], "Hoparlör")
        assert (app.in_var.get(), app.out_var.get()) == ("[Sistem] Kulaklık", "Kulaklık")

        app.in_var.set("[Sistem] Hoparlör")  # Kullanıcı seçimi tercihi değiştirir.
        app.out_var.set("Hoparlör")
        app._do_save_user_prefs()
        saved = config.load()
        assert (saved.input_device, saved.output_device) == ("[Sistem] Hoparlör", "Hoparlör")
    finally:
        app.destroy()


def test_failed_device_swap_restores_the_selection(monkeypatch):
    from types import SimpleNamespace

    old, bad, other = (SimpleNamespace(id=n, name=n, isloopback=False) for n in ("Eski", "Bozuk", "Diğer"))
    app = App()
    try:
        monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
        app._apply_devices([old, bad, other], [old, bad, other])
        app.in_var.set("[Mikrofon] Bozuk")
        app.out_var.set("Bozuk")
        app.log_queue.put(("input_reverted", old, bad))
        app.log_queue.put(("output_reverted", None, bad))
        app._pump_log()
        assert app.in_var.get() == app._preferred_input == "[Mikrofon] Eski"
        assert app.out_var.get() == app._preferred_output == NONE_OUTPUT

        app.in_var.set("[Mikrofon] Diğer")  # Bu arada başka aygıt seçildiyse dokunma.
        app.log_queue.put(("input_reverted", old, bad))
        app._pump_log()
        assert app.in_var.get() == "[Mikrofon] Diğer"
    finally:
        app.destroy()


def test_same_named_devices_are_numbered_and_keep_their_names(monkeypatch):
    from types import SimpleNamespace

    from ahenk.gui.panels.device_panel import _scan_devices

    def device(id_, name, loopback=False):
        return SimpleNamespace(id=id_, name=name, isloopback=loopback)

    speakers = [("b", "USB"), ("a", "USB"), ("c", "Dahili")]
    monkeypatch.setattr("ahenk.gui.panels.device_panel.all_outputs", lambda: [device(*item) for item in speakers])
    monkeypatch.setattr("ahenk.gui.panels.device_panel.all_inputs", lambda: [
        *(device(*item, True) for item in speakers), device("m", "USB"),
    ])
    monkeypatch.setattr("ahenk.gui.panels.device_panel.application_inputs", lambda: [])
    monkeypatch.setattr("ahenk.gui.panels.device_panel.default_speaker", lambda: device("b", "USB"))
    labels = {}
    inputs, outputs, default = _scan_devices(labels)
    assert [d.name for d in outputs] == ["USB (2)", "USB", "Dahili"]
    assert [d.name for d in inputs] == ["USB (2)", "USB", "Dahili", "USB"]
    assert default == "USB (2)"

    speakers.insert(0, ("0", "USB"))
    names = {d.id: d.name for d in _scan_devices(labels)[1]}
    assert names == {"0": "USB (3)", "a": "USB", "b": "USB (2)", "c": "Dahili"}

    app = App()
    try:
        monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
        app._apply_devices(inputs, outputs, default)
        assert app._resolve_output_device().id == app._resolve_input_device().id == "b"
    finally:
        app.destroy()


def test_preview_releases_the_microphone_and_every_device_when_minimized(monkeypatch):
    from ahenk.audio.devices import display_input_label

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    try:
        held = []
        monkeypatch.setattr(app._preview, "set_device", held.append)
        mic, speaker = fake_input("Mic"), fake_input("Hoparlör", loopback=True)
        app.inputs = [mic, speaker]
        app.in_var.set(display_input_label(speaker))
        assert held[-1] is speaker
        app.in_var.set(display_input_label(mic))
        assert held[-1] is None  # Mikrofon simgesi istemeden yanmasın.

        app._open_settings()
        app._settings_tab_btns["translation"].invoke()
        app._mic_preview_toggle.invoke()
        assert held[-1] is mic
        assert config.load().mic_preview is True
        app._close_settings()

        monkeypatch.setattr(app, "state", lambda *a: "iconic")
        app.event_generate("<Unmap>")
        app.update()
        assert held[-1] is None
        monkeypatch.setattr(app, "state", lambda *a: "normal")
        app._sync_preview_device()
        assert held[-1] is mic
    finally:
        app.destroy()


def test_meter_runs_on_its_own_timer_and_slows_down_when_quiet(monkeypatch):
    app = App()
    try:
        app.update()
        delays = []
        with monkeypatch.context() as patch:
            patch.setattr(app, "after", lambda ms, *_a: delays.append(ms))
            for level in (0.5, 0.0):
                app.loop_obj = SimpleNamespace(last_level=level)
                app._tick_meter()
            app.meter.pack_forget()
            app.update_idletasks()
            app._tick_meter()
        assert delays == [40, 100, 250]
        app.loop_obj = None
    finally:
        app.destroy()


@pytest.mark.parametrize("running", [False, True])
def test_unset_devices_follow_the_windows_default_but_choices_stay(monkeypatch, running):
    from ahenk.audio.devices import display_input_label

    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    try:
        monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
        names = ("Hoparlör", "Kulaklık")
        inputs = [fake_input(name, loopback=True) for name in names]
        outputs = [SimpleNamespace(name=name, id=name) for name in names]
        app._apply_devices(inputs, outputs, "Hoparlör")
        swapped = []
        if running:
            app.worker = SimpleNamespace(is_alive=lambda: True)
            app.loop_obj = SimpleNamespace(
                swap_input=lambda dev: swapped.append(dev.name), swap_output=lambda dev: swapped.append(dev.name),
            )
        app._apply_devices(inputs, outputs, "Kulaklık")
        assert app._resolve_input_device().name == "Kulaklık"
        assert app.out_var.get() == "Kulaklık"
        assert swapped == (["Kulaklık", "Kulaklık"] if running else [])
        assert not app._preferred_input and not app._preferred_output

        app.in_var.set(display_input_label(inputs[0]))
        app.out_var.set("Hoparlör")  # Kullanıcı seçti.
        app._apply_devices(inputs, outputs, "Hoparlör")
        app._apply_devices(inputs, outputs, "Kulaklık")
        assert app._resolve_input_device().name == "Hoparlör"
        assert app.out_var.get() == "Hoparlör"
    finally:
        app.worker = app.loop_obj = None
        app.destroy()


def test_device_notifications_are_collected_into_one_scan(monkeypatch):
    scans = []
    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: scans.append(1))
    app = App()
    try:
        app.update()
        scans.clear()  # Açılıştaki tarama.
        for _ in range(4):
            app.log_queue.put(("devices_changed",))
        app._pump_log()
        assert scans == []
        deadline = time.time() + 3
        while not scans and time.time() < deadline:
            app.update()
            time.sleep(0.01)
        assert scans == [1]
    finally:
        app.destroy()


@pytest.mark.skipif(os.name != "nt", reason="WASAPI")
def test_device_watch_answers_windows_calls_and_closes():
    import ctypes as ct

    from ahenk.audio.device_watch import DeviceWatch
    from ahenk.system.win_com import guid

    changes = []
    try:
        watch = DeviceWatch(lambda: changes.append(1))
    except OSError as exc:
        pytest.skip(f"ses hizmeti yok: {exc}")
    try:
        table = watch._vtable
        this = ct.addressof(watch._client)
        out = ct.c_void_p()
        known = guid("7991EEC9-7E89-4D85-8390-6C703CEC60C0")
        assert table.QueryInterface(this, ct.byref(known), ct.byref(out)) == 0 and out.value == this
        other = guid("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90")
        assert table.QueryInterface(this, ct.byref(other), ct.byref(out)) != 0 and out.value is None
        table.OnDeviceAdded(this, None)
        table.OnDefaultDeviceChanged(this, 0, 0, None)
        table.OnDefaultDeviceChanged(this, 0, 1, None)  # Aynı değişimin öteki rolü.
        table.OnPropertyValueChanged(this, None, None)
        assert len(changes) == 2
    finally:
        watch.close()
        watch.close()
