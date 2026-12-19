"""Global pytest fixtures for test isolation."""

import gc

import pytest


@pytest.fixture(autouse=True)
def isolate_test_environment(tmp_path, monkeypatch):
    """G02: Tüm testlerde gerçek kullanıcı config ve API anahtarı ortamını izole et."""
    sandbox_config = tmp_path / "sandbox_config.json"
    monkeypatch.setenv("AHENK_CONFIG", str(sandbox_config))
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(sandbox_config))
    yield
    # Tkinter Variable/PhotoImage döngüsel referanslarını ana thread'de temizle;
    # aksi halde arka plan thread'lerindeki GC Python 3.12'de Tcl_Panic (0x80000003) üretir.
    gc.collect()
