"""Pencereleri ve toplu değişiklikleri ekrana tek karede çıkarır.

Tk'de her etiket, düğme ve çerçeve ayrı bir Windows penceresidir; hepsi sırayla ve
doğrudan ekrana boyanır. Araya önlem konmazsa kullanıcı önce boş zemini, sonra
kutuları, sonra yazıları görür. Buradaki üç yol yarım kareyi hiç göstermez:

* ``reveal``  – yeni pencere, tamamı boyanana kadar DWM'de gizli tutulur.
* ``conceal`` – kapanan pencere, parçaları tek tek silinmeden önce gizlenir.
* ``steady``  – açık pencerede (sekme, tema, dil) son görüntü bir perdede durur;
  altındaki değişiklik bitince perde kalkar.
"""

from __future__ import annotations

import contextlib
import functools
import os
import time
import tkinter as tk
from types import SimpleNamespace

from ahenk.core.logger import log_ignored

_DWMWA_CLOAK = 13
_PAINT_LIMIT_S = 0.6  # Kendini yineleyen bir boyama arayüzü kilitlemesin.


@functools.lru_cache(maxsize=1)
def _api() -> SimpleNamespace | None:
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes as w

        user32, gdi32, dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("dwmapi")
        i, handle = ctypes.c_int, ctypes.c_void_p
        for function, result, arguments in (
            (user32.GetAncestor, handle, (w.HWND, w.UINT)),
            (user32.GetWindowRect, w.BOOL, (w.HWND, ctypes.POINTER(w.RECT))),
            (user32.IsWindowVisible, w.BOOL, (w.HWND,)),
            (user32.IsIconic, w.BOOL, (w.HWND,)),
            (user32.GetDC, handle, (w.HWND,)),
            (user32.ReleaseDC, i, (w.HWND, handle)),
            (user32.CreateWindowExW, handle, (
                w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, i, i, i, i, w.HWND, handle, handle, handle,
            )),
            (user32.DestroyWindow, w.BOOL, (w.HWND,)),
            (user32.SendMessageW, ctypes.c_ssize_t, (w.HWND, w.UINT, w.WPARAM, handle)),
            (user32.SetWindowPos, w.BOOL, (w.HWND, w.HWND, i, i, i, i, w.UINT)),
            (user32.UpdateWindow, w.BOOL, (w.HWND,)),
            (gdi32.CreateCompatibleDC, handle, (handle,)),
            (gdi32.CreateCompatibleBitmap, handle, (handle, i, i)),
            (gdi32.SelectObject, handle, (handle, handle)),
            (gdi32.BitBlt, w.BOOL, (handle, i, i, i, i, handle, i, i, w.DWORD)),
            (gdi32.DeleteObject, w.BOOL, (handle,)),
            (gdi32.DeleteDC, w.BOOL, (handle,)),
            (gdi32.GdiFlush, w.BOOL, ()),
            (dwm.DwmSetWindowAttribute, ctypes.c_long, (w.HWND, w.DWORD, handle, w.DWORD)),
            (dwm.DwmFlush, ctypes.c_long, ()),
        ):
            function.restype, function.argtypes = result, list(arguments)
        return SimpleNamespace(ctypes=ctypes, wintypes=w, user32=user32, gdi32=gdi32, dwm=dwm)
    except (OSError, AttributeError) as exc:
        log_ignored(exc, "atomic paint")
        return None


def _hwnd(win) -> int:
    """Tk penceresinin başlık çubuğunu da taşıyan gerçek üst penceresi."""
    child = win.winfo_id()
    return _api().user32.GetAncestor(child, 2) or child  # GA_ROOT


def _cloak(win, on: bool) -> bool:
    """Pencereyi ekrandan kaldırır ama Windows onu boyamayı ve odaklamayı sürdürür."""
    api = _api()
    if api is None:
        return False
    value = api.ctypes.c_int(on)
    return not api.dwm.DwmSetWindowAttribute(
        _hwnd(win), _DWMWA_CLOAK, api.ctypes.byref(value), api.ctypes.sizeof(value)
    )


def flush(win) -> None:
    """Bekleyen yerleşim ve boyamayı bitirir; zamanlayıcı ve kuyruk işi çalıştırmaz."""
    import _tkinter

    flags = _tkinter.DONT_WAIT | _tkinter.WINDOW_EVENTS | _tkinter.IDLE_EVENTS
    deadline = time.perf_counter() + _PAINT_LIMIT_S
    while time.perf_counter() < deadline and win.tk.dooneevent(flags):
        pass


def reveal(win, show=None) -> None:
    """Gizli pencereyi, bütün içeriği boyanmış olarak tek karede gösterir."""
    cloaked = False
    try:
        win.update_idletasks()  # Üst pencere ancak yerleşimden sonra kesinleşir.
        cloaked = _cloak(win, True)
        (show or win.deiconify)()
        flush(win)
    finally:
        # Boyama sırasında işlenen bir tuş pencereyi kapatmış olabilir.
        with contextlib.suppress(tk.TclError):
            if cloaked and win.winfo_exists():
                _cloak(win, False)


def conceal(win) -> None:
    """Pencere yok edilirken içindekilerin tek tek silindiği görünmesin."""
    with contextlib.suppress(tk.TclError):
        if win.winfo_exists() and win.winfo_viewable():
            _cloak(win, True)


class _Curtain:
    """Bir pencerenin ekrandaki son görüntüsünü onun tam üstünde tutan geçici pencere."""

    def __init__(self, hwnd: int):
        api = _api()
        user32, gdi32 = api.user32, api.gdi32
        rect = api.wintypes.RECT()
        user32.GetWindowRect(hwnd, api.ctypes.byref(rect))
        x, y, width, height = rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        self._bitmap = self.hwnd = None
        screen = user32.GetDC(None)
        memory = gdi32.CreateCompatibleDC(screen)
        try:
            self._bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
            previous = gdi32.SelectObject(memory, self._bitmap)
            # Görüntü ekrandan alınır: üstte başka pencere varsa perdede o da aynen durur.
            copied = gdi32.BitBlt(memory, 0, 0, width, height, screen, x, y, 0x00CC0020)  # SRCCOPY
            gdi32.SelectObject(memory, previous)
        finally:
            gdi32.DeleteDC(memory)
            user32.ReleaseDC(None, screen)
        if not (self._bitmap and copied):
            self.close()
            raise OSError("screen copy failed")
        # TOPMOST | TOOLWINDOW | NOACTIVATE; POPUP | SS_BITMAP. STATIC tıklamayı alttakine bırakır.
        # Sahibi yoktur: öne gelirken sahibini de çekseydi, onun gölgesi iki kez görünürdü.
        self.hwnd = user32.CreateWindowExW(
            0x08000088, "STATIC", None, 0x8000000E, x, y, width, height, None, None, None, None
        )
        if not self.hwnd:
            self.close()
            raise OSError("curtain window failed")
        user32.SendMessageW(self.hwnd, 0x0172, 0, self._bitmap)  # STM_SETIMAGE

    def show(self) -> None:
        user32 = _api().user32
        # TOPMOST; NOSIZE | NOMOVE | NOACTIVATE | SHOWWINDOW
        user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x0053)
        user32.UpdateWindow(self.hwnd)

    def close(self) -> None:
        api = _api()
        hwnd, self.hwnd = self.hwnd, None
        bitmap, self._bitmap = self._bitmap, None
        if hwnd:
            api.user32.DestroyWindow(hwnd)
        if bitmap:
            api.gdi32.DeleteObject(bitmap)


_curtained = False


def _drop_curtains(windows) -> list[_Curtain]:
    api = _api()
    if api is None:
        return []
    curtains: list[_Curtain] = []
    try:
        for win in windows:
            if win is None or not win.winfo_exists() or not win.winfo_viewable():
                continue
            hwnd = _hwnd(win)
            if api.user32.IsWindowVisible(hwnd) and not api.user32.IsIconic(hwnd):
                curtains.append(_Curtain(hwnd))
        for curtain in curtains:
            curtain.show()
        if curtains:
            api.dwm.DwmFlush()  # Perde ekrana çıkmadan altındakine dokunulmaz.
    except (OSError, tk.TclError) as exc:
        log_ignored(exc, "paint curtain")
    return curtains


@contextlib.contextmanager
def steady(app, *windows):
    """Blok içindeki değişiklikler ``windows`` üzerinde tek karede görünür.

    Pencere verilmezse uygulamanın bütün açık pencereleri kapsanır. İç içe
    kullanılabilir; yalnız en dıştaki perde açar.
    """
    global _curtained
    if _curtained:
        yield
        return
    if not windows:
        windows = (app, *(child for child in app.winfo_children() if isinstance(child, tk.Toplevel)))
    _curtained = True
    curtains = []
    try:
        curtains = _drop_curtains(windows)
        yield
    finally:
        try:
            if curtains:
                with contextlib.suppress(tk.TclError):
                    flush(app)
                _api().gdi32.GdiFlush()
        finally:
            for curtain in curtains:
                curtain.close()
            _curtained = False


def steadily(method):
    """Uygulama yöntemini ``steady`` içinde çalıştırır."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with steady(self):
            return method(self, *args, **kwargs)

    return wrapper
