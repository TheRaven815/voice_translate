"""Altyazı penceresi."""

import os

from ahenk.core import config
from ahenk.gui.app import App
from ahenk.gui.theme import C


def test_overlay_subtitle_pins_reading_edge_as_text_grows():
    app = App()
    try:
        app.dst_var.set("Türkçe")
        app.toggle_overlay()
        assert app.overlay_label.cget("anchor") == "nw"
        assert app.overlay_label.cget("justify") == "left"

        app._extend_overlay("Merhaba")
        app._extend_overlay(" dünya bu cümle uzuyor")
        assert app.overlay_label.cget("text").startswith("Merhaba")
        assert app.overlay_label.cget("anchor") == "nw"
        assert app.overlay_label.cget("justify") == "left"

        app.dst_var.set("Arapça")
        app._extend_overlay("مرحبا بالعالم")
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
        assert expanded.split() == long_text.split()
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
            "ahenk.gui.windows.overlay._monitor_work_area",
            lambda x, y: (1920, 0, 1920, 1040),
        )
        pop.geometry("580x40+2500+200")
        pop.update_idletasks()
        app._extend_overlay("ikinci ekranda güncellenen kelime")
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
            "ahenk.gui.windows.overlay._monitor_work_area",
            lambda x, y: (-1920, 0, 1920, 1040),
        )
        app._place_overlay(-500, 200, 580, 40)
        pop.update_idletasks()
        assert pop.winfo_x() == -500
        app._extend_overlay("sol monitörde güncellenen kelime")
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
        app._export_thread.join()
        assert out_file.is_file()
        assert "Hello world translation" in out_file.read_text(encoding="utf-8")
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


def test_overlay_reopens_where_it_was_closed(monkeypatch):
    config.save_preferences(overlay_geom="580x60+100+100")
    app = App()
    try:
        app.toggle_overlay()
        app._place_overlay(400, 300, 580, 60)
        app._overlay.update_idletasks()
        app.toggle_overlay()
        assert app._overlay is None
        app.toggle_overlay()
        app._overlay.update_idletasks()
        assert app._overlay.geometry() == "580x60+400+300"
    finally:
        app.destroy()


def test_overlay_state_lines_and_title_are_remembered():
    from ahenk.core.i18n import set_ui_lang

    config.save_preferences(ui_lang="en")
    app = App()
    try:
        assert app._overlay is None
        app.toggle_overlay()
        assert app._overlay.title() == "Subtitle"
        app._write_pane(app.trans, "bir iki üç dört " * 40)
        for lines in (3, 1):
            app._set_overlay_lines(lines)
            assert app.overlay_label.cget("text").count("\n") == lines - 1
        app._set_overlay_lines(2)
        app._do_save_user_prefs()
    finally:
        app.destroy()
    app = App()
    try:
        assert app._overlay is not None and app.overlay_lines == 2
        app.toggle_overlay()
        app._do_save_user_prefs()
        assert config.load().overlay_open is False
    finally:
        set_ui_lang("tr")
        app.destroy()


def test_overlay_hides_after_silence_and_returns_with_new_text():
    app = App()
    try:
        app.toggle_overlay()
        app._extend_overlay("merhaba")
        assert app._overlay_hide_id is None  # Varsayılan: kapalı.
        app._set_overlay_hide(5)
        assert app._overlay_hide_id is not None
        app._overlay_controls_visible = True
        app._hide_idle_overlay()
        assert app._overlay.state() == "normal"
        app._overlay_controls_visible = False
        app._hide_idle_overlay()
        assert app._overlay.state() == "withdrawn"
        app._extend_overlay("yeniden")
        assert app._overlay.state() == "normal"
        assert app.overlay_label.cget("text") == "yeniden"
    finally:
        app.destroy()


def test_overlay_fills_each_line_before_moving_to_the_next():
    """Kısa çeviriler aynı satırda birikir; dolunca yalnız en üstteki satır kayar."""
    app = App()
    try:
        app.toggle_overlay()
        app._set_overlay_lines(1)
        app._resize_overlay(734, app._overlay_height(3))  # Yükseklik elle büyütülmüş, ayar hâlâ 1.
        font, avail = app._get_overlay_font(), app._overlay_wrap_width(734)
        for part in ("Merhaba.", "\n", "Hoş geldiniz.", "\n", "O anlatacak."):
            app._write_pane(app.trans, part)
        assert app.overlay_label.cget("text") == "Merhaba. Hoş geldiniz. O anlatacak."

        shown = [app.overlay_label.cget("text").split("\n")]
        for i in range(400):
            app._write_pane(app.trans, "\n" if i % 7 == 6 else f" sözcük{i}")
            shown.append(app.overlay_label.cget("text").split("\n"))
        rolled = 0
        for before, after in zip(shown, shown[1:], strict=False):
            assert len(after) <= 3 and all(font.measure(line) <= avail for line in after)
            if after[:len(before) - 1] == before[:-1] and after[len(before) - 1].startswith(before[-1]):
                continue  # Son satır uzadı veya yeni satır açıldı.
            assert after[:-1] == before[1:]
            rolled += 1
        assert rolled > 5 and len(shown[-1]) == 3
        assert len(app._overlay_text) < 3000

        app._close_overlay()
        app._build_overlay()
        assert app.overlay_label.cget("text").endswith("sözcük399")
    finally:
        app.destroy()


def test_overlay_breaks_text_without_spaces_and_very_long_words():
    app = App()
    try:
        app.toggle_overlay()
        app._set_overlay_lines(3)
        font, avail = app._get_overlay_font(), int(str(app.overlay_label.cget("wraplength")))
        for text in ("これは長い字幕です。" * 12, "a" * 200):
            app._overlay_text = ""
            app._extend_overlay(text)
            lines = app.overlay_label.cget("text").split("\n")
            assert 1 < len(lines) <= 3 and all(font.measure(line) <= avail for line in lines)
            assert "".join(lines) == text[-len("".join(lines)):]
    finally:
        app.destroy()


def test_overlay_uses_one_wrap_width():
    app = App()
    try:
        app.toggle_overlay()
        app._overlay.update_idletasks()
        width = app._overlay.winfo_width()
        built = int(str(app.overlay_label.cget("wraplength")))
        app._resize_overlay(width, app._overlay.winfo_height())
        assert built == int(str(app.overlay_label.cget("wraplength"))) == app._overlay_wrap_width(width)
    finally:
        app.destroy()


def test_overlay_pointer_is_checked_rarely_when_far_and_never_while_hidden(monkeypatch):
    app = App()
    try:
        if app._overlay is None:
            app.toggle_overlay()
        app.update()
        pop = app._overlay
        delays = []
        real_after = pop.after
        x, y = pop.winfo_rootx() + 5, pop.winfo_rooty() + 5
        with monkeypatch.context() as patch:
            patch.setattr(pop, "after", lambda ms, *a: delays.append(ms) or real_after(ms, *a))
            for position in ((x, y), (x - 5000, y)):
                patch.setattr(pop, "winfo_pointerxy", lambda position=position: position)
                app._poll_overlay_pointer()
            assert delays == [50, 250]
            app._hide_idle_overlay()
            app._poll_overlay_pointer()
            assert app._overlay_pointer_after_id is None
            app._reveal_overlay()
            assert app._overlay_pointer_after_id is not None
    finally:
        app.destroy()
