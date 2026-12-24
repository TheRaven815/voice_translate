"""Pencereler ve toplu değişiklikler ekrana yarım çıkmamalı."""

import pytest

from ahenk.gui import paint
from ahenk.gui.app import App
from support import widgets


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(App, "refresh_devices", lambda self, async_scan=True: None)
    app = App()
    app.update()
    yield app
    app.destroy()


@pytest.fixture
def cloaks(monkeypatch):
    """Gizleme ve gösterme anlarını, o andaki pencere durumuyla kaydeder."""
    log = []

    def cloak(win, on):
        # Kapalı sekmenin içindekiler henüz çizilmez; yalnız açık olanlara bakılır.
        painted = win.winfo_viewable() and all(
            w.winfo_ismapped() and w.winfo_width() > 1
            for w in widgets(win) if w.winfo_manager() == "pack" and w.master.winfo_ismapped()
        )
        log.append((win, on, painted))
        return True

    monkeypatch.setattr(paint, "_cloak", cloak)
    return log


@pytest.fixture
def curtains(monkeypatch):
    """Açılan perdeler; ``closed`` kapanma sırasındaki sekmeyi de tutar."""
    opened = []

    class Curtain:
        def __init__(self, hwnd):
            self.hwnd, self.shown, self.closed = hwnd, False, False
            opened.append(self)

        def show(self):
            self.shown = True

        def close(self):
            self.closed = True

    monkeypatch.setattr(paint, "_Curtain", Curtain)
    return opened


@pytest.mark.parametrize(("opener", "window"), [
    ("_open_settings", "_settings"),
    ("_open_about", "_about"),
    ("_open_history", "_history_win"),
    ("_open_application_picker", "_application_picker"),
])
def test_windows_stay_cloaked_until_every_control_is_painted(app, cloaks, opener, window):
    getattr(app, opener)()
    win = getattr(app, window)
    states = [(on, painted) for shown, on, painted in cloaks if shown is win]
    assert [on for on, _painted in states] == [True, False]
    assert states[-1][1], "Pencere, denetimleri yerleşmeden gösterildi"


def test_closing_hides_the_window_before_its_controls_are_destroyed(app, cloaks):
    app._open_settings()
    win = app._settings
    cloaks.clear()
    app._close_settings()
    assert cloaks[0][:2] == (win, True)
    assert not win.winfo_exists()


def test_window_closed_while_it_is_being_painted(app, monkeypatch):
    flush = paint.flush

    def close_early(win):
        flush(win)
        app._close_settings()

    monkeypatch.setattr(paint, "flush", close_early)
    app._open_settings()
    assert app._settings is None
    monkeypatch.setattr(paint, "flush", flush)
    app._open_settings()
    assert app._settings.winfo_viewable()


def test_tab_switch_is_covered_and_finishes_before_the_curtain_lifts(app, curtains):
    app._open_settings()
    curtains.clear()
    lifted = []
    app._settings_tab_frames["translation"].bind("<Map>", lambda _e: lifted.append(curtains[0].closed))
    app._switch_settings_tab("translation")
    assert len(curtains) == 1 and curtains[0].shown and curtains[0].closed
    assert lifted == [False]
    app._switch_settings_tab("translation")  # Zaten açık sekme yeniden çizilmez.
    assert len(curtains) == 1


def test_theme_and_language_cover_every_open_window_once(app, curtains):
    app._open_settings()
    curtains.clear()
    app.toggle_theme()
    assert len(curtains) == 2 and all(c.closed for c in curtains)  # Ana pencere ve Ayarlar.
    curtains.clear()
    app._set_ui_language("en")
    try:
        assert len(curtains) == 2 and all(c.closed for c in curtains)
    finally:
        app._set_ui_language("tr")


def test_curtain_lifts_after_an_error_and_never_blocks_the_change(app, curtains, monkeypatch):
    with pytest.raises(RuntimeError), paint.steady(app):
        raise RuntimeError
    assert curtains and all(c.closed for c in curtains)
    assert not paint._curtained

    def broken(_hwnd):
        raise OSError("ekran kopyalanamadı")

    monkeypatch.setattr(paint, "_Curtain", broken)
    app._open_settings()
    app._switch_settings_tab("translation")
    app.update()
    assert app._settings_tab_frames["translation"].winfo_ismapped()


def test_shrinking_the_window_keeps_the_live_text_in_view(app):
    app.geometry("960x640")
    app.update()
    app._write_pane(app.trans, "".join(f"Satır {i}\n" for i in range(80)))
    app.update()
    app.geometry("960x480")
    app.update()
    assert app.trans.yview()[1] >= 0.98
    app.trans.yview_moveto(0.0)
    app.update()
    app.geometry("960x600")
    app.update()
    assert app.trans.yview()[0] == pytest.approx(0.0)  # Yukarıda okuyan kullanıcı aşağı çekilmez.
