"""Oturum kapalıyken seçili girişten canlı VU seviyesi üreten önizleme izleyicisi."""

from __future__ import annotations

import threading

from ahenk.audio.devices import device_key
from ahenk.core.logger import log_ignored


class _InputPreviewMonitor:
    """Oturum kapalıyken seçili girişten VU seviyesi üretir.

    Kendi daemon thread'inde kısa bloklarla okur; asıl yakalama/çeviri
    hattına dokunmaz. Oturum çalışırken aygıt boşaltılır (set_device(None)),
    böylece ses aygıtı çakışması ve yan etki olmaz. Hatada seviye 0'a
    düşer ve hata günlüğe yazılır, arayüz bozulmaz.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._level: float = 0.0
        self._current = None
        self._pending = None
        self._has_pending: bool = False
        self._stop = threading.Event()
        self._changed = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="input-preview", daemon=True
        )
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        self._changed.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.25)

    def set_device(self, dev) -> None:
        with self._lock:
            if device_key(dev) == device_key(self._current) and not self._has_pending:
                return
            self._pending = dev
            self._has_pending = True
            self._changed.set()
        if dev is not None and not self._stop.is_set():
            self.start()

    def get_level(self) -> float:
        with self._lock:
            return float(self._level)

    def _set_level(self, val: float) -> None:
        with self._lock:
            try:
                v = float(val)
            except (TypeError, ValueError):
                v = 0.0
            self._level = max(0.0, min(1.0, v))

    def _take_pending(self):
        with self._lock:
            if not self._has_pending:
                return None, False
            dev = self._pending
            self._pending = None
            self._has_pending = False
            self._changed.clear()
            self._current = dev
            return dev, True

    def _run(self) -> None:
        delay = 0.25
        while not self._stop.is_set():
            dev, changed = self._take_pending()
            if not changed:
                with self._lock:
                    dev = self._current
                if dev is None:
                    self._set_level(0.0)
                    self._changed.wait()
                    continue
            elif dev is None:
                self._set_level(0.0)
                delay = 0.25
                continue
            try:
                self._inner(dev)
                delay = 0.25
            except Exception as exc:
                log_ignored(exc, "input preview")
                self._set_level(0.0)
                self._changed.wait(min(delay, 2.0))
                delay = min(delay * 2.0, 2.0)
                continue
            if self._stop.is_set():
                break

    def _inner(self, dev) -> None:
        import numpy as np

        from ahenk.audio.capture import CaptureMixin, ensure_discontinuity_suppressed, open_capture_recorder

        ensure_discontinuity_suppressed()
        with open_capture_recorder(dev) as (mic, _rate, block_frames, _channels, _fallback):
            while not self._stop.is_set():
                with self._lock:
                    if self._has_pending:
                        return
                frame = mic.record(numframes=block_frames)
                if frame is None or len(frame) == 0:
                    self._set_level(0.0)
                    continue
                arr = np.asarray(frame, dtype=np.float32)
                mono = arr.mean(axis=1, dtype=np.float32) if arr.ndim > 1 else arr
                rms = float(np.sqrt(np.dot(mono, mono) / len(mono)))
                self._set_level(CaptureMixin._rms_to_level(rms))
