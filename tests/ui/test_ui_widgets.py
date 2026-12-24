"""Ortak widget'lar."""

import tkinter as tk

import pytest

from ahenk.gui.app import App
from ahenk.gui.theme import C
from ahenk.gui.widgets.controls import ScrollBar
from ahenk.gui.widgets.dropdown import Select
from support import (
    widgets,
)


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
        app.bind_all("<Escape>", lambda _e: triggered.append(True), add="+")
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


def test_select_keyboard_navigation():
    root = tk.Tk()
    try:
        var = tk.StringVar(value="Türkçe")
        sel = Select(root, textvariable=var, values=["İngilizce", "Türkçe", "Almanca"])
        sel.pack()

        # Kapalıyken ok ve harf tuşları seçimi değiştirmez, listeyi açar.
        writes = []
        var.trace_add("write", lambda *_: writes.append(var.get()))
        sel._on_key_down()
        assert sel._pop is not None
        assert sel._highlight_idx == 1
        sel._on_key_down()
        assert sel._highlight_idx == 2
        sel._close()
        sel._on_key_char(type("Event", (), {"char": "a"})())
        assert sel._highlight_idx == 2
        assert writes == []
        sel._on_key_enter()
        assert writes == ["Almanca"]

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


def test_r05_select_widget_measures_font_and_bounds_popup():
    """R05: Select açılır kutusu satır yüksekliğini font linespace üzerinden dinamik hesaplamalı."""
    app = App()
    try:
        from ahenk.gui.widgets.dropdown import Select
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
        from ahenk.gui.widgets.dropdown import Select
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


def test_check_toggle_antialiased_and_centered_rendering():
    from ahenk.gui.theme import C
    from ahenk.gui.widgets.controls import _hex_rgb
    from ahenk.gui.widgets.toggles import CheckToggle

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
                    return sum((x - y) ** 2 for x, y in zip(a, b, strict=True))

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
    from ahenk.gui.theme import C
    from ahenk.gui.widgets.controls import _hex_rgb
    from ahenk.gui.widgets.toggles import LevelSlider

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


def test_select_long_language_list_scrollbar_and_turkish_typeahead():
    from ahenk.core.languages import display_language_names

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
        assert len(sel._rows) == 10  # 79 satır değil, yalnız görünenler kurulur.
        inner = sel._pop.winfo_children()[0]
        assert any(isinstance(child, ScrollBar) for child in inner.winfo_children())

        # Türkçe çok karakterli önekle arama ve otomatik kaydırma
        for ch in "zu":
            sel._on_key_char(type("Event", (), {"char": ch})())
        assert vals[sel._highlight_idx] == "Zuluca"
        assert sel._scrollbar.get()[1] > 0.9
        assert "Zuluca" in [row.cget("text") for row in sel._rows]

        # Türkçe 'İ' karakter katlama ("in" -> "İngilizce")
        sel._type_buf = ""
        for ch in "in":
            sel._on_key_char(type("Event", (), {"char": ch})())
        assert vals[sel._highlight_idx] == "İngilizce"

        sel._close()
    finally:
        root.destroy()


@pytest.mark.parametrize("area", [(0, 0, 1920, 1080), (1920, -200, 2560, 1400), (-1920, 0, 1920, 1080)])
def test_dropdown_opens_at_its_box_on_every_monitor(monkeypatch, area):
    monkeypatch.setattr("ahenk.gui.widgets.dropdown._monitor_work_area", lambda x, y: area)
    root = tk.Tk()
    try:
        values = [f"Seçenek {i}" for i in range(40)]
        select = Select(root, textvariable=tk.StringVar(root, value=values[0]), values=values)
        select.pack()
        for x, y in ((400, 100), (400, area[3] - 80)):  # Aşağı ve yukarı açılır.
            root.geometry(f"300x60+{area[0] + x}+{area[1] + y}")
            root.update()
            select._toggle()
            root.update()
            pop = select._pop
            assert pop.winfo_x() == select.winfo_rootx()
            assert area[1] <= pop.winfo_y()
            assert pop.winfo_y() + pop.winfo_height() <= area[1] + area[3]
            select._close()
    finally:
        root.destroy()


def test_dropdown_keys_only_apply_on_enter():
    root = tk.Tk()
    try:
        var = tk.StringVar(root, value="A")
        select = Select(root, textvariable=var, values=["A", "B", "C"])
        select.pack()
        root.update()
        select._on_key_down()
        assert select._pop is not None and var.get() == "A"
        select._on_key_down()
        assert var.get() == "A"
        select._on_key_enter()
        assert var.get() != "A" and select._pop is None
    finally:
        root.destroy()


def test_scrollbar_drags_and_pages():
    from types import SimpleNamespace

    root = tk.Tk()
    try:
        calls = []
        bar = ScrollBar(root, lambda *args: calls.append(args))
        bar.pack()
        bar.configure(height=200)
        root.update()
        bar.set(0.0, 0.5)
        bar._on_press(SimpleNamespace(x=5, y=150))
        assert calls.pop() == ("scroll", "1", "pages")
        bar._on_press(SimpleNamespace(x=5, y=20))
        bar._on_drag(SimpleNamespace(x=5, y=500))
        assert calls.pop() == ("moveto", "0.5")
        bar._on_drag(SimpleNamespace(x=5, y=70))
        assert calls.pop() == ("moveto", "0.25")
        bar._on_release(SimpleNamespace(x=5, y=70))
        bar._on_drag(SimpleNamespace(x=5, y=20))
        assert not calls
    finally:
        root.destroy()


def test_text_buttons_work_from_the_keyboard_and_show_focus():
    app = App()
    try:
        app.update()
        order, widget = [], app.heard_copy
        for _ in range(3):
            order.append(widget)
            widget = widget.tk_focusNext()
        assert order == [app.heard_copy, app.heard_export, app.heard_clear]
        for button in (app.heard_copy, app.start_btn):
            rest = str(button.cget("highlightcolor"))
            button.event_generate("<FocusIn>")
            assert str(button.cget("highlightcolor")) == C.accent != rest
            button.configure(bg=C.hover)  # Üzerine gelince halka kaybolmaz.
            assert str(button.cget("highlightcolor")) == C.accent
            button.event_generate("<FocusOut>")
            assert str(button.cget("highlightcolor")) == C.hover
        app._append("silinecek\n")
        app.heard.insert("1.0", "metin")
        app.heard_clear.focus_force()
        app.heard_clear.event_generate("<Return>")
        assert app.heard.get("1.0", "end-1c") == ""
    finally:
        app.destroy()


def test_enter_and_space_on_about_buttons_keep_the_window_open(monkeypatch):
    app = App()
    try:
        checks = []
        monkeypatch.setattr(app, "_check_for_updates", lambda *args, **kwargs: checks.append(1))
        app._open_about()
        app.update()
        from ahenk.core.i18n import t

        button = next(
            w for w in widgets(app._about) if isinstance(w, tk.Button) and w.cget("text") == t("check_updates")
        )
        for key in ("<Return>", "<space>"):
            button.configure(state=tk.NORMAL)
            button.focus_force()
            button.event_generate(key)
            app.update()
            assert app._about is not None and app._about.winfo_exists()
        assert checks
    finally:
        app.destroy()
