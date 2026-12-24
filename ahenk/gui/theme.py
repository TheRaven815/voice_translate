"""Arayüz paleti. Yeni ekranlar C ve font ölçeğini kullanır."""

from __future__ import annotations

import os
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

from ahenk.core.logger import log_ignored


_ASSETS = Path(__file__).resolve().parents[1] / "assets"  # Exe içinde de paketin yanında durur.
ICON_ICO = _ASSETS / "ahenk.ico"
ICON_PNG = _ASSETS / "ahenk.png"
ABOUT_LOGO_PNG = _ASSETS / "ahenk-about.png"
APP_ID = "eneseliagir.ahenk"


DARK = {
    "bg": "#111113",
    "rail": "#151517",
    "panel": "#1a1a1d",
    "text": "#ececec",
    "muted": "#9a9aa0",
    "dim": "#63636a",
    "line": "#2a2a2e",
    "hover": "#232327",
    "fill": "#ededed",
    "fill_fg": "#131315",
    "fill_hover": "#ffffff",
    "live": "#6fbf73",
    "warn": "#d0a94f",
    "err": "#d47b7b",
    "select": "#2e2e33",
    "overlay_bg": "#0d0d0f",
    "disabled_bg": "#1c1c1f",
    "accent": "#d4a94e",
}

LIGHT = {
    "bg": "#f6f6f4",
    "rail": "#eeeeeb",
    "panel": "#ffffff",
    "text": "#1b1d20",
    "muted": "#41474e",
    "dim": "#616b76",
    "line": "#d8dce1",
    "hover": "#e4e7ea",
    "fill": "#22262b",
    "fill_fg": "#ffffff",
    "fill_hover": "#363c43",
    "live": "#22753c",
    "warn": "#9a6700",
    "err": "#cf222e",
    "select": "#d9dee4",
    "overlay_bg": "#ffffff",
    "disabled_bg": "#e9ecef",
    "accent": "#8a6414",
}


_scale = 1.0


def set_scale(value: float) -> None:
    """Arayüz ölçeği: 1.0 = 96 DPI (%100). Pencereler kurulmadan önce çağrılır."""
    global _scale
    _scale = max(1.0, float(value))


def ui_scale() -> float:
    return _scale


def px(value):
    """%100 ölçekteki piksel değerini (veya ikilisini) geçerli ölçeğe çevirir."""
    if isinstance(value, tuple):
        return tuple(px(item) for item in value)
    return round(value * _scale)


# Tk karakter sayısı değil piksel tutan boyut seçenekleri.
_SIZE_OPTIONS = {
    "Frame": ("width", "height", "padx", "pady"),
    "Canvas": ("width", "height"),
    "Label": ("padx", "pady", "wraplength", "highlightthickness"),
    "Button": ("padx", "pady", "wraplength", "highlightthickness"),
    "Text": ("padx", "pady", "spacing1", "spacing3"),
}


def rescale_tree(root: tk.Misc, old: float, new: float) -> None:
    """Açık arayüzü ``old`` ölçeğinden ``new`` ölçeğine taşır.

    Değerler önce %100 karşılığına yuvarlanır; pencere monitörler arasında
    gidip geldikçe yuvarlama hatası birikmez. 0 ve 1 (ince çizgi) sabit kalır.
    """

    def length(value):
        if isinstance(value, tuple):  # (sol, sağ) dolgu ikilisi
            return tuple(length(item) for item in value)
        text = str(value)
        if text[-1:].isalpha():  # "10c": Tk'nin varsayılanı; ölçeği kendi uygular.
            return text
        number = round(float(text))
        return number if abs(number) <= 1 else round(round(number / old) * new)

    def font(spec) -> tuple | None:
        parts = root.tk.splitlist(spec)
        try:
            family, size = str(parts[0]), int(str(parts[1]))
        except (IndexError, ValueError):
            return None
        points = size if size > 0 else round(-size * 0.75 / old)
        # Tk, "Segoe UI 9" ölçüsünü ilk ölçekte önbelleğe alır; piksel ölçüsü ver.
        return (family, -round(points * new / 0.75), *map(str, parts[2:]))

    def apply(widget) -> None:
        custom = getattr(widget, "rescale", None)
        if custom is None:
            options = {
                name: length(widget.cget(name)) for name in _SIZE_OPTIONS.get(widget.winfo_class(), ())
            }
            if options:
                widget.configure(**options)
        if "font" in widget.keys() and (scaled := font(widget.cget("font"))):  # noqa: SIM118 - tk.Misc sözlük değildir.
            widget.configure(font=scaled)
        if isinstance(widget, tk.Text):
            for tag in widget.tag_names():
                if (spec := widget.tag_cget(tag, "font")) and (scaled := font(spec)):
                    widget.tag_configure(tag, font=scaled)
        manager = widget.winfo_manager()
        if manager in ("pack", "grid"):
            info = widget.pack_info() if manager == "pack" else widget.grid_info()
            pads = {name: length(info[name]) for name in ("padx", "pady", "ipadx", "ipady")}
            (widget.pack_configure if manager == "pack" else widget.grid_configure)(**pads)
        for child in widget.winfo_children():
            apply(child)
        if custom is not None:
            custom()

    apply(root)


class C:
    current = "dark"
    bg = DARK["bg"]
    rail = DARK["rail"]
    panel = DARK["panel"]
    text = DARK["text"]
    muted = DARK["muted"]
    dim = DARK["dim"]
    line = DARK["line"]
    hover = DARK["hover"]
    fill = DARK["fill"]
    fill_fg = DARK["fill_fg"]
    fill_hover = DARK["fill_hover"]
    live = DARK["live"]
    warn = DARK["warn"]
    err = DARK["err"]
    select = DARK["select"]
    overlay_bg = DARK["overlay_bg"]
    disabled_bg = DARK["disabled_bg"]
    accent = DARK["accent"]

    @classmethod
    def apply_theme(cls, name: str = "dark"):
        theme_name = "light" if name == "light" else "dark"
        cls.current = theme_name
        palette = LIGHT if theme_name == "light" else DARK
        for k, v in palette.items():
            setattr(cls, k, v)


def dark_titlebar(win: tk.Tk, dark: bool = True) -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        if not hwnd:
            hwnd = win.winfo_id()
        val = ctypes.c_int(1 if dark else 0)
        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
        for attr in (20, 19):
            dwm(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
    except (OSError, tk.TclError) as exc:
        log_ignored(exc, "dark title bar")


_app_id_prepared = False

def prepare_app_id() -> None:
    global _app_id_prepared
    if _app_id_prepared or os.name != "nt":
        return
    _app_id_prepared = True
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        try:
            # Monitör başına (v2): farklı ölçekli ekranda pencere bulanıklaşmaz.
            aware = ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            aware = False
        if not aware:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except OSError as exc:
        log_ignored(exc, "DPI awareness")

def apply_icon(win: tk.Tk) -> None:
    # Varsayılan ikon aynı Tk yorumlayıcısındaki yeni pencerelere de uygulanır.
    if win.master is not None:
        return
    if ICON_ICO.is_file():
        try:
            if os.name == "nt":
                win.iconbitmap(default=str(ICON_ICO))
                win._ahenk_icon = ICON_ICO
                return
            win.iconbitmap(str(ICON_ICO))
        except tk.TclError:
            pass
    if ICON_PNG.is_file():
        try:
            img = tk.PhotoImage(master=win, file=str(ICON_PNG))
            win.iconphoto(True, img)
            win._ahenk_icon = img
        except tk.TclError:
            pass


def pick_fonts(root: tk.Tk) -> dict[str, tuple]:
    fams = {f.lower() for f in tkfont.families()}
    ui = "Segoe UI" if "segoe ui" in fams else "Arial"
    mono = next(
        (n for n in ("Cascadia Mono", "Consolas", "Courier New") if n.lower() in fams),
        "Courier",
    )
    return {
        "ui": (ui, 9),
        "brand": (ui, 12, "bold"),
        "body": (ui, 10),
        "log": (mono, 8),
    }
