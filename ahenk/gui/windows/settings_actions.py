"""Ayarlar penceresindeki denetimlerin ne yaptığı: uygulama, doğrulama ve kaydetme."""


from __future__ import annotations

import asyncio
import contextlib
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

from ahenk.audio.source_mute import DUB_BACKGROUND
from ahenk.core import config
from ahenk.core.i18n import t
from ahenk.gui.theme import C
from ahenk.system.hotkeys import ShortcutError, parse_shortcut, shortcut_from_tk_event, shortcut_warning
from ahenk.translation.reconnect import format_user_error


async def validate_live_api_key(key: str) -> None:
    from ahenk.translation.loop import validate_live_api_key as validate  # SDK ancak gerekince yüklenir.

    await validate(key)


class SettingsActionsMixin:
    """Ayarlar denetimlerinin olay işleyicileri."""

    def _on_dub_toggle(self) -> None:
        if self._dub_var is None:
            return
        if self._dub_var.get() and self._dub_bg_var is not None:
            self._dub_bg_var.set(False)
        self._commit_dub()

    def _on_dub_background(self) -> None:
        if self._dub_bg_var is None:
            return
        if self._dub_bg_var.get() and self._dub_var is not None:
            self._dub_var.set(False)
        self._commit_dub()

    def _commit_dub(self) -> None:
        self.dub_mute_source = bool(self._dub_var.get()) if self._dub_var is not None else False
        self.dub_background = bool(self._dub_bg_var.get()) if self._dub_bg_var is not None else False
        if self.dub_mute_source:
            self.dub_background = False
            if self._dub_bg_var is not None:
                self._dub_bg_var.set(False)
        self._sync_dub_gain_controls()
        try:
            config.save_preferences(
                dub_mute_source=self.dub_mute_source,
                dub_background=self.dub_background,
                dub_background_gain=self._clamp_bed_gain(
                    getattr(self, "dub_background_gain", DUB_BACKGROUND)
                ),
            )
        except OSError as exc:
            self._append(f"[uyarı] {t('dub_failed')}: {exc}\n")
        self._sync_source_dub()

    def _on_dub_ducking_toggle(self) -> None:
        if self._dub_ducking_var is None:
            return
        self.dub_ducking = bool(self._dub_ducking_var.get())
        try:
            config.save_preferences(dub_ducking=self.dub_ducking)
        except OSError as exc:
            self._append(f"[uyarı] {exc}\n")
        self._sync_source_dub()

    def _refresh_overlay_alpha_label(self) -> None:
        lbl = getattr(self, "_overlay_alpha_pct_lbl", None)
        if lbl is None:
            return
        try:
            if lbl.winfo_exists():
                pct = int(round(self._clamp_overlay_alpha(getattr(self, "overlay_alpha", 0.92)) * 100))
                lbl.configure(text=f"{pct}%")
        except tk.TclError:
            pass

    def _apply_overlay_alpha_live(self) -> None:
        if self._overlay is not None and self._overlay.winfo_exists():
            with contextlib.suppress(tk.TclError):
                self._overlay.attributes("-alpha", self.overlay_alpha)

    def _on_overlay_alpha_slider(self, value=None) -> None:
        if not getattr(self, "_overlay_alpha_ui", False):
            return
        if value is None and self._overlay_alpha_var is not None:
            value = self._overlay_alpha_var.get()
        try:
            pct = max(20, min(100, int(round(float(value)))))
        except (TypeError, ValueError):
            pct = 92
        self.overlay_alpha = pct / 100.0
        self._refresh_overlay_alpha_label()
        self._apply_overlay_alpha_live()
        timer = getattr(self, "_overlay_alpha_timer", None)
        if timer is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(timer)
        try:
            self._overlay_alpha_timer = self.after(120, self._commit_overlay_alpha)
        except tk.TclError:
            self._commit_overlay_alpha()

    def _commit_overlay_alpha(self) -> None:
        self._overlay_alpha_timer = None
        alpha = self._clamp_overlay_alpha(getattr(self, "overlay_alpha", 0.92))
        self.overlay_alpha = alpha
        with contextlib.suppress(OSError):
            config.save_preferences(overlay_alpha=alpha)

    def _adjust_overlay_alpha(self, delta: float) -> None:
        self.overlay_alpha = self._clamp_overlay_alpha(getattr(self, "overlay_alpha", 0.92) + delta)
        if self._overlay_alpha_var is not None:
            self._overlay_alpha_ui = False
            self._overlay_alpha_var.set(int(round(self.overlay_alpha * 100)))
            self._overlay_alpha_ui = True
        self._refresh_overlay_alpha_label()
        self._apply_overlay_alpha_live()
        self._save_user_prefs()

    def _on_save_history_toggle(self) -> None:
        if self._save_history_var is None:
            return
        enabled = bool(self._save_history_var.get())
        if not enabled and getattr(self, "save_history", False):
            self._flush_history(time.time(), force=True)
        self.save_history = enabled
        self._history_cutoff = time.time()
        self._history_heard.clear()
        self._history_trans.clear()
        try:
            config.save_preferences(save_history=self.save_history)
        except OSError as exc:
            self._append(f"[uyarı] {exc}\n")

    def _clear_history_action(self) -> None:
        parent = self._settings if self._settings is not None and self._settings.winfo_exists() else self
        if not messagebox.askyesno(t("clear_history"), t("history_clear_confirm"), parent=parent):
            return
        self._history_cutoff = time.time()
        self._history_heard.clear()
        self._history_trans.clear()
        # Bekleyen yazma, temizlenen dosyayı yeniden oluşturmamalı.
        self._history_request += 1
        self._queue_history("clear")

    def _history_clear_complete(self, success: bool) -> None:
        if success:
            if self._history_status is not None and self._history_status.winfo_exists():
                self._history_status.configure(text=t("history_cleared"), fg=C.live)
        elif self._history_status is not None and self._history_status.winfo_exists():
            self._history_status.configure(text=t("history_clear_failed"), fg=C.warn)
        if self._history_win is not None and self._history_win.winfo_exists():
            self._populate_history_window()

    def _refresh_dub_gain_label(self) -> None:
        label = getattr(self, "_dub_bg_pct_lbl", None)
        if label is None:
            return
        try:
            if not label.winfo_exists():
                return
        except tk.TclError:
            return
        percent = int(round(self._clamp_bed_gain(getattr(self, "dub_background_gain", DUB_BACKGROUND)) * 100))
        label.configure(text=f"{percent}%")

    def _sync_dub_gain_controls(self) -> None:
        enabled = bool(getattr(self, "dub_background", False)) and not bool(
            getattr(self, "dub_mute_source", False)
        )
        scale = getattr(self, "_dub_bg_scale", None)
        if scale is not None:
            try:
                if scale.winfo_exists():
                    scale.configure(state=tk.NORMAL if enabled else tk.DISABLED)
            except tk.TclError:
                pass
        name = getattr(self, "_dub_bg_gain_lbl", None)
        if name is not None:
            try:
                if name.winfo_exists():
                    name.configure(fg=C.muted if enabled else C.dim)
            except tk.TclError:
                pass
        pct = getattr(self, "_dub_bg_pct_lbl", None)
        if pct is not None:
            try:
                if pct.winfo_exists():
                    pct.configure(fg=C.text if enabled else C.dim)
            except tk.TclError:
                pass

    def _style_dub_scale(self) -> None:
        scale = getattr(self, "_dub_bg_scale", None)
        if scale is None:
            return
        try:
            if not scale.winfo_exists():
                return
            scale.configure(bg=C.panel)
        except tk.TclError:
            pass

    def _on_dub_background_gain(self, value=None) -> None:
        if not getattr(self, "_dub_gain_ui", False):
            return
        if value is None and self._dub_bg_gain_var is not None:
            value = self._dub_bg_gain_var.get()
        try:
            percent = int(round(float(value)))
        except (TypeError, ValueError):
            percent = int(round(DUB_BACKGROUND * 100))
        percent = max(0, min(100, percent))
        self.dub_background_gain = percent / 100.0
        self._refresh_dub_gain_label()
        timer = getattr(self, "_dub_gain_timer", None)
        if timer is not None:
            with contextlib.suppress(tk.TclError):
                self.after_cancel(timer)
        try:
            self._dub_gain_timer = self.after(80, self._commit_dub_gain)
        except tk.TclError:
            self._commit_dub_gain()

    def _commit_dub_gain(self) -> None:
        self._dub_gain_timer = None
        gain = self._clamp_bed_gain(getattr(self, "dub_background_gain", DUB_BACKGROUND))
        self.dub_background_gain = gain
        try:
            config.save_preferences(dub_background_gain=gain)
        except OSError as exc:
            self._append(f"[uyarı] {t('dub_failed')}: {exc}\n")
        if getattr(self, "dub_background", False) and not getattr(self, "dub_mute_source", False):
            self._sync_source_dub()

    def _suspend_global_hotkeys(self) -> None:
        """Kısayol kaydederken mevcut global kayıtlar tuşu yutmasın."""
        if self._hotkeys is None or self._hotkeys_suspended:
            return
        self._hotkeys_suspended = True
        self._hotkeys.replace({})

    def _resume_global_hotkeys(self) -> None:
        if self._hotkeys is None or not self._hotkeys_suspended:
            return
        self._hotkeys_suspended = False
        error = self._restore_global_hotkeys()
        if error and sys.platform == "win32":
            self._append(f"[uyarı] {t('hotkeys_unavailable').format(error=error)}\n")

    def _on_mic_preview_toggle(self) -> None:
        self.mic_preview = bool(self._mic_preview_var.get())
        try:
            config.save_preferences(mic_preview=self.mic_preview)
        except OSError as exc:
            self._append(f"[uyarı] {exc}\n")
        self._sync_preview_device()

    def _on_push_to_talk_toggle(self) -> None:
        if self._push_to_talk_var is None:
            return
        self.push_to_talk = bool(self._push_to_talk_var.get())
        if self._hotkeys is not None and hasattr(self._hotkeys, "set_push_to_talk"):
            self._hotkeys.set_push_to_talk(self.push_to_talk)
        try:
            config.save_preferences(push_to_talk=self.push_to_talk)
        except OSError as exc:
            self._append(f"[uyarı] {exc}\n")
        if (
            self.push_to_talk
            and getattr(self, "pause_shortcut", "").strip()
            and self._worker_alive()
            and not self._stopping.is_set()
            and not self._paused
        ):
            self.pause_translation(quiet_log=True)

    def _capture_shortcut(self, event, variable: tk.StringVar):
        if event.keysym == "Escape":
            return "break"
        if event.keysym in {"BackSpace", "Delete"}:
            variable.set("")
            self._set_shortcut_status(t("shortcut_cleared"), C.dim)
            return "break"
        try:
            shortcut = shortcut_from_tk_event(event)
        except ShortcutError as exc:
            self._set_shortcut_status(str(exc), C.warn)
            return "break"
        if not shortcut:
            return "break"
        variable.set(shortcut)
        all_vars = (
            self._mute_shortcut_var,
            self._start_stop_shortcut_var,
            self._pause_shortcut_var,
        )
        duplicate = any(
            other is not None and other is not variable and other.get().strip() == shortcut
            for other in all_vars
        )
        warning = shortcut_warning(shortcut)
        if duplicate:
            self._set_shortcut_status(t("shortcut_duplicate"), C.warn)
        elif warning:
            self._set_shortcut_status(warning, C.warn)
        else:
            self._set_shortcut_status(
                t("shortcut_captured").format(shortcut=shortcut), C.live
            )
        return "break"

    def _save_shortcuts(self, *, report_success: bool = True) -> bool:
        if self._mute_shortcut_var is None or self._start_stop_shortcut_var is None:
            return True
        raw_pause = (
            self._pause_shortcut_var.get()
            if self._pause_shortcut_var is not None
            else getattr(self, "pause_shortcut", "")
        )
        try:
            mute = parse_shortcut(self._mute_shortcut_var.get())[0] if self._mute_shortcut_var.get().strip() else ""
            start_stop = parse_shortcut(self._start_stop_shortcut_var.get())[0] if self._start_stop_shortcut_var.get().strip() else ""
            pause = parse_shortcut(raw_pause)[0] if raw_pause.strip() else ""
        except ShortcutError as exc:
            self._set_shortcut_status(str(exc), C.warn)
            return False
        non_empty = [sc for sc in (mute, start_stop, pause) if sc]
        if len(non_empty) != len(set(non_empty)):
            self._set_shortcut_status(t("shortcut_duplicate"), C.warn)
            return False
        previous = (self.mute_shortcut, self.start_stop_shortcut, self.pause_shortcut)
        self.mute_shortcut, self.start_stop_shortcut, self.pause_shortcut = mute, start_stop, pause
        self._hotkeys_suspended = False
        if (mute, start_stop, pause) == previous:
            error = self._restore_global_hotkeys()
        else:
            # Yeni duraklatma kısayolu çeviri çalışmazken de denenir ki başka bir
            # uygulamada kayıtlıysa şimdi söylensin; sonra yine bırakılır.
            error = self._register_global_hotkeys(include_pause=pause != previous[2] or self._worker_alive())
            if not error:
                self._sync_pause_hotkey()
        if error:
            self.mute_shortcut, self.start_stop_shortcut, self.pause_shortcut = previous
            self._restore_global_hotkeys()
            self._set_shortcut_status(error, C.warn)
            return False
        try:
            config.save_preferences(
                mute_shortcut=mute,
                start_stop_shortcut=start_stop,
                pause_shortcut=pause,
            )
        except OSError as exc:
            self.mute_shortcut, self.start_stop_shortcut, self.pause_shortcut = previous
            self._restore_global_hotkeys()
            self._set_shortcut_status(
                t("shortcut_save_failed").format(error=exc), C.warn
            )
            return False
        self._mute_shortcut_var.set(mute)
        self._start_stop_shortcut_var.set(start_stop)
        if self._pause_shortcut_var is not None:
            self._pause_shortcut_var.set(pause)
        if report_success:
            self._set_shortcut_status(t("shortcuts_saved"), C.live)
        return True

    def _set_shortcut_status(self, text: str, color: str) -> None:
        status = getattr(self, "_shortcut_status", None)
        if status is not None and status.winfo_exists():
            status.configure(text=text, fg=color)

    def _toggle_key_mask(self) -> None:
        if self.key_entry is None or not self.key_entry.winfo_exists():
            return
        if self.key_entry.cget("show") == "•":
            self.key_entry.configure(show="")
            if self.mask_btn is not None and self.mask_btn.winfo_exists():
                self.mask_btn.kind = "eye_off"
                self.mask_btn.redraw()
                self.mask_btn.set_tooltip(t("hide_key"))
        else:
            self.key_entry.configure(show="•")
            if self.mask_btn is not None and self.mask_btn.winfo_exists():
                self.mask_btn.kind = "eye"
                self.mask_btn.redraw()
                self.mask_btn.set_tooltip(t("show_key"))

    def _test_api_key(self) -> None:
        draft = self._key_draft_var.get() if self._key_draft_var is not None else ""
        key = draft.strip() or self.key_var.get().strip()
        if not key:
            message = t("test_key_empty")
            self._append(f"[hata] {message}\n")
            if self._settings_status is not None and self._settings_status.winfo_exists():
                self._settings_status.configure(text=message, fg=C.warn)
            return
        self._append(f"[bilgi] {t('testing_key')}\n")
        if self._settings_status is not None and self._settings_status.winfo_exists():
            self._settings_status.configure(text=t("testing_key"), fg=C.dim)

        log_queue = self.log_queue
        validate_key = validate_live_api_key
        format_err = format_user_error

        def _bg():
            try:
                asyncio.run(validate_key(key))
                log_queue.put(f"[bilgi] {t('key_valid')}\n")
                log_queue.put(("key_test_result", True, t("key_valid"), C.live))
            except Exception as e:
                err_msg = format_err(e)
                log_queue.put(f"[hata] {t('key_test_failed_log').format(error=err_msg)}\n")
                log_queue.put(
                    ("key_test_result", False, t("key_invalid").format(error=err_msg), C.warn)
                )

        threading.Thread(target=_bg, daemon=True).start()

    def save_key(self, *, report_success: bool = True) -> bool:
        """Ayarlar alanındaki anahtarı kaydet; yalnız burada geçerli anahtar olur."""
        if self._key_draft_var is None:
            return False
        key = self._key_draft_var.get().strip()
        try:
            if key != self._cfg.api_key.strip():
                config.save_api_key(key)
                self._cfg.api_key = key
            self.key_var.set(config.env_api_key() or key)
        except OSError as e:
            self._append(f"[hata] {t('key_save_failed_log').format(error=e)}\n")
            if self._settings_status is not None and self._settings_status.winfo_exists():
                self._settings_status.configure(
                    text=t("key_save_failed").format(error=e), fg=C.warn
                )
            return False
        if report_success:
            if key:
                self._append(f"[bilgi] {t('key_saved')}\n")
                if self._settings_status is not None and self._settings_status.winfo_exists():
                    self._settings_status.configure(text=t("key_saved"), fg=C.live)
            else:
                self._append(f"[bilgi] {t('key_deleted')}\n")
                if self._settings_status is not None and self._settings_status.winfo_exists():
                    self._settings_status.configure(text=t("key_deleted"), fg=C.dim)
        if self.key_entry is not None and self.key_entry.winfo_exists():
            self.key_entry.selection_clear()
        if self._settings is not None and self._settings.winfo_exists():
            self._settings.focus_set()
        else:
            self.focus_set()
        self._refresh_key_notice()
        return True

    def _show_save_status(self, key: str | None) -> None:
        self._save_status_key = key or None
        label = getattr(self, "_save_status", None)
        if label is None or not label.winfo_exists():
            return
        label.configure(text=t(key) if key else "", fg=C.live)

    def _settings_dirty(self) -> bool:
        """Kaydet bekleyen alanlar değişti mi? (Anahtarlamalar anında kaydedilir.)"""
        if self._settings is None or not self._settings.winfo_exists():
            return False
        pairs = [
            (self._key_draft_var, self._cfg.api_key),
            (self._mute_shortcut_var, self.mute_shortcut),
            (self._start_stop_shortcut_var, self.start_stop_shortcut),
            (self._pause_shortcut_var, self.pause_shortcut),
        ]
        if any(var is not None and var.get().strip() != saved.strip() for var, saved in pairs):
            return True
        text = self._glossary_text
        return text is not None and text.get("1.0", "end-1c").strip() != self.glossary.strip()

    def _confirm_settings_close(self) -> bool:
        """Kaydedilmemiş değişiklikleri kaydet, at ya da pencerede kal (False)."""
        if not self._settings_dirty():
            return True
        answer = messagebox.askyesnocancel(
            t("settings"), t("settings_unsaved"), parent=self._settings
        )
        if answer is None:
            return False
        return self._save_settings() if answer else True

    def _request_close_settings(self) -> None:
        if self._confirm_settings_close():
            self._close_settings()

    def _save_settings(self) -> bool:
        self._show_save_status(None)
        if not self._save_shortcuts(report_success=False):
            return False
        if not self.save_key(report_success=False):
            return False
        glossary_changed = False
        if self._glossary_text is not None and self._glossary_text.winfo_exists():
            new_glossary = self._glossary_text.get("1.0", "end-1c").strip()
            glossary_changed = new_glossary != getattr(self, "glossary", "")
            self.glossary = new_glossary
            try:
                config.save_preferences(glossary=new_glossary)
            except OSError as exc:
                self._append(f"[hata] {exc}\n")
                return False
        self._show_save_status("settings_saved")
        if glossary_changed:
            self._on_runtime_pref_change()
        return True
