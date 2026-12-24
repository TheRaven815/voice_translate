"""Windows ses aygıtlarının takılmasını, çıkmasını ve varsayılan değişimini bildirir."""

from __future__ import annotations

import ctypes as ct
import sys

from ahenk.core.logger import log_ignored
from ahenk.system.win_com import (
    CALL,
    CLSCTX_ALL,
    CLSID_DEVICE_ENUMERATOR,
    GUID,
    HRESULT,
    IID_DEVICE_ENUMERATOR,
    check,
    guid,
    method,
    release,
)

_E_NOINTERFACE = -2147467262
_IIDS = {
    bytes(guid("00000000-0000-0000-C000-000000000046")),  # IUnknown
    bytes(guid("7991EEC9-7E89-4D85-8390-6C703CEC60C0")),  # IMMNotificationClient
}

_TYPES = (
    ("QueryInterface", CALL(HRESULT, ct.c_void_p, ct.POINTER(GUID), ct.POINTER(ct.c_void_p))),
    ("AddRef", CALL(ct.c_uint32, ct.c_void_p)),
    ("Release", CALL(ct.c_uint32, ct.c_void_p)),
    ("OnDeviceStateChanged", CALL(HRESULT, ct.c_void_p, ct.c_void_p, ct.c_uint32)),
    ("OnDeviceAdded", CALL(HRESULT, ct.c_void_p, ct.c_void_p)),
    ("OnDeviceRemoved", CALL(HRESULT, ct.c_void_p, ct.c_void_p)),
    ("OnDefaultDeviceChanged", CALL(HRESULT, ct.c_void_p, ct.c_int32, ct.c_int32, ct.c_void_p)),
    # PROPERTYKEY 20 bayttır; 64 bit Windows'ta değer olarak değil adresle geçer.
    ("OnPropertyValueChanged", CALL(HRESULT, ct.c_void_p, ct.c_void_p, ct.c_void_p)),
)


class _VTable(ct.Structure):
    _fields_ = list(_TYPES)


class _Client(ct.Structure):
    _fields_ = [("vtable", ct.POINTER(_VTable))]


class DeviceWatch:
    """Aygıt değiştikçe ``on_change`` çağırır; çağrı bir Windows thread'inden gelir.

    Aynı thread'de açılıp kapatılmalıdır.
    """

    def __init__(self, on_change):
        if sys.platform != "win32" or sys.maxsize <= 2**32:
            raise OSError("Device notifications need 64-bit Windows")
        self._on_change = on_change
        self._enumerator = ct.c_void_p()
        handlers = {
            "QueryInterface": self._query,
            # Nesneyi close()'a dek bu sınıf yaşatır; sayaç tutmaya gerek yok.
            "AddRef": lambda _this: 1,
            "Release": lambda _this: 1,
            "OnDefaultDeviceChanged": lambda _this, _flow, role, _id: self._notify() if role == 0 else 0,
            "OnPropertyValueChanged": lambda *_args: 0,
        }
        self._vtable = _VTable(*(kind(handlers.get(name, self._notify)) for name, kind in _TYPES))
        self._client = _Client(ct.pointer(self._vtable))
        self._ole = ct.WinDLL("ole32")
        # Tk'nin değil, bu thread'in dairesi: MTA'da bildirim için ileti döngüsü gerekmez.
        self._initialized = self._ole.CoInitializeEx(None, 0) >= 0
        try:
            check(self._ole.CoCreateInstance(
                ct.byref(guid(CLSID_DEVICE_ENUMERATOR)), None, CLSCTX_ALL,
                ct.byref(guid(IID_DEVICE_ENUMERATOR)), ct.byref(self._enumerator),
            ), "CoCreateInstance(MMDeviceEnumerator)")
            check(self._registration(6), "RegisterEndpointNotificationCallback")
        except OSError:
            self._release()
            raise

    def _registration(self, index: int) -> int:
        return method(self._enumerator, index, HRESULT, ct.c_void_p)(self._enumerator, ct.byref(self._client))

    @staticmethod
    def _query(this, iid, out) -> int:
        known = bytes(iid.contents) in _IIDS
        out[0] = this if known else None
        return 0 if known else _E_NOINTERFACE

    def _notify(self, *_args) -> int:
        try:
            self._on_change()
        except Exception as exc:  # Python hatası COM çağrısını geçemez.
            log_ignored(exc, "device change notification")
        return 0

    def _release(self) -> None:
        release(self._enumerator)
        self._enumerator = ct.c_void_p()
        if self._initialized:
            self._initialized = False
            self._ole.CoUninitialize()

    def close(self) -> None:
        if self._enumerator:
            self._registration(7)  # Süren bildirimler bitene dek bekler.
            self._release()
