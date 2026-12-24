"""Dublaj kararı: kaynak sesi yalnız çeviri duyulurken ve geri alınabilir şekilde susar."""

import queue
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from ahenk.audio import source_mute
from ahenk.audio.applications import process_tree_pids
from ahenk.audio.source_mute import (
    DUB_BACKGROUND,
    SESSION_MUTE_FLOOR,
    DubPlan,
    MuteHold,
    SourceDub,
    WindowsRenderMute,
    bed_target,
    plan_dub,
    same_render_endpoint,
    source_capture_gain,
)
from ahenk.translation.loop import SystemAudioLoop


def _loopback(name, ident):
    return SimpleNamespace(name=name, id=ident, isloopback=True, is_application=False)


def _speaker(name, ident):
    return SimpleNamespace(name=name, id=ident)


def _app(pid=42):
    return SimpleNamespace(name="browser.exe", id=f"application:{pid}", pid=pid, is_application=True, isloopback=False)


def _mic():
    return SimpleNamespace(name="Mikrofon", id="mic", isloopback=False, is_application=False)


def test_process_tree_includes_descendants_only():
    parents = {1: 0, 2: 1, 3: 2, 4: 1, 9: 8}
    assert process_tree_pids(1, parents) == frozenset({1, 2, 3, 4})


def test_plan_is_idle_without_output_or_opt_in():
    source = _loopback("Hoparlör", "spk")
    output = _speaker("Kulaklık", "hp")
    assert plan_dub(source, output, enabled=False, own_pid=7, exclude_supported=True).action == "idle"
    assert plan_dub(source, None, enabled=True, own_pid=7, exclude_supported=True).action == "idle"


def test_plan_mutes_only_the_selected_application():
    plan = plan_dub(_app(42), _speaker("Hoparlör", "spk"), enabled=True, own_pid=7, exclude_supported=True)
    assert plan == DubPlan("mute_process", root_pid=42)


def test_bed_target_scales_the_current_level_instead_of_capping_it():
    """Mutlak 1/6 tavan, hoparlör zaten kısıkken açık ile kapalıyı aynı bırakırdı."""
    assert bed_target(1.0, DUB_BACKGROUND) == pytest.approx(DUB_BACKGROUND)
    assert bed_target(0.12, DUB_BACKGROUND) == pytest.approx(0.12 * DUB_BACKGROUND)
    assert bed_target(0.12, DUB_BACKGROUND) < 0.12
    assert bed_target(0.4, 0.0) == 0.0
    assert bed_target(0.4, 1.0) == pytest.approx(0.4)
    assert bed_target(0.4, 1.4) == pytest.approx(0.4)
    assert bed_target(-1.0, 0.5) == 0.0


def test_session_attenuation_is_compensated_in_capture():
    """Oturum sesi yakalamadan önce uygulanır; kısma yakalamada geri açılmalı."""
    assert source_capture_gain(DubPlan("idle")) == 1.0
    assert source_capture_gain(DubPlan("mute_endpoint", endpoint_id="spk")) == 1.0
    assert source_capture_gain(DubPlan("mute_process")) == 1.0
    assert source_capture_gain(DubPlan("mute_process", root_pid=42)) == pytest.approx(
        1.0 / SESSION_MUTE_FLOOR
    )
    assert source_capture_gain(DubPlan("mute_other_sessions", root_pid=7, gain=0.0)) == pytest.approx(
        1.0 / SESSION_MUTE_FLOOR
    )
    assert source_capture_gain(DubPlan("mute_process", root_pid=42, gain=0.25)) == pytest.approx(4.0)


def test_session_mute_keeps_a_capture_floor_but_endpoint_still_mutes(monkeypatch):
    """Sıfır ses yerine taban bırak; uç noktası susturması ise gerçek mute kalsın."""
    state = {"muted": False, "volume": 0.8}

    monkeypatch.setattr(source_mute, "_get_mute", lambda _volume, _index: state["muted"])
    monkeypatch.setattr(source_mute, "_set_mute", lambda _volume, _index, value: state.update(muted=value))
    monkeypatch.setattr(source_mute, "_get_scalar", lambda _volume, _index: state["volume"])
    monkeypatch.setattr(source_mute, "_set_scalar", lambda _volume, _index, value: state.update(volume=value))

    source_mute._shape_level(object(), "session", source_mute.PriorLevel(False, 0.8), None)
    assert state == {"muted": False, "volume": pytest.approx(SESSION_MUTE_FLOOR)}

    source_mute._shape_level(object(), "session", source_mute.PriorLevel(False, 0.8), 0.0)
    assert state["muted"] is False
    assert state["volume"] == pytest.approx(SESSION_MUTE_FLOOR)

    source_mute._shape_level(object(), "endpoint", source_mute.PriorLevel(False, 0.8), None)
    assert state["muted"] is True


def test_plan_can_leave_the_original_as_a_quiet_bed():
    plan = plan_dub(
        _app(42), _speaker("Hoparlör", "spk"),
        enabled=True, own_pid=7, exclude_supported=True, gain=DUB_BACKGROUND,
    )
    assert plan.action == "mute_process"
    assert plan.gain == DUB_BACKGROUND
    same = plan_dub(
        _loopback("Hoparlör", "spk"), _speaker("Hoparlör", "spk"),
        enabled=True, own_pid=7, exclude_supported=True, gain=1.4,
    )
    assert same.action == "mute_other_sessions"
    assert same.gain == 1.0


def test_plan_mutes_source_speaker_when_translation_goes_elsewhere():
    plan = plan_dub(
        _loopback("Hoparlör", "spk"), _speaker("Kulaklık", "hp"),
        enabled=True, own_pid=7, exclude_supported=True,
    )
    assert plan == DubPlan("mute_endpoint", endpoint_id="spk")


def test_plan_mutes_other_apps_when_translation_uses_the_same_speaker():
    plan = plan_dub(
        _loopback("Hoparlör", "spk"), _speaker("Hoparlör", "spk"),
        enabled=True, own_pid=7, exclude_supported=True,
    )
    assert plan.action == "mute_other_sessions"
    assert plan.root_pid == 7
    assert same_render_endpoint(_loopback("Hoparlör", "spk"), _speaker("Hoparlör", "SPK"))


def test_plan_does_not_silence_same_speaker_when_exclude_capture_is_unavailable():
    plan = plan_dub(
        _loopback("Hoparlör", "spk"), _speaker("Hoparlör", "spk"),
        enabled=True, own_pid=7, exclude_supported=False,
    )
    assert plan.action == "idle"
    assert plan.note == "same_speakers"


def test_plan_leaves_a_microphone_alone():
    plan = plan_dub(_mic(), _speaker("Hoparlör", "spk"), enabled=True, own_pid=7, exclude_supported=True)
    assert plan.action == "idle"
    assert plan.note == "microphone"


class _Backend:
    def __init__(self):
        self.applied = []
        self.refreshed = 0
        self.restored = []

    def apply(self, plan):
        self.applied.append(plan.action)
        self.hold = MuteHold(plan)
        return self.hold

    def refresh(self, hold):
        self.refreshed += 1
        self.last_gain = hold.plan.gain

    def restore(self, hold):
        self.restored.append(None if hold is None else hold.plan.action)


def test_gain_change_updates_the_hold_without_restoring_full_volume():
    backend = _Backend()
    dub = SourceDub(backend, own_pid=7, tree=lambda pid: frozenset({pid}), exclude_supported=lambda: True)
    try:
        quiet = dub.preview(_app(), _speaker("Hoparlör", "spk"), enabled=True, gain=0.2)
        dub.engage(quiet)
        louder = DubPlan(quiet.action, root_pid=quiet.root_pid, endpoint_id=quiet.endpoint_id, gain=0.55)
        dub.engage(louder)
        assert backend.applied == ["mute_process"]
        assert backend.restored == []
        assert backend.last_gain == pytest.approx(0.55)
        assert backend.hold.plan.gain == pytest.approx(0.55)
    finally:
        dub.release()


def test_source_dub_restores_exactly_what_it_muted_and_refreshes_while_held():
    backend = _Backend()
    dub = SourceDub(backend, own_pid=7, tree=lambda pid: frozenset({pid}), exclude_supported=lambda: True)
    try:
        plan = dub.preview(_app(), _speaker("Hoparlör", "spk"), enabled=True)
        dub.engage(plan)
        dub.engage(plan)
        assert backend.applied == ["mute_process"]
        assert backend.refreshed == 1
        off = dub.preview(_app(), None, enabled=True)
        dub.engage(off)
        assert backend.restored == ["mute_process"]
        dub.release()
        assert backend.restored == ["mute_process"]
    finally:
        dub.release()


@pytest.mark.parametrize("supported", [True, False])
def test_same_speaker_dub_captures_other_processes_not_the_device_mix(monkeypatch, supported):
    monkeypatch.setattr("ahenk.audio.capture.process_audio_supported", lambda: supported)
    used = []

    class _Recorder:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def record(self, numframes):
            loop_obj._cap_stop.set()
            return np.zeros((numframes, 2), dtype=np.float32)

    def exclude_self_recorder(**kwargs):
        used.append(("exclude", kwargs["channels"]))
        return _Recorder()

    def device_recorder(**kwargs):
        used.append(("device", kwargs["channels"]))
        return _Recorder()

    monkeypatch.setattr("ahenk.audio.process_audio.exclude_self_recorder", exclude_self_recorder)
    mic = SimpleNamespace(
        name="Hoparlör", id="spk", isloopback=True, channels=2, recorder=device_recorder,
    )
    speaker = SimpleNamespace(name="Hoparlör", id="spk")
    loop_obj = SystemAudioLoop(
        "en", "tr", mic, "key", output_speaker=speaker, console_input=False,
    )
    loop_obj.out_queue = queue.Queue()
    loop_obj.set_dub_exclude(True)
    loop_obj._capture_inner()
    loop_obj._cap_stop.clear()
    loop_obj.set_dub_exclude(False)
    loop_obj._capture_inner()
    # Aynı hoparlörde dışlayan yakalama dublaj kapalıyken de sürer.
    assert used == [("exclude", 2), ("exclude" if supported else "device", 2)]


class _FakeAudio:
    """Bellekteki oturumlar üzerinde gerçek WindowsRenderMute mantığı."""

    def __init__(self, monkeypatch):
        self.sessions = {}  # instance -> [pid, session, PriorLevel]
        self.endpoints = {}
        self.on_write = lambda: None
        audio = self

        class Com:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def enumerator(self):
                return None

        def each(_ctl, _com, _device, visitor):
            for instance, (pid, session, _level) in list(audio.sessions.items()):
                visitor(pid, instance, session, ("session", instance))

        def device(_ctl, _enumerator, endpoint_id):
            if endpoint_id not in audio.endpoints:
                raise OSError("yok")
            return endpoint_id

        def read(volume, _kind):
            kind, name = volume
            return audio.sessions[name][2] if kind == "session" else audio.endpoints[name]

        def write(volume, level):
            audio.on_write()
            kind, name = volume
            if kind == "session":
                audio.sessions[name][2] = level
            else:
                audio.endpoints[name] = level

        monkeypatch.setattr(source_mute, "_Com", Com)
        monkeypatch.setattr(source_mute, "_release", lambda _p: None)
        monkeypatch.setattr(source_mute, "_device_id", lambda _com, dev: dev)
        monkeypatch.setattr(source_mute, "_activate", lambda dev, _iid: ("endpoint", dev))
        monkeypatch.setattr(source_mute, "_read_level", read)
        monkeypatch.setattr(source_mute, "_shape_level", lambda volume, kind, prior, gain: write(
            volume, source_mute.shaped_level(kind, prior, gain)))
        monkeypatch.setattr(source_mute, "_restore_level", lambda volume, _kind, prior: write(volume, prior))
        monkeypatch.setattr(WindowsRenderMute, "_render_devices", lambda *_a: iter(["spk"]))
        monkeypatch.setattr(WindowsRenderMute, "_each_session", each)
        monkeypatch.setattr(WindowsRenderMute, "_device", device)

    def open(self, instance, volume, *, pid=42, session="app"):
        self.sessions[instance] = [pid, session, source_mute.PriorLevel(False, volume)]

    def volume(self, instance):
        return self.sessions[instance][2].volume


def _control(path):
    return WindowsRenderMute(tree=lambda pid: frozenset({pid}), journal=source_mute.LevelJournal(path))


@pytest.mark.parametrize("gain", [None, 0.25])
def test_crash_while_ducked_is_repaired_on_next_start(monkeypatch, tmp_path, gain):
    audio = _FakeAudio(monkeypatch)
    path = tmp_path / "dub_restore.json"
    audio.open("app|1", 0.8)
    audio.open("app|2", 0.6)
    audio.endpoints["spk"] = source_mute.PriorLevel(False, 0.7)
    audio.on_write = lambda: path.is_file() or pytest.fail("düzey, kurtarma dosyasından önce değişti")
    _control(path).apply(DubPlan("mute_process", root_pid=42, gain=gain))
    _control(path).apply(DubPlan("mute_endpoint", endpoint_id="spk", gain=gain))
    assert audio.volume("app|1") < 0.3

    fresh = _control(path)  # Önceki nesneler hiç bırakılmadı: süreç çöktü.
    assert fresh.pending
    fresh.recover()
    assert (audio.volume("app|1"), audio.volume("app|2")) == (0.8, 0.6)
    assert audio.endpoints["spk"] == source_mute.PriorLevel(False, 0.7)
    assert not fresh.pending
    assert not path.exists()


def test_recovery_leaves_a_level_the_user_already_changed(monkeypatch, tmp_path):
    audio = _FakeAudio(monkeypatch)
    path = tmp_path / "dub_restore.json"
    audio.open("app|1", 0.8)
    _control(path).apply(DubPlan("mute_process", root_pid=42, gain=0.25))
    audio.open("app|1", 0.5)
    _control(path).recover()
    assert audio.volume("app|1") == 0.5
    assert not path.exists()


def test_app_closed_while_ducked_is_repaired_when_it_returns(monkeypatch, tmp_path):
    audio = _FakeAudio(monkeypatch)
    path = tmp_path / "dub_restore.json"
    audio.open("app|1", 0.8)
    control = _control(path)
    hold = control.apply(DubPlan("mute_process", root_pid=42, gain=0.25))
    ducked = audio.volume("app|1")
    del audio.sessions["app|1"]
    control.restore(hold)
    control.settle()
    assert control.pending and path.is_file()

    control.recover()  # Uygulama henüz kapalı.
    assert control.pending
    audio.open("app|9", ducked, pid=77)
    control.recover()
    assert audio.volume("app|9") == 0.8
    assert not control.pending and not path.exists()


def test_app_reopened_during_ducking_keeps_its_real_level(monkeypatch, tmp_path):
    """Windows yeni oturumu kısık düzeyle açar; o düzey 'önceki' sayılmamalı."""
    audio = _FakeAudio(monkeypatch)
    audio.open("app|1", 0.8)
    control = _control(tmp_path / "dub_restore.json")
    hold = control.apply(DubPlan("mute_process", root_pid=42, gain=0.25))
    ducked = audio.volume("app|1")
    del audio.sessions["app|1"]
    audio.open("app|9", ducked)
    control.refresh(hold)
    assert audio.volume("app|9") == pytest.approx(0.2)
    control.restore(hold)
    assert audio.volume("app|9") == 0.8


def test_damaged_recovery_file_is_ignored(tmp_path):
    path = tmp_path / "dub_restore.json"
    for text in ("{", "[]", '{"levels": 3}', '{"levels": [1, {"kind": "session"}, {"kind": "x", "endpoint": "e", "muted": true, "volume": 5}]}'):
        path.write_text(text, encoding="utf-8")
        assert source_mute.LevelJournal(path).records == {}


def test_source_dub_watches_until_pending_levels_return(monkeypatch, tmp_path):
    import time

    monkeypatch.setattr(source_mute, "RECOVER_INTERVAL", 0.02)
    audio = _FakeAudio(monkeypatch)
    audio.open("app|1", 0.8)
    dub = SourceDub(own_pid=7, tree=lambda pid: frozenset({pid}), watch_interval=0.02)
    try:
        dub.engage(DubPlan("mute_process", root_pid=42, gain=0.25))
        ducked = audio.volume("app|1")
        del audio.sessions["app|1"]
        dub.release()
        assert source_mute.journal_path().is_file()
        audio.open("app|9", ducked, pid=77)
        deadline = time.monotonic() + 3
        while dub._watch_thread is not None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert audio.volume("app|9") == 0.8
        assert dub._watch_thread is None
        assert not source_mute.journal_path().exists()
    finally:
        dub.close()


@pytest.mark.device
@pytest.mark.skipif(sys.platform != "win32", reason="WASAPI")
def test_windows_endpoint_mute_restores_the_previous_bit():
    """Gerçek hoparlörün mute/ducking bitini geri yükler. Aygıtsız CI'da 0x80070490 olur."""
    import soundcard as sc

    try:
        speaker = sc.default_speaker()
    except Exception:  # noqa: BLE001 — barındırılan Windows'ta varsayılan uç yok
        pytest.skip("ses aygıtı yok")
    if speaker is None:
        pytest.skip("ses aygıtı yok")
    control = WindowsRenderMute(tree=lambda pid: frozenset({pid}))
    endpoint = str(speaker.id)
    before = control.endpoint_level(endpoint)
    assert 0.0 <= before.volume <= 1.0
    hold = None
    try:
        hold = control.apply(DubPlan("mute_endpoint", endpoint_id=endpoint))
        assert control.endpoint_level(endpoint).muted is True
    finally:
        control.restore(hold)
    restored = control.endpoint_level(endpoint)
    assert restored.muted is before.muted
    assert abs(restored.volume - before.volume) < 0.05
    try:
        hold = control.apply(DubPlan("mute_endpoint", endpoint_id=endpoint, gain=DUB_BACKGROUND))
        ducked = control.endpoint_level(endpoint)
        assert ducked.muted is False
        assert abs(ducked.volume - bed_target(before.volume, DUB_BACKGROUND)) < 0.05
    finally:
        control.restore(hold)
    restored = control.endpoint_level(endpoint)
    assert restored.muted is before.muted
    assert abs(restored.volume - before.volume) < 0.05


def test_r10_source_dub_skips_frequent_endpoint_refresh_and_caches_process_tree(monkeypatch):
    import time

    backend = _Backend()
    dub = SourceDub(
        backend,
        own_pid=7,
        tree=lambda pid: frozenset({pid}),
        exclude_supported=lambda: True,
        watch_interval=0.02,
        endpoint_refresh_interval=0.25,
    )
    try:
        dub.engage(DubPlan("mute_endpoint", endpoint_id="spk"))
        time.sleep(0.08)
        assert backend.refreshed == 0

        dub.engage(DubPlan("mute_process", root_pid=42))
        deadline = time.monotonic() + 0.5
        while backend.refreshed < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert backend.refreshed >= 2
    finally:
        dub.release()

    calls = 0

    def counting_tree(root: int) -> frozenset[int]:
        nonlocal calls
        calls += 1
        return frozenset({root, root + 1})

    now = [100.0]
    monkeypatch.setattr(source_mute.time, "monotonic", lambda: now[0])
    ctl = WindowsRenderMute(tree=counting_tree, tree_ttl=10.0)
    plan = DubPlan("mute_process", root_pid=42)

    assert ctl._tree_of(plan) == {42, 43}
    assert calls == 1

    now[0] = 105.0
    assert ctl._tree_of(plan) == {42, 43}
    assert calls == 1

    now[0] = 111.0
    assert ctl._tree_of(plan) == {42, 43}
    assert calls == 2

    ctl.restore(None)
    assert ctl._tree_of(plan) == {42, 43}
    assert calls == 3


def test_one_broken_session_does_not_cancel_ducking(monkeypatch, tmp_path):
    audio = _FakeAudio(monkeypatch)
    audio.open("app|1", 0.8)
    audio.open("app|2", 0.6)
    shape = source_mute._shape_level
    broken = {"app|1"}

    def failing(volume, kind, prior, gain):
        if volume[1] in broken:
            raise OSError("oturum kapandı")
        shape(volume, kind, prior, gain)

    monkeypatch.setattr(source_mute, "_shape_level", failing)
    control = _control(tmp_path / "dub_restore.json")
    hold = control.apply(DubPlan("mute_process", root_pid=42, gain=0.25))
    assert audio.volume("app|1") == 0.8
    assert audio.volume("app|2") == pytest.approx(0.15)
    control.restore(hold)
    assert audio.volume("app|2") == 0.6

    broken.add("app|2")
    with pytest.raises(OSError, match="oturum kapandı"):
        control.apply(DubPlan("mute_process", root_pid=42, gain=0.25))


def test_dub_worker_keeps_the_caller_free_and_runs_only_the_latest_job():
    import threading

    worker = source_mute.DubWorker()
    gate, started, ran = threading.Event(), threading.Event(), []

    def slow():
        started.set()
        gate.wait(5)
        ran.append("slow")

    worker.submit(slow)
    assert started.wait(2)
    for name in ("eski", "yeni"):
        worker.submit(lambda name=name: ran.append(name))
    assert ran == [] and not worker.wait(0.01)
    gate.set()
    assert worker.wait() and ran == ["slow", "yeni"]

    worker.submit(lambda: 1 / 0)
    worker.submit(lambda: ran.append("hatadan sonra"))
    worker.close()
    assert ran[-1] == "hatadan sonra"
    worker.submit(lambda: ran.append("kapalı"))
    assert ran[-1] == "hatadan sonra"
    assert not worker._thread.join(2) and not worker._thread.is_alive()
