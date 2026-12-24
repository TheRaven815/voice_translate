"""Çeviri oturumu: başlatma, durdurma, duraklatma, yeniden bağlanma ve kısayollar."""

from __future__ import annotations

import math
import sys
import threading
import time
import tkinter as tk

from ahenk.audio.devices import NONE_OUTPUT, is_application_input_label
from ahenk.core.config import parse_glossary
from ahenk.core.i18n import Status, t
from ahenk.core.languages import LANGS, canonical_name, source_code
from ahenk.core.logger import get_logger, log_exception
from ahenk.gui.paint import steady
from ahenk.gui.theme import C, px
from ahenk.system.hotkeys import ShortcutError, parse_shortcut
from ahenk.system.notifications import WindowsNotifier
from ahenk.translation.reconnect import clone_loop_for_retry, format_user_error, run_with_retries

_STATUS_COLORS = {
    Status.READY: "dim",
    Status.CONNECTING: "warn",
    Status.LISTENING: "live",
    Status.LATENCY: "live",
    Status.PAUSED: "warn",
    Status.WAITING: "warn",
    Status.RECONNECTING: "warn",
    Status.RESTARTING: "warn",
    Status.STOPPING: "warn",
    Status.STOPPED: "dim",
    Status.ERROR: "err",
    Status.CHECKING_UPDATES: "warn",
    Status.INSTALLING_UPDATE: "warn",
}


def _create_audio_loop(**kwargs):
    from ahenk.translation.loop import SystemAudioLoop

    return SystemAudioLoop(**kwargs)


class SessionMixin:
    """App sınıfının parçası."""

    def _worker_alive(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def _set_status(self, status: Status, **fields) -> None:
        """Durumu saklar; metin (``fields`` ile) ve renk yalnız gösterilirken üretilir."""
        self._status, self._status_fields = status, fields
        self.status.configure(text=t(status.value).format(**fields))
        self._dot.itemconfigure(self._dot_id, fill=getattr(C, _STATUS_COLORS[status]))

    def _begin_reconnect(self, attempt: int, total: int, retry_at: float) -> None:
        if self._stopping.is_set():
            return
        if self._reconnect is None:
            self.meter.pack_forget()
            self.timer_lbl.pack_forget()
        self._reconnect = (attempt, total, retry_at)
        self._paint_reconnect(force=True)
        self._sync_source_dub(quiet_log=True)

    def _paint_reconnect(self, *, force: bool = False) -> None:
        """Sonraki denemeye kalan süreyi veya süren denemeyi göster."""
        if self._reconnect is None:
            return
        attempt, total, retry_at = self._reconnect
        left = 0 if self._retry_now.is_set() else max(0, math.ceil(retry_at - time.monotonic()))
        if (attempt, left) == self._reconnect_shown and not force:
            return
        self._reconnect_shown = (attempt, left)
        if left:
            self._set_status(Status.WAITING, s=left)
            self.retry_btn.pack(side=tk.RIGHT)
        else:
            self._set_status(Status.RECONNECTING, n=attempt, max=total)
            self.retry_btn.pack_forget()

    def _end_reconnect(self) -> None:
        if self._reconnect is None:
            return
        self._reconnect = self._reconnect_shown = None
        with steady(self, self):
            self.retry_btn.pack_forget()
            self.timer_lbl.pack(side=tk.RIGHT, padx=px((8, 0)))
            self.meter.pack(side=tk.RIGHT, pady=px(2))

    def _retry_connection(self) -> None:
        self._retry_now.set()
        self._paint_reconnect()

    @property
    def is_paused(self) -> bool:
        return bool(getattr(self, "_paused", False))

    def _sync_action_buttons(self, running: bool) -> None:
        paused = bool(running and getattr(self, "_paused", False))
        if hasattr(self, "pause_btn") and self.pause_btn.winfo_exists():
            self.pause_btn.configure(text=t("resume" if paused else "pause"))
            self._paint(self.pause_btn, filled=paused, enabled=running)
        self._paint(self.start_btn, filled=not running, enabled=not running)
        self._paint(self.stop_btn, filled=running and not paused, enabled=running)

    def _set_running(self, running: bool) -> None:
        if not running:
            self._paused = False
        if self.key_entry is not None and self.key_entry.winfo_exists():
            self.key_entry.configure(state=tk.DISABLED if running else tk.NORMAL)
        self._sync_action_buttons(running)
        if not running:
            self._update_meter(0.0)

    def pause_translation(self, *, quiet_log: bool = False) -> None:
        if not self._worker_alive() or self._stopping.is_set():
            return
        if self._paused:
            return
        self._paused = True
        if self.loop_obj is not None and hasattr(self.loop_obj, "pause"):
            self.loop_obj.pause()
        self._sync_action_buttons(True)
        self._set_status(Status.PAUSED)
        self._paint_reconnect(force=True)
        self._sync_source_dub(quiet_log=True)
        if not quiet_log:
            self._append(f"[bilgi] {t('paused_log')}\n")

    def resume_translation(self, *, quiet_log: bool = False) -> None:
        if not self._worker_alive() or self._stopping.is_set():
            return
        if not self._paused:
            return
        self._paused = False
        if self.loop_obj is not None and hasattr(self.loop_obj, "resume"):
            self.loop_obj.resume()
        self._sync_action_buttons(True)
        self._set_status(Status.LISTENING)
        self._paint_reconnect(force=True)
        self._sync_source_dub(quiet_log=True)
        if not quiet_log:
            self._append(f"[bilgi] {t('resumed_log')}\n")

    def toggle_pause(self) -> None:
        if not self._worker_alive() or self._stopping.is_set():
            return
        if self._paused:
            self.resume_translation()
        else:
            self.pause_translation()

    def _toggle_start_stop(self):
        if self.worker is not None and self.worker.is_alive():
            self.stop()
        else:
            self.start()

    def _register_global_hotkeys(self, *, include_pause: bool = False) -> str | None:
        if self._hotkeys is None:
            return None
        if hasattr(self._hotkeys, "set_push_to_talk"):
            self._hotkeys.set_push_to_talk(bool(getattr(self, "push_to_talk", False)))
        shortcuts = {
            "mute": self.mute_shortcut,
            "start_stop": self.start_stop_shortcut,
        }
        if include_pause and self.pause_shortcut.strip():
            shortcuts["pause"] = self.pause_shortcut
        error = self._hotkeys.replace(shortcuts)
        if not error:
            self._pause_bound = shortcuts.get("pause", "")
        return error

    def _restore_global_hotkeys(self) -> str | None:
        error = self._register_global_hotkeys()
        self._sync_pause_hotkey()
        return error

    def _sync_pause_hotkey(self) -> None:
        """Duraklatma kısayolunu yalnız çeviri çalışırken sistemden al."""
        if self._hotkeys is None or self._hotkeys_suspended:
            return
        wanted = self.pause_shortcut.strip() if self._worker_alive() else ""
        if wanted == self._pause_bound:
            return
        error = self._hotkeys.bind("pause", wanted)
        self._pause_bound = "" if error else wanted
        if error and wanted and sys.platform == "win32":
            self._append(f"[uyarı] {t('pause_shortcut_unavailable').format(shortcut=wanted)}\n")

    def _drop_invalid_shortcuts(self) -> None:
        """Eski sürümde kaydedilmiş, artık kabul edilmeyen kısayol diğerlerini engellemesin."""
        for attr in ("mute_shortcut", "start_stop_shortcut", "pause_shortcut"):
            shortcut = getattr(self, attr)
            try:
                if shortcut.strip():
                    parse_shortcut(shortcut)
            except ShortcutError as exc:
                setattr(self, attr, "")
                self._append(f"[uyarı] {shortcut}: {exc}\n")

    def _close_hotkeys(self) -> None:
        if self._hotkeys is not None:
            self._hotkeys.close()
            self._hotkeys = None

    def _handle_hotkey(self, action: str) -> None:
        if action == "mute":
            self._toggle_translation_mute()
        elif action == "start_stop":
            self._toggle_start_stop()
        elif action == "pause":
            self.toggle_pause()
        elif action == "pause_press":
            self.resume_translation(quiet_log=True)
        elif action == "pause_release":
            self.pause_translation(quiet_log=True)

    def _toggle_translation_mute(self) -> None:
        self.translation_muted = not self.translation_muted
        if self.loop_obj is not None:
            self.loop_obj.set_muted(self.translation_muted)
        message = t("translation_muted") if self.translation_muted else t("translation_unmuted")
        self._append(f"[bilgi] {message}\n")
        self._sync_source_dub()

    def restart(self) -> None:
        """Çalışırken ayarları nazikçe yeniden başlatarak uygular."""
        if self.worker is not None and self.worker.is_alive():
            self._pending_restart = True
            self.stop(cancel_restart=False)
        else:
            self._pending_restart = False
            self.start()

    def _on_runtime_pref_change(self, *args):
        if getattr(self, "_resetting_settings", False) or getattr(self, "_translating_ui", False):
            return
        self._save_user_prefs()
        if self.worker is not None and self.worker.is_alive() and not self._stopping.is_set():
            self._cancel_timer("_restart_timer")
            self._restart_timer = self.after(300, self._do_runtime_restart)

    def _do_runtime_restart(self):
        self._restart_timer = None
        if self.worker is not None and self.worker.is_alive() and not self._stopping.is_set():
            self._append(f"[bilgi] {t('runtime_restarting_log')}\n")
            self.restart()

    def start(self, preserve_transcript: bool = False):
        if self.worker is not None and self.worker.is_alive():
            return
        self._pending_restart = False
        api_key = self.key_var.get().strip()
        if not api_key:
            self._refresh_key_notice()
            self._append(f"[hata] {t('enter_api_key_log')}\n")
            self._open_settings()
            if self._status is not Status.ERROR:
                self._set_status(Status.STOPPED)
            return
        source = self._resolve_input_device()
        if source is None:
            if is_application_input_label(self.in_var.get()):
                self._append(f"[hata] {t('application_unavailable')}\n")
                self._set_status(Status.STOPPED)
                return
            self._append(f"[hata] {t('select_valid_input')}\n")
            if self._status is not Status.ERROR:
                self._set_status(Status.STOPPED)
            return
        speaker = self._selected_speaker()
        src = source_code(canonical_name(self.src_var.get()))
        dst = LANGS[canonical_name(self.dst_var.get())]
        if not preserve_transcript:
            # Geçmişi silme; yeni oturum paragraf olarak aşağıdan devam etsin.
            for widget in (self.heard, self.trans):
                if widget.search(r"\S", "1.0", stopindex="end-1c", regexp=True):
                    widget.insert(tk.END, "\n", ("body", "ltr"))
                    widget.see(tk.END)
        if self._timeline_start_time is None:
            self._timeline_start_time = time.time()
        # Önizleme aygıtı bırakır; asıl yakalama tek sahip olarak açılır.
        self._preview.set_device(None)
        self._stopping.clear()
        self._retry_now.clear()
        self._end_reconnect()
        self._detected_source_code = None
        self.session_start_time = time.time()
        self._session_id += 1
        self._loop_kwargs = {
            "src": src,
            "dst": dst,
            "source_mic": source,
            "api_key": api_key,
            "output_speaker": speaker,
            "on_text": self._queue_loop_message,
            "console_input": False,
            "muted": self.translation_muted,
            "volume": 1.0,
            "glossary": parse_glossary(getattr(self, "glossary", "")),
        }
        self.loop_obj = _create_audio_loop(**self._loop_kwargs)
        start_paused = (
            bool(getattr(self, "_paused", False))
            if preserve_transcript
            else (bool(getattr(self, "push_to_talk", False)) and bool(getattr(self, "pause_shortcut", "").strip()))
        )
        self._paused = start_paused
        if start_paused and hasattr(self.loop_obj, "pause"):
            self.loop_obj.pause()
        dest = speaker.name if speaker is not None else NONE_OUTPUT
        src_disp = "auto" if src is None else src
        self._append(f"[bilgi] {source.name} -> {dest} ({src_disp}>{dst})\n")
        self.worker = threading.Thread(target=self._run, args=(self._session_id,), daemon=True)
        self.worker.start()
        self._sync_pause_hotkey()
        self._sync_source_dub()
        self._set_running(True)
        self._set_status(Status.PAUSED if start_paused else Status.CONNECTING)

    def _run(self, session_id: int | None = None):
        if session_id is None:
            session_id = getattr(self, "_session_id", 0)

        def _on_error(root_err: BaseException, renewal: bool) -> None:
            if renewal:
                get_logger().info("Gemini Live bağlantısı planlı yenileniyor: %s", root_err)
            else:
                log_exception(root_err, "Worker loop error")
                self.log_queue.put(f"\n[hata] {format_user_error(root_err)}\n")

        def _on_permanent(_root_err: BaseException) -> None:
            self.log_queue.put(("status", Status.ERROR))
            self.log_queue.put(f"[hata] {t('connection_cannot_establish')}\n")

        def _on_reconnecting(attempt: int, total: int, delay: float) -> None:
            # Planlı yenilemenin yarım saniyelik arası kopma gibi gösterilmesin.
            wait = delay if delay >= 1 else 0
            self.log_queue.put(("reconnecting", attempt, total, time.monotonic() + wait))
            self.log_queue.put(f"[bilgi] {t('reconnecting_log').format(n=attempt, max=total)}\n")

        def _rebuild() -> None:
            if hasattr(self, "_loop_kwargs") and not self._stopping.is_set():
                self.log_queue.put(("transcript_boundary", "", time.time()))
                new_loop = clone_loop_for_retry(
                    self.loop_obj,
                    self._loop_kwargs,
                    _create_audio_loop,
                )
                self.loop_obj = new_loop
                if self._stopping.is_set():
                    new_loop.request_stop()

        def _on_exhausted(_root_err: BaseException) -> None:
            self.log_queue.put(("status", Status.ERROR))
            self.log_queue.put(f"[hata] {t('connection_failed_message')}\n")
            self.log_queue.put(("connection_failed", session_id))

        run_with_retries(
            lambda: self.loop_obj,
            rebuild_loop=_rebuild,
            stopping=self._stopping,
            retry_now=self._retry_now,
            on_error=_on_error,
            on_permanent=_on_permanent,
            on_reconnecting=_on_reconnecting,
            on_exhausted=_on_exhausted,
        )
        self.log_queue.put(("__stopped__", session_id))

    def _on_session_stopped(self, session_id: int) -> None:
        # Kuyruk sıralı: yeni oturumun metni henüz gelmedi, eskisininki burada biter.
        self._finish_transcripts(time.time())
        if session_id != self._session_id:
            return
        self._end_reconnect()
        restart, was_paused = self._pending_restart, self._paused
        self._set_running(False)
        self.worker = None
        self._release_source_dub()
        self.loop_obj = None
        self._sync_preview_device()
        if restart:
            self._pending_restart = False
            self._paused = was_paused
            self.start(preserve_transcript=True)
        elif self._status is not Status.ERROR:
            self._set_status(Status.STOPPED)
        self._sync_pause_hotkey()

    def _close_notifier(self) -> None:
        if self._connection_notifier is not None:
            self._connection_notifier.close()
            self._connection_notifier = None

    def _notify_connection_failure(self) -> None:
        if sys.platform != "win32":
            return
        try:
            if self._connection_notifier is None:
                self._connection_notifier = WindowsNotifier(self.winfo_id())
            if not self._connection_notifier.show(t("connection_failed_title"), t("connection_failed_message")):
                self._append(f"[uyarı] {t('notification_failed')}\n")
        except Exception as exc:
            log_exception(exc, "Windows connection notification error")
            self._append(f"[uyarı] {t('notification_failed')}\n")

    def stop(self, *args, cancel_restart: bool = True):
        if cancel_restart:
            self._pending_restart = False
            self._paused = False
        self._cancel_timer("_restart_timer")
        self._stopping.set()
        self._retry_now.set()  # Yeniden bağlanma beklemesini hemen bitir.
        self._end_reconnect()
        self._release_source_dub()
        self.session_start_time = None
        self._set_timer_text("")
        if self.loop_obj is not None:
            self.loop_obj.request_stop()
        if getattr(self, "_pending_restart", False):
            self._set_status(Status.RESTARTING)
        else:
            self._set_status(Status.STOPPING)
