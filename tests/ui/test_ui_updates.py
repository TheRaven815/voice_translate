"""Sürüm notları penceresi ve güncelleme onayı."""

import contextlib
import tkinter as tk

import pytest
from support import clipped

from ahenk.core.i18n import set_ui_lang, t
from ahenk.gui.app import App
from ahenk.gui.theme import C
from ahenk.gui.windows.release_notes import insert_markdown
from ahenk.update.changelog import ReleaseNotes
from ahenk.update.updater import UpdateInfo

BODY = "### Türkçe\n\n- **Yeni** pencere `Ctrl+F`.\n\n### English\n\n- **New** window."
INFO = UpdateInfo("9.9.9", "", 40 * 1024 * 1024, "", (
    ReleaseNotes("9.9.9", "2027-02-01", BODY), ReleaseNotes("9.9.8", "2027-01-01", "Eski not"),
))


@pytest.fixture
def app():
    window = App()
    yield window
    set_ui_lang("tr")
    with contextlib.suppress(tk.TclError):  # Test pencereyi kapatmış olabilir.
        window.destroy()


def shown(app):
    return app._notes_text.get("1.0", "end-1c")


def test_update_chip_shows_what_changed_and_does_not_install_by_itself(app, monkeypatch):
    installs = []
    monkeypatch.setattr(app, "_download_and_install_update", installs.append)
    app._handle_update_result(INFO, manual=False)
    assert app._notes_win is None

    app._update_chip.invoke()
    app.update()
    text = shown(app)
    assert text.index("v9.9.9") < text.index("Yeni pencere Ctrl+F.") < text.index("v9.9.8") < text.index("Eski not")
    assert "New" not in text and "**" not in text and "###" not in text
    assert "40 MB" in app._notes_detail["text"]
    assert not clipped(app._notes_win)
    assert app.focus_get() is not app._notes_install_btn
    app._notes_win.event_generate("<Escape>")
    app.update()
    assert app._notes_win is None and not installs

    app._update_chip.invoke()
    app._notes_install_btn.invoke()
    assert installs == [INFO] and app._notes_win is None


def test_notes_follow_the_interface_language(app):
    set_ui_lang("en")
    app._open_update_prompt(INFO)
    assert "New window." in shown(app) and "Yeni" not in shown(app)


def test_missing_notes_do_not_block_the_update(app):
    app._open_update_prompt(UpdateInfo("9.9.9", "", 1, ""))
    assert t("release_notes_missing") in shown(app)
    assert str(app._notes_install_btn["state"]) == tk.NORMAL


def test_whats_new_opens_from_about_and_returns_to_it(app):
    from ahenk.core.meta import __version__

    app._open_about()
    app.about_notes_btn.invoke()
    app.update()
    assert shown(app).startswith(f"v{__version__}")
    assert app._notes_install_btn is None
    app._close_release_notes()
    app.update()
    assert app._about.winfo_exists() and app.grab_current() is app._about


def test_notes_window_follows_the_theme_and_closes_with_the_app(app):
    app._open_update_prompt(INFO)
    app.set_theme("light")
    assert app._notes_text["bg"] == C.bg and app._notes_win["bg"] == C.panel
    assert app._notes_install_btn["bg"] == C.fill
    assert app._notes_text.tag_cget("code", "foreground") == C.accent
    app._on_close()
    assert app._notes_win is None


def test_first_launch_after_an_update_points_to_the_notes(app):
    app.finish_update(False)
    before = app.log.get("1.0", "end")
    app.finish_update(True)
    assert "Yenilikler" not in before and "Yenilikler" in app.log.get("1.0", "end")


def test_markdown_shows_link_names_and_wraps_bullets(app):
    text = tk.Text(app)
    insert_markdown(text, "# Başlık\n\n* [Belge](https://example.com) ve *yıldız*\nDüz `kod`")
    assert text.get("1.0", "end-1c") == "Başlık\n•\tBelge ve *yıldız*\nDüz kod\n"
    assert "bullet" in text.tag_names("2.3") and "code" in text.tag_names("3.5")
