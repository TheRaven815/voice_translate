"""Tek örnek: ikinci masaüstü başlatması yeni pencere açmaz."""

import os
from pathlib import Path
import sys

import pytest

from ahenk.system import single_instance
from ahenk.system.single_instance import MUTEX_NAME, SingleInstance, claim_or_activate


@pytest.fixture
def isolated_mutex(monkeypatch):
    name = f"{MUTEX_NAME}.test.{os.getpid()}"
    monkeypatch.setattr(single_instance, "MUTEX_NAME", name)
    monkeypatch.setattr(single_instance.SingleInstance, "name", name, raising=False)
    return name


def test_activation_from_another_process_is_seen_inside_the_real_mainloop():
    """Tk'nin mesaj döngüsü isteği yutmamalı; istek yalnız bir kez işlenmeli."""
    if os.name != "nt":
        pytest.skip("Windows event")
    import subprocess
    import tkinter as tk

    from ahenk.gui.win32 import SingleInstanceMixin
    from ahenk.system.single_instance import EVENT_NAME, ActivateSignal

    name = f"{EVENT_NAME}.test.{os.getpid()}"
    raised = []

    class Window(SingleInstanceMixin, tk.Tk):
        def _raise_existing_window(self):
            raised.append(True)
            self.after(500, self.quit)

    signal = ActivateSignal(name)
    assert signal.open()
    window = Window()
    try:
        window.withdraw()
        window._activate_signal = signal
        window._poll_activate_signal()
        code = (
            "import sys; from ahenk.system.single_instance import ActivateSignal; "
            "s = ActivateSignal(sys.argv[1]); assert s.open() and s.signal(); s.close()"
        )
        sender = subprocess.Popen([sys.executable, "-B", "-c", code, name], cwd=Path(__file__).parents[2])
        window.after(20000, window.quit)
        window.mainloop()
        assert sender.wait(timeout=10) == 0
        assert raised == [True]
    finally:
        window._stop_activate_listener()
        window.destroy()
        signal.close()


def test_second_launch_signals_the_first_even_before_its_window_exists(monkeypatch):
    if os.name != "nt":
        pytest.skip("Windows event")
    monkeypatch.setattr(single_instance.SingleInstance.__init__, "__defaults__", (f"{MUTEX_NAME}.pair.{os.getpid()}",))
    monkeypatch.setattr(single_instance, "EVENT_NAME", f"{single_instance.EVENT_NAME}.pair.{os.getpid()}")
    lock, signal = claim_or_activate()
    try:
        assert signal.consume() is False
        assert claim_or_activate() is None
        assert signal.consume() is True
        assert signal.consume() is False
    finally:
        signal.close()
        lock.close()


def test_second_acquire_fails_and_release_allows_again():
    if os.name != "nt":
        pytest.skip("Windows mutex")
    name = f"{MUTEX_NAME}.{os.getpid()}"
    first = SingleInstance(name)
    second = SingleInstance(name)
    try:
        assert first.acquire() is True
        assert second.acquire() is False
        first.close()
        third = SingleInstance(name)
        assert third.acquire() is True
        third.close()
    finally:
        first.close()
        second.close()


def test_claim_returns_none_when_mutex_held(monkeypatch):
    if os.name != "nt":
        pytest.skip("Windows mutex")
    name = f"{MUTEX_NAME}.claim.{os.getpid()}"

    class _Locked(SingleInstance):
        def __init__(self, mutex_name: str = MUTEX_NAME) -> None:
            super().__init__(name)

    monkeypatch.setattr(single_instance, "SingleInstance", _Locked)
    holder = SingleInstance(name)
    assert holder.acquire() is True
    monkeypatch.setattr(single_instance, "EVENT_NAME", f"{single_instance.EVENT_NAME}.claim.{os.getpid()}")
    try:
        assert claim_or_activate() is None
    finally:
        holder.close()


def test_main_exits_without_gui_when_instance_exists(monkeypatch):
    from ahenk import main

    monkeypatch.setattr("ahenk.system.single_instance.claim_or_activate", lambda: None)

    def _boom(*args, **kwargs):
        raise AssertionError("gui")

    monkeypatch.setitem(sys.modules, "ahenk.gui.app", type(sys)("ahenk.gui.app"))
    sys.modules["ahenk.gui.app"].App = _boom
    code = main.main(["Ahenk.exe"])
    assert code == 0


def test_update_helper_skips_single_instance(monkeypatch):
    from ahenk import main
    from ahenk.update.updater import HELPER_ARG

    monkeypatch.setattr(
        "ahenk.system.single_instance.claim_or_activate",
        lambda: (_ for _ in ()).throw(AssertionError("kilit")),
    )
    monkeypatch.setattr("ahenk.main.run_update_helper", lambda *args: 7)
    assert main.main(["Ahenk.exe", HELPER_ARG, "1", "target.exe", "aa" * 32]) == 7


def test_non_windows_always_acquires(monkeypatch):
    monkeypatch.setattr(single_instance.os, "name", "posix")
    lock = SingleInstance("ignored")
    assert lock.acquire() is True
    claimed = claim_or_activate()
    assert claimed is not None
    claimed[0].close()
