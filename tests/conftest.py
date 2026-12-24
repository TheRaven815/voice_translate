"""Global pytest fixtures for test isolation."""

import gc
import os
import tempfile

# Testten sonra süren bir thread de kullanıcının gerçek günlüğüne yazmasın.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="ahenk-tests-")

# Pencere açılmadan, yani tkinter yüklenmeden önce: testler kullanıcının ekranında
# değil, görünmez bir masaüstünde çalışır. Pencereleri görmek için AHENK_SHOW_TESTS=1.
if os.name == "nt" and not os.environ.get("AHENK_SHOW_TESTS"):
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.CreateDesktopW.restype = wintypes.HANDLE
    _user32.CreateDesktopW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    ]
    _user32.SetThreadDesktop.argtypes = [wintypes.HANDLE]
    _desktop = _user32.CreateDesktopW("ahenk-tests", None, None, 0, 0x10000000, None)  # GENERIC_ALL
    if _desktop:
        _user32.SetThreadDesktop(_desktop)

import numpy  # noqa: E402, F401 - pytest.approx, başka thread'de yarım yüklenmiş numpy görmesin.
import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def isolate_test_environment(tmp_path, monkeypatch):
    """G02: Tüm testlerde gerçek kullanıcı config ve API anahtarı ortamını izole et."""
    sandbox_config = tmp_path / "sandbox_config.json"
    monkeypatch.setenv("AHENK_CONFIG", str(sandbox_config))
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(sandbox_config))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr("ahenk.core.logger.config_dir", lambda: tmp_path)  # Günlük ve geçmiş de gerçek klasöre yazılmasın.
    yield
    # Tkinter Variable/PhotoImage döngüsel referanslarını ana thread'de temizle;
    # aksi halde arka plan thread'lerindeki GC Tcl_Panic (0x80000003) üretir.
    gc.collect()
