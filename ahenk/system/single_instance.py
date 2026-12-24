"""Windows tek örnek kilidi.

İkinci masaüstü başlatması yeni pencere açmaz; açık olanı öne getirir.
Güncelleme yardımcısı ve CLI bu kilidi kullanmaz.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

MUTEX_NAME = "Local\\eneseliagir.ahenk.single-instance"
EVENT_NAME = "Local\\eneseliagir.ahenk.activate-event"
_ERROR_ALREADY_EXISTS = 183
_GA_ROOT = 2
_SW_RESTORE = 9
_HWND_TOP = 0
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
ASFW_ANY = 0xFFFFFFFF
_WAIT_OBJECT_0 = 0

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.SetEvent.argtypes = [wintypes.HANDLE]
kernel32.SetEvent.restype = wintypes.BOOL
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
user32.AllowSetForegroundWindow.restype = wintypes.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL


class SingleInstance:
    """Named mutex. Sahip süreç kapanınca kilit serbest kalır."""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self.handle: int | None = None
        self.acquired = False

    def acquire(self) -> bool:
        if os.name != "nt":
            self.acquired = True
            return True
        handle = kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        already = ctypes.get_last_error() == _ERROR_ALREADY_EXISTS
        self.handle = handle
        self.acquired = not already
        if already:
            self.close()
        return self.acquired

    def close(self) -> None:
        handle = self.handle
        self.handle = None
        self.acquired = False
        if handle:
            kernel32.CloseHandle(handle)


class ActivateSignal:
    """Adlandırılmış olay: ikinci süreç kurar, ilk sürecin arayüzü yoklar.

    Thread mesajı kullanılmaz; Tk'nin kendi mesaj döngüsü onu yutar. Olay, arayüz
    hazır olmadan kurulsa bile ilk yoklamaya kadar kurulu kalır.
    """

    def __init__(self, name: str | None = None) -> None:
        self.name = EVENT_NAME if name is None else name
        self.handle: int | None = None

    def open(self) -> bool:
        if os.name != "nt":
            return False
        # Otomatik sıfırlanan olay: her istek yalnız bir kez okunur.
        self.handle = kernel32.CreateEventW(None, False, False, self.name) or None
        return self.handle is not None

    def signal(self) -> bool:
        return bool(self.handle and kernel32.SetEvent(self.handle))

    def consume(self) -> bool:
        return bool(self.handle and kernel32.WaitForSingleObject(self.handle, 0) == _WAIT_OBJECT_0)

    def close(self) -> None:
        handle, self.handle = self.handle, None
        if handle:
            kernel32.CloseHandle(handle)


def root_hwnd(widget_id: int) -> int:
    return int(user32.GetAncestor(widget_id, _GA_ROOT) or widget_id)


def allow_activation() -> None:
    """Yeni başlatılan süreç, öne geçme iznini açık olan Ahenk'e devreder."""
    if os.name != "nt":
        return
    user32.AllowSetForegroundWindow(ASFW_ANY)


def bring_to_front(hwnd: int) -> bool:
    """Simge durumundan çıkar, Z sırasının tepesine al, odak ver."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, _SW_RESTORE)
    user32.ShowWindow(hwnd, _SW_RESTORE)
    user32.SetWindowPos(hwnd, _HWND_TOP, 0, 0, 0, 0, _SWP_NOMOVE | _SWP_NOSIZE)
    user32.BringWindowToTop(hwnd)

    foreground = user32.GetForegroundWindow()
    foreground_thread = wintypes.DWORD()
    if foreground:
        user32.GetWindowThreadProcessId(foreground, ctypes.byref(foreground_thread))
    current_thread = kernel32.GetCurrentThreadId()
    attached = False
    if foreground and foreground_thread.value and foreground_thread.value != current_thread:
        attached = bool(user32.AttachThreadInput(current_thread, foreground_thread.value, True))
    try:
        return bool(user32.SetForegroundWindow(hwnd))
    finally:
        if attached:
            user32.AttachThreadInput(current_thread, foreground_thread.value, False)


def claim_or_activate() -> tuple[SingleInstance, ActivateSignal] | None:
    """Kilit alındıysa (kilit, sinyal) döndür. Alınamadıysa mevcut örneği uyar, None dön."""
    lock = SingleInstance()
    signal = ActivateSignal()
    # Olay kilitten önce açılır: kilidi tutan süreçte olay kesin vardır, ikinci
    # sürecin beklemesi veya yeniden denemesi gerekmez.
    signal.open()
    if lock.acquire():
        return lock, signal
    allow_activation()
    signal.signal()
    signal.close()
    return None
