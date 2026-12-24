"""ctypes ile COM çağrılarının ortak parçaları."""

from __future__ import annotations

import contextlib
import ctypes as ct
import uuid

CALL = getattr(ct, "WINFUNCTYPE", ct.CFUNCTYPE)
HRESULT = ct.c_int32
CLSCTX_ALL = 23
CLSID_DEVICE_ENUMERATOR = "BCDE0395-E52F-467C-8E3D-C4579291692E"
IID_DEVICE_ENUMERATOR = "A95664D2-9614-4F35-A746-DE8DB63617E6"


class GUID(ct.Structure):
    _fields_ = [
        ("Data1", ct.c_uint32),
        ("Data2", ct.c_uint16),
        ("Data3", ct.c_uint16),
        ("Data4", ct.c_ubyte * 8),
    ]


def guid(value: str) -> GUID:
    return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


def check(result: int, operation: str) -> None:
    if result < 0:
        code = result & 0xFFFFFFFF
        raise OSError(f"{operation} failed (HRESULT 0x{code:08X}): {ct.FormatError(code).strip()}")


def method(pointer, index: int, result, *arguments):
    """Arayüzün sanal tablosundaki ``index`` numaralı yöntem."""
    vtable = ct.cast(pointer, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
    return CALL(result, ct.c_void_p, *arguments)(vtable[index])


def release(pointer) -> None:
    if pointer:
        with contextlib.suppress(OSError):  # Temizlik, asıl hatanın yerini almasın.
            method(pointer, 2, ct.c_uint32)(pointer)
