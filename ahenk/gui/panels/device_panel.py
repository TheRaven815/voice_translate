"""Ses aygıtlarını tarama, seçme ve boştayken giriş düzeyini izleme."""

from __future__ import annotations

import os
import threading
from pathlib import Path

from ahenk.audio.applications import application_inputs
from ahenk.audio.device_watch import DeviceWatch
from ahenk.audio.devices import (
    NONE_OUTPUT,
    all_inputs,
    all_outputs,
    application_input_prefix,
    default_speaker,
    device_key,
    display_input_label,
    find_input_by_label,
    find_output_by_label,
    is_application_input_label,
    is_none_output,
    none_output_label,
)
from ahenk.audio.process_audio import process_audio_supported
from ahenk.core.i18n import t
from ahenk.core.logger import get_logger, log_ignored


class _ScannedDevice:
    """Windows'ta her .name okuması aygıtı yeniden açar; tarama başına bir kez oku."""

    def __init__(self, device):
        self._device = device
        self.name = device.name

    def __getattr__(self, name):
        return getattr(self._device, name)


def _number_same_names(devices: list[_ScannedDevice], labels: dict[tuple[str, str], str]) -> None:
    """Aynı adlı aygıtlara "Ad (2)" gibi numara verir.

    ``labels`` verilen adları hatırlar; yeni aygıt takılınca eskilerin adı değişmez.
    """
    keys = {device: (str(getattr(device, "id", "")), device.name) for device in devices}
    taken: set[str] = set()
    # Önce adı belli olanlar, sonra kimlik sırası: listeleme sırası sonucu etkilemez.
    for device in sorted(devices, key=lambda item: (keys[item] not in labels, keys[item])):
        name = device.name
        label = labels.get(keys[device], name)
        number = 2
        while label in taken:
            label = f"{name} ({number})"
            number += 1
        taken.add(label)
        labels[keys[device]] = device.name = label


def _scan_devices(labels: dict[tuple[str, str], str] | None = None):
    labels = {} if labels is None else labels
    captures = [_ScannedDevice(device) for device in all_inputs()]
    outputs = [_ScannedDevice(device) for device in all_outputs()]
    loopbacks = [device for device in captures if getattr(device, "isloopback", False)]
    # Hoparlör ile onun sistem sesi aynı kimliği, dolayısıyla aynı adı taşır.
    for group in (outputs, loopbacks, [device for device in captures if device not in loopbacks]):
        _number_same_names(group, labels)
    try:
        speaker = default_speaker()
        default_name = None
        if speaker:
            speaker_id = getattr(speaker, "id", None)
            default_name = next(
                (device.name for device in outputs if speaker_id and getattr(device, "id", None) == speaker_id), None
            ) or speaker.name
    except Exception:
        default_name = None
    return [*captures, *application_inputs()], outputs, default_name


def _device_worker(requested, closed, results):
    # İlk SoundCard yüklemesini yapan thread, ses oturumu boyunca canlı kalır.
    labels: dict[tuple[str, str], str] = {}
    watch = None
    try:
        while True:
            requested.wait()
            requested.clear()
            if closed.is_set():
                return
            try:
                message = ("devices_scanned", *_scan_devices(labels))
            except Exception as exc:
                message = ("device_scan_error", str(exc))
            if not closed.is_set():
                results.put(message)
            if watch is None:
                try:
                    watch = DeviceWatch(lambda: results.put(("devices_changed",)))
                except Exception as exc:  # Yenile düğmesi yine çalışır.
                    get_logger().warning("Aygıt değişiklikleri izlenemiyor: %s", exc)
                    watch = False
    finally:
        if watch:
            watch.close()


class DevicePanelMixin:
    """App sınıfının parçası."""

    def _resolve_input_device(self):
        try:
            return find_input_by_label(getattr(self, "inputs", []), self.in_var.get())
        except Exception as exc:
            log_ignored(exc, "resolve device")
            return None

    def _visible_input_values(self, selected=None) -> list[str]:
        values = [
            display_input_label(source)
            for source in getattr(self, "inputs", [])
            if not getattr(source, "is_application", False)
        ]
        if selected is not None:
            values.append(display_input_label(selected))
        elif is_application_input_label(self.in_var.get()):
            values.append(self.in_var.get())
        if process_audio_supported():
            values.append(t("application_picker"))
        return values

    def _resolve_output_device(self):
        try:
            return find_output_by_label(getattr(self, "outputs", []), self.out_var.get())
        except Exception as exc:
            log_ignored(exc, "resolve device")
            return None

    def _sync_preview_device(self) -> None:
        """Boşta iken önizlemeyi seçili girişe bağla; çalışırken ve simge durumunda boşalt."""
        preview = getattr(self, "_preview", None)
        if preview is None:
            return
        try:
            device = None
            if not self._worker_alive() and self.state() != "iconic":
                device = self._resolve_input_device()
                microphone = not getattr(device, "isloopback", False) and not getattr(device, "is_application", False)
                if microphone and not self.mic_preview:
                    device = None
            preview.set_device(device)
        except Exception as exc:
            log_ignored(exc, "input preview")

    def _update_input_hint(self) -> None:
        if not process_audio_supported():
            key = "application_unsupported"
        elif is_application_input_label(self.in_var.get()):
            key = "application_input_hint" if self._resolve_input_device() else "application_unavailable"
        else:
            key = "application_picker_hint"
        self.input_hint.configure(text=t(key))

    def _on_input_selected(self) -> None:
        if getattr(self, "_translating_ui", False):
            return
        if self._handling_input_selection:
            return
        if self.in_var.get() == t("application_picker"):
            self._handling_input_selection = True
            self.in_var.set(self._last_input_label)
            self._handling_input_selection = False
            self.after_idle(self._open_application_picker)
            return
        dev = self._resolve_input_device()
        if dev is not None:
            self._last_input_label = self.in_var.get()
            if getattr(dev, "is_application", False):
                self._input_application_path = getattr(dev, "executable", "")
                self.in_box["values"] = self._visible_input_values(dev)
            else:
                self._input_application_path = ""
                self.in_box["values"] = self._visible_input_values()
        elif is_application_input_label(self.in_var.get()):
            self._last_input_label = self.in_var.get()
        else:
            self._last_input_label = self.in_var.get()
            self._input_application_path = ""
        self._update_input_hint()
        if not self._applying_devices:
            self._preferred_input = self.in_var.get()
        self._save_user_prefs()
        self._sync_source_dub()
        if dev is None:
            self._sync_preview_device()
            return
        loop_obj = getattr(self, "loop_obj", None)
        if self._worker_alive() and loop_obj is not None:
            loop_obj.swap_input(dev)
            if hasattr(self, "_loop_kwargs"):
                self._loop_kwargs["source_mic"] = dev
        else:
            self._sync_preview_device()

    def _on_output_selected(self) -> None:
        if getattr(self, "_translating_ui", False):
            return
        if not self._applying_devices:
            label = self.out_var.get()
            self._preferred_output = NONE_OUTPUT if is_none_output(label) else label
        self._save_user_prefs()
        loop_obj = getattr(self, "loop_obj", None)
        if self._worker_alive() and loop_obj is not None:
            # None (Hiçbiri) dahildir: oynatma hattı text-only'e geçer.
            speaker = self._resolve_output_device()
            loop_obj.swap_output(speaker)
            if hasattr(self, "_loop_kwargs"):
                self._loop_kwargs["output_speaker"] = speaker
        self._sync_source_dub()

    def _on_input_reverted(self, previous, failed) -> None:
        """Yeni giriş açılamadı ve eskisiyle sürülüyor; seçim de eskisini göstersin."""
        if device_key(self._resolve_input_device()) == device_key(failed):
            self.in_var.set(display_input_label(previous))

    def _on_output_reverted(self, previous, failed) -> None:
        if device_key(self._resolve_output_device()) == device_key(failed):
            self.out_var.set(previous.name if previous is not None else none_output_label())

    def _initial_scan(self):
        self._initial_scan_id = None
        self.refresh_devices(async_scan=True)

    def refresh_devices(self, async_scan: bool = True):
        self._cancel_timer("_initial_scan_id")
        if not async_scan:
            self._apply_devices(*_scan_devices())
            return
        if self._scan_thread is None:
            self._scan_thread = threading.Thread(
                target=_device_worker, args=(self._scan_requested, self._closed, self.log_queue),
                name="device-scan", daemon=True,
            )
            self._scan_thread.start()
        self._scan_requested.set()

    def _stop_device_scan(self) -> None:
        thread, self._scan_thread = self._scan_thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.5)

    def _apply_devices(self, ins, outs, default_name: str | None = None):
        """Tarama sonucunu listelere uygula. Buradaki seçimler kullanıcı tercihi sayılmaz."""
        self._applying_devices = True
        try:
            self._apply_scanned_devices(ins, outs, default_name)
        finally:
            self._applying_devices = False

    def _apply_scanned_devices(self, ins, outs, default_name: str | None) -> None:
        previous_input = self._resolve_input_device()
        stopping = self._worker_alive()
        # Aygıt seçmemiş kullanıcı, kulaklık takınca değişen Windows varsayılanını izler.
        default_moved = bool(default_name and self._default_output and default_name != self._default_output)
        self._default_output = default_name or self._default_output
        follow_input = default_moved and not self._preferred_input
        follow_output = default_moved and not self._preferred_output
        self.inputs = list(ins)
        self._applications = [source for source in self.inputs if getattr(source, "is_application", False)]
        if self._application_list is not None:
            selected = self._application_list.curselection()
            current = self._application_picker_sources[selected[0]] if selected else previous_input
            self._fill_application_picker(self._applications)
            if self._applications:
                index = next((i for i, item in enumerate(self._applications)
                              if device_key(item) == device_key(current)), 0)
                self._application_list.selection_set(index)
                self._application_list.see(index)
                self._update_application_select_state()
        physical_inputs = [source for source in self.inputs if not getattr(source, "is_application", False)]
        self.outputs = outs
        self.out_box["values"] = [none_output_label()] + [s.name for s in outs]

        cur_in = self.in_var.get()
        application_path = (
            getattr(previous_input, "executable", "")
            or (self._input_application_path if not cur_in or is_application_input_label(cur_in) else "")
        )
        selected_application = None
        if application_path:
            candidates = [
                source for source in self._applications
                if os.path.normcase(source.executable) == os.path.normcase(application_path)
            ]
            selected_application = next(
                (source for source in candidates if device_key(source) == device_key(previous_input)),
                None,
            )
            if selected_application is None and len(candidates) == 1:
                selected_application = candidates[0]

        if application_path:
            label = display_input_label(selected_application) if selected_application else (
                application_input_prefix() + " " + Path(application_path).name + " — " + t("input_unavailable")
            )
            self.in_box["values"] = [display_input_label(source) for source in physical_inputs] + [label, t("application_picker")]
            self.in_var.set(label)
        else:
            self.in_box["values"] = self._visible_input_values()
            preferred_in = None
            if not stopping and self._preferred_input:
                preferred_in = find_input_by_label(physical_inputs, self._preferred_input)
            if preferred_in is not None:
                self.in_var.set(display_input_label(preferred_in))
            elif cur_in and cur_in in self.in_box["values"] and cur_in != t("application_picker") and not follow_input:
                pass
            elif not stopping or follow_input:
                loops = [source for source in physical_inputs if getattr(source, "isloopback", False)]
                default_in = None
                if loops:
                    if default_name:
                        default_in = next((s for s in loops if s.name == default_name), None) or next(
                            (s for s in loops if default_name in s.name or s.name in default_name), None
                        )
                    if default_in is None:
                        default_in = loops[0]
                elif physical_inputs:
                    default_in = physical_inputs[0]
                if default_in is not None:
                    self.in_var.set(display_input_label(default_in))

        if not stopping or follow_output:
            cur_out = self.out_var.get()
            preferred_out = self._preferred_output
            if preferred_out and is_none_output(preferred_out):
                self.out_var.set(none_output_label())
            elif preferred_out and preferred_out in self.out_box["values"]:
                self.out_var.set(preferred_out)
            elif cur_out and cur_out in self.out_box["values"] and not follow_output:
                pass
            else:
                self.out_var.set(default_name or none_output_label())
        self._update_input_hint()
        self._sync_preview_device()

    def _schedule_device_scan(self) -> None:
        """Bir kulaklık takılınca art arda gelen bildirimleri tek taramada topla."""
        self._cancel_timer("_devices_changed_id")
        self._devices_changed_id = self.after(500, self._scan_changed_devices)

    def _scan_changed_devices(self) -> None:
        self._devices_changed_id = None
        self.refresh_devices()

    def _selected_speaker(self):
        i = self.out_box.current()
        if i <= 0:
            return None
        try:
            return self.outputs[i - 1]
        except IndexError:
            return None
