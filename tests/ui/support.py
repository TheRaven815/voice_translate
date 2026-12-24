"""Arayüz testlerinin ortak yardımcıları."""

import time
import tkinter as tk
from types import SimpleNamespace

import pytest


def icon_count(app):
    return sum(icon is not None for _label, icon in app._application_list._items)


def drain_messages(app):
    for _ in range(100):
        app._pump_log()
        if app.log_queue.empty():
            return
    pytest.fail("Arayüz kuyruğu boşalmadı")


def wait_for_history(app, expected):
    deadline = time.monotonic() + 3
    while expected not in app._history_text.get("1.0", "end"):
        assert time.monotonic() < deadline, "Geçmiş penceresi güncellenmedi"
        app.update()
        time.sleep(0.005)


def ready_to_start(app, monkeypatch, *, run=False):
    """Ses ve ağ olmadan start() çağrılabilsin; kullanılan anahtarları döndürür."""
    used = []

    class Loop:
        def __init__(self, **kwargs):
            used.append(kwargs["api_key"])

        def request_stop(self):
            pass

    monkeypatch.setattr("ahenk.gui.panels.session._create_audio_loop", Loop)
    if not run:
        monkeypatch.setattr(app, "_run", lambda *_a: None)
    monkeypatch.setattr(app._preview, "set_device", lambda _dev: None)
    app._apply_devices([SimpleNamespace(id="m", name="Mic", isloopback=False)], [])
    return used


def widgets(root):
    for child in root.winfo_children():
        yield child
        yield from widgets(child)


def clipped(root, skip=()):
    """Yazısı ayrılan alana sığmayan görünür düğme ve etiketler."""
    return [
        widget.cget("text")
        for widget in widgets(root)
        if isinstance(widget, (tk.Button, tk.Label)) and widget not in skip
        and widget.winfo_toplevel() is root and widget.winfo_viewable() and str(widget.cget("text"))
        and (widget.winfo_width() < widget.winfo_reqwidth() or widget.winfo_height() < widget.winfo_reqheight())
    ]


def use_scale(monkeypatch, scale):
    from ahenk.gui import theme

    monkeypatch.setattr(theme, "_scale", 1.0)  # Test sonunda eski ölçek geri gelir.
    monkeypatch.setattr("ahenk.gui.app.monitor_dpi", lambda x, y: round(96 * scale))
    monkeypatch.setattr("ahenk.gui.app.window_dpi", lambda widget: round(96 * scale))


def fake_input(name, *, loopback=False):
    return SimpleNamespace(name=name, id=name, isloopback=loopback, is_application=False, executable="")
