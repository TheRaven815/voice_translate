"""Çeviri çalarken kaynağın sesini kısma."""

from __future__ import annotations

import tkinter as tk

from ahenk.audio.source_mute import DUB_BACKGROUND, DubPlan, source_capture_gain
from ahenk.core.i18n import t
from ahenk.core.logger import log_exception, log_ignored


class DubbingMixin:
    """App sınıfının parçası."""

    def _sync_source_dub(self, *, quiet_log: bool = False) -> None:
        """Çeviri sesi duyulurken kaynağı sustur; aksi halde eski haline döndür."""
        dub = getattr(self, "_source_dub", None)
        if dub is None:
            return
        running = self._worker_alive() and not self._stopping.is_set()
        output = source = None
        if running:
            output = self._resolve_output_device()
            source = self._resolve_input_device()
        mute = bool(getattr(self, "dub_mute_source", False))
        bed_gain = self._clamp_bed_gain(getattr(self, "dub_background_gain", DUB_BACKGROUND))
        # %100 katı 1: dokunmamak ile aynı. Tutmak, kullanıcının kendi sesini geri çeker.
        background = (
            bool(getattr(self, "dub_background", False)) and not mute and bed_gain < 0.995
        )
        enabled = bool(
            (mute or background)
            and running
            and output is not None
            and not getattr(self, "translation_muted", False)
        )
        try:
            armed_plan = dub.preview(
                source, output, enabled=enabled, gain=bed_gain if background else None,
            )
        except Exception as exc:
            self._announce_dub_failure(exc)
            return
        loop_obj = getattr(self, "loop_obj", None)
        set_exclude = getattr(loop_obj, "set_dub_exclude", None)
        set_capture_gain = getattr(loop_obj, "set_capture_gain", None)
        is_playing_fn = getattr(loop_obj, "is_playing_audio", None)
        # Bağlantı yokken çeviri gelmez; kaynak dakikalarca kısık kalmasın.
        paused = bool(getattr(self, "_paused", False)) or self._reconnect is not None or bool(
            getattr(loop_obj, "is_paused", False)
        )
        dynamic = bool(getattr(self, "dub_ducking", True)) and callable(is_playing_fn)
        if paused:
            active_now = False
        elif enabled and dynamic:
            try:
                active_now = bool(is_playing_fn())
            except Exception as exc:
                log_ignored(exc, "dub playback state")
                active_now = False
        else:
            active_now = enabled
        self._dub_speech_active = bool(active_now)
        effective_plan = (
            armed_plan if active_now else DubPlan("idle", note=armed_plan.note)
        )
        results = self.log_queue

        def _apply() -> None:
            try:
                # Aynı hoparlörde kendi sürecimizi dışlayan yakalama tüm oturum boyunca
                # açık kalır; cümle aralarında kayıt akışı yeniden başlatılmaz.
                if armed_plan.action == "mute_other_sessions" and set_exclude is not None:
                    set_exclude(True)
                dub.engage(effective_plan)
                if set_capture_gain is not None:
                    set_capture_gain(source_capture_gain(effective_plan))
                if armed_plan.action != "mute_other_sessions" and set_exclude is not None:
                    set_exclude(False)
            except Exception as exc:
                if set_capture_gain is not None:
                    set_capture_gain(1.0)
                if set_exclude is not None:
                    set_exclude(False)
                results.put(("dub_failed", exc))
                dub.release()

        self._dub_worker.submit(_apply)
        if not quiet_log:
            self._announce_dub(armed_plan)

    def _release_source_dub(self) -> None:
        loop_obj = getattr(self, "loop_obj", None)
        set_capture_gain = getattr(loop_obj, "set_capture_gain", None)
        set_exclude = getattr(loop_obj, "set_dub_exclude", None)
        dub = self._source_dub

        def _apply() -> None:
            if set_capture_gain is not None:
                set_capture_gain(1.0)
            if set_exclude is not None:
                set_exclude(False)
            if dub is not None:
                dub.release()

        self._dub_worker.submit(_apply)
        self._announce_dub(DubPlan())

    def _restore_source_audio(self) -> None:
        """Kapanış: kaynağın sesi geri gelmeden süreç bitmesin."""
        self._release_source_dub()
        self._dub_worker.close()

    def _announce_dub(self, plan: DubPlan) -> None:
        log = getattr(self, "log", None)
        if log is None:
            return
        try:
            if not int(log.winfo_exists()):
                return
        except tk.TclError:
            return
        signature = (
            plan.action, plan.note, plan.root_pid, plan.endpoint_id, plan.gain is not None,
        )
        if signature == getattr(self, "_dub_logged", None):
            return
        self._dub_logged = signature
        if plan.action == "idle":
            if getattr(self, "_dub_was_active", False):
                self._append(f"[bilgi] {t('dub_restored')}\n")
            self._dub_was_active = False
            if plan.note == "same_speakers" and (
                getattr(self, "dub_mute_source", False) or getattr(self, "dub_background", False)
            ):
                self._append(f"[bilgi] {t('dub_same_speakers')}\n")
            return
        self._dub_was_active = True
        bed = plan.gain is not None
        key = {
            "mute_process": "dub_bed_app" if bed else "dub_muted_app",
            "mute_endpoint": "dub_bed_endpoint" if bed else "dub_muted_endpoint",
            "mute_other_sessions": "dub_bed_sessions" if bed else "dub_muted_sessions",
        }.get(plan.action)
        if key:
            extra = ""
            if bed and plan.gain is not None:
                extra = f" ({int(round(float(plan.gain) * 100))}%)"
            self._append(f"[bilgi] {t(key)}{extra}\n")

    def _announce_dub_failure(self, exc: BaseException) -> None:
        log_exception(exc, "source dub")
        if hasattr(self, "log"):
            self._append(f"[uyarı] {t('dub_failed')}: {exc}\n")

    @staticmethod
    def _clamp_bed_gain(value) -> float:
        try:
            gain = float(value)
        except (TypeError, ValueError):
            return DUB_BACKGROUND
        if gain != gain:
            return DUB_BACKGROUND
        return max(0.0, min(1.0, gain))
