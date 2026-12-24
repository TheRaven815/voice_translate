"""Güncelleme denetimi, indirme ve kurulumun arayüz tarafı."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

from ahenk.core.i18n import Status, t
from ahenk.core.logger import log_exception
from ahenk.core.meta import __version__
from ahenk.gui.theme import C
from ahenk.update.updater import (
    UpdateCancelled,
    UpdateError,
    UpdateInfo,
    can_self_update,
    check_for_update,
    download_update,
    launch_update_helper,
)


class UpdatesMixin:
    """App sınıfının güncelleme akışı."""

    def _show_update_chip(self, version: str) -> None:
        chip = getattr(self, "_update_chip", None)
        if chip is None:
            return
        chip.configure(text=t("update_available").format(version=version), fg=C.live, bg=C.rail)
        if chip.winfo_manager() != "pack":
            chip.pack(side=tk.RIGHT, fill=tk.Y)

    def _on_update_chip(self) -> None:
        if self._update_cancel is not None:
            self._cancel_update_download()
            return
        info = self._update_info
        if info is None or self._update_check_running or self._update_installing:
            return
        self._open_update_prompt(info)

    def finish_update(self, updated: bool) -> None:
        """Güncelleme sonrası ilk açılışta notların yerini söyler."""
        if updated:
            self._append(f"[bilgi] {t('update_installed_log').format(version=__version__)}\n")

    def _paint_download_progress(self, fraction: float) -> None:
        frac = max(0.0, min(1.0, fraction))
        self._download_fraction = frac
        pct = int(round(frac * 100))
        if hasattr(self, "timer_lbl"):
            self._set_timer_text(f"{pct}%")
        self._update_meter(frac, fill=C.warn)

    def _clear_download_progress(self) -> None:
        self._download_fraction = None
        if hasattr(self, "timer_lbl") and not (
            self.worker is not None and self.worker.is_alive() and self.session_start_time
        ):
            self._set_timer_text("")
        if hasattr(self, "meter"):
            self.meter.itemconfigure(self._meter_bar, fill=C.live)

    def _check_for_updates(self, manual: bool = False) -> None:
        if self._update_check_running or self._update_installing:
            if manual:
                messagebox.showinfo(t("update_title_short"), t("update_already_running"), parent=self)
            return
        if not can_self_update():
            if manual:
                messagebox.showinfo(
                    t("update_title_short"),
                    t("update_onefile_only"),
                    parent=self,
                )
            return
        self._update_check_running = True
        if manual and not (self.worker is not None and self.worker.is_alive()):
            self._set_status(Status.CHECKING_UPDATES)

        log_queue = self.log_queue

        def check() -> None:
            try:
                log_queue.put(("update_result", check_for_update(), manual))
            except UpdateError as exc:
                log_queue.put(("update_error", str(exc), manual))
            except Exception as exc:
                log_exception(exc, "Update check error")
                log_queue.put(("update_error", t("update_check_unexpected"), manual))

        threading.Thread(target=check, name="update-check", daemon=True).start()

    def _handle_update_result(self, info: UpdateInfo | None, *, manual: bool) -> None:
        self._update_check_running = False
        self._update_info = info
        if info is None:
            self._update_chip.pack_forget()
            if manual:
                messagebox.showinfo(
                    t("update_title_short"),
                    t("update_up_to_date").format(version=__version__),
                    parent=self,
                )
            if not (self.worker is not None and self.worker.is_alive()):
                self._set_status(Status.READY)
            return
        self._show_update_chip(info.version)
        if hasattr(self, "about_update_status") and self.about_update_status.winfo_exists():
            self.about_update_status.configure(
                text=t("update_ready_status").format(version=info.version), fg=C.live
            )
        if not self._worker_alive():
            self._set_status(Status.READY)
        if manual:
            self._on_update_chip()

    def _handle_update_error(self, error: str, *, manual: bool) -> None:
        self._update_check_running = False
        cancelled = self._update_cancel is not None and self._update_cancel.is_set()
        if self._update_installing:
            self._reset_update_download()
        if cancelled:
            return
        self._append(f"[hata] {t('update_title_short')}: {error}\n")
        if not (self.worker is not None and self.worker.is_alive()):
            self._set_status(Status.READY)
        if manual:
            messagebox.showerror(t("update_check_failed_title"), error, parent=self)

    def _download_and_install_update(self, info: UpdateInfo) -> None:
        if self._update_installing:
            return
        self._update_installing = True
        self._update_cancel = cancel = threading.Event()
        self._sync_update_chip()
        self._paint_download_progress(0.0)
        self._append(f"[bilgi] {t('update_downloading_log').format(version=info.version)}\n")

        log_queue = self.log_queue
        last_progress = -1

        def on_progress(got: int, total: int) -> None:
            nonlocal last_progress
            frac = 0.0 if total <= 0 else min(1.0, got / total)
            percent = int(round(frac * 100))
            if not cancel.is_set() and percent != last_progress:
                last_progress = percent
                log_queue.put(("update_progress", frac))

        def download() -> None:
            try:
                staged = download_update(info, on_progress=on_progress, cancel=cancel)
                log_queue.put(("update_ready", staged, info))
            except UpdateCancelled:
                log_queue.put(("update_cancelled", None))
            except UpdateError as exc:
                log_queue.put(("update_cancelled", None) if cancel.is_set() else ("update_error", str(exc), True))
            except Exception as exc:
                log_exception(exc, "Update download error")
                log_queue.put(("update_cancelled", None) if cancel.is_set()
                              else ("update_error", t("update_download_unexpected"), True))

        threading.Thread(target=download, name="update-download", daemon=True).start()

    def _cancel_update_download(self) -> None:
        if self._update_cancel is not None:
            self._update_cancel.set()
            self._sync_update_chip()
            self._clear_download_progress()

    def _reset_update_download(self) -> None:
        self._update_cancel = None
        self._update_installing = False
        self._clear_download_progress()
        self._sync_update_chip()

    def _sync_update_chip(self) -> None:
        cancel = self._update_cancel
        if cancel is not None:
            key = "update_cancelling" if cancel.is_set() else "update_cancel_download"
            self._update_chip.configure(text=t(key), state=tk.DISABLED if cancel.is_set() else tk.NORMAL)
        elif self._update_installing:
            self._update_chip.configure(text=t("installing_update"), state=tk.DISABLED)
        elif self._update_info is not None:
            self._update_chip.configure(state=tk.NORMAL)
            self._show_update_chip(self._update_info.version)

    def _apply_downloaded_update(self, staged: Path, info: UpdateInfo) -> None:
        if self._update_cancel is not None and self._update_cancel.is_set():
            try:
                staged.unlink(missing_ok=True)
            except OSError as exc:
                log_exception(exc, "Cancelled update cleanup error")
            self._reset_update_download()
            return
        self._update_cancel = None
        self._sync_update_chip()
        try:
            launch_update_helper(staged, info)
        except UpdateError as exc:
            self._handle_update_error(str(exc), manual=True)
            return
        self._paint_download_progress(1.0)
        self._append(f"[bilgi] {t('update_verified_restarting')}\n")
        self._set_status(Status.INSTALLING_UPDATE)
        self.after(100, self._on_close)
