"""Katmanlar arasında paylaşılan hata türleri."""

from __future__ import annotations


class AudioDeviceError(RuntimeError):
    """Ses aygıtı açılamadı veya durdu; iletisi geçerli arayüz dilindedir."""
