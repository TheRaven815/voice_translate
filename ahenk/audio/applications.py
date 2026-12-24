"""Selectable Windows desktop applications for process-tree audio capture."""

from __future__ import annotations

import ctypes
import functools
import ntpath
import os
import sys
from collections import Counter
from ctypes import wintypes
from dataclasses import dataclass
from typing import ClassVar

from ahenk.audio.process_audio import ProcessRecorder, process_audio_supported
from ahenk.core.logger import log_ignored

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x00100000
_TH32CS_SNAPPROCESS = 0x00000002
_ERROR_NO_MORE_FILES = 18
_UNAVAILABLE_PROCESS_ERRORS = {5, 87, 1168}  # Denied, invalid PID, no such process.
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 258


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _error(operation: str) -> OSError:
    code = ctypes.get_last_error()
    return OSError(code, f"{operation}: {ctypes.FormatError(code).strip()}")


def _path_key(path: str) -> str:
    return ntpath.normcase(ntpath.normpath(path))


@functools.lru_cache(maxsize=1)
def _version_dll():
    dll = ctypes.WinDLL("version", use_last_error=True)
    dll.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    dll.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    dll.GetFileVersionInfoW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
    ]
    dll.GetFileVersionInfoW.restype = wintypes.BOOL
    dll.VerQueryValueW.argtypes = [
        wintypes.LPCVOID,
        wintypes.LPCWSTR,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.UINT),
    ]
    dll.VerQueryValueW.restype = wintypes.BOOL
    return dll


@functools.lru_cache(maxsize=128)
def _cached_pe_description(_norm_key: str, raw_path: str) -> str:
    if sys.platform != "win32" or not raw_path:
        return ""
    try:
        ver = _version_dll()
        dummy = wintypes.DWORD(0)
        size = int(ver.GetFileVersionInfoSizeW(raw_path, ctypes.byref(dummy)))
        if size <= 0:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(raw_path, 0, size, buf):
            return ""

        candidates: list[str] = []
        trans_ptr = wintypes.LPVOID()
        trans_len = wintypes.UINT(0)
        if (
            ver.VerQueryValueW(buf, r"\VarFileInfo\Translation", ctypes.byref(trans_ptr), ctypes.byref(trans_len))
            and trans_ptr.value
            and trans_len.value >= 4
        ):
            count = int(trans_len.value) // 4
            words = (wintypes.WORD * (count * 2)).from_address(trans_ptr.value)
            for idx in range(count):
                lang = int(words[idx * 2])
                codepage = int(words[idx * 2 + 1])
                pair = f"{lang:04x}{codepage:04x}"
                if pair not in candidates:
                    candidates.append(pair)

        for fallback in ("040904b0", "040904e4", "041f04b0", "000004b0", "04090000"):
            if fallback not in candidates:
                candidates.append(fallback)

        for field_name in ("FileDescription", "ProductName"):
            for lang_cp in candidates:
                val_ptr = wintypes.LPVOID()
                val_len = wintypes.UINT(0)
                sub_block = rf"\StringFileInfo\{lang_cp}\{field_name}"
                if (
                    ver.VerQueryValueW(buf, sub_block, ctypes.byref(val_ptr), ctypes.byref(val_len))
                    and val_ptr.value
                    and val_len.value > 0
                ):
                    raw = ctypes.wstring_at(val_ptr.value, int(val_len.value)).split("\x00", 1)[0]
                    cleaned = " ".join(raw.split()).strip()
                    if cleaned:
                        return cleaned
    except (OSError, ValueError) as exc:
        log_ignored(exc, "application description")
        return ""
    return ""


def executable_description(executable: str) -> str:
    """Statik PE sürüm bilgisinden (FileDescription / ProductName) açıklama döner.

    Gizlilik için pencere başlıkları (GetWindowTextW) asla okunmaz.
    """
    if not executable:
        return ""
    return _cached_pe_description(_path_key(executable), str(executable))


def format_application_name(executable: str, *, pid: int | None = None) -> str:
    """PE açıklaması varsa 'Ad (app.exe)', yoksa 'app.exe' biçiminde etiket üretir."""
    exe_name = ntpath.basename(executable or "")
    if not exe_name:
        return ""
    desc = executable_description(executable)
    label = f"{desc} ({exe_name})" if desc and desc.casefold() != exe_name.casefold() else exe_name
    if pid is not None:
        label = f"{label} (PID {int(pid)})"
    return label


class _WindowsProcesses:
    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("Application audio capture requires Windows build 20348 or newer.")
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.window_callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        bindings = [
            (self.kernel, "CreateToolhelp32Snapshot", [wintypes.DWORD, wintypes.DWORD], wintypes.HANDLE),
            (self.kernel, "Process32FirstW", [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)], wintypes.BOOL),
            (self.kernel, "Process32NextW", [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)], wintypes.BOOL),
            (self.kernel, "OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            (self.kernel, "CloseHandle", [wintypes.HANDLE], wintypes.BOOL),
            (self.kernel, "QueryFullProcessImageNameW", [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
            (self.kernel, "GetProcessTimes", [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4, wintypes.BOOL),
            (self.kernel, "WaitForSingleObject", [wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD),
            (self.user, "EnumWindows", [self.window_callback, wintypes.LPARAM], wintypes.BOOL),
            (self.user, "IsWindowVisible", [wintypes.HWND], wintypes.BOOL),
            (self.user, "GetWindowTextLengthW", [wintypes.HWND], ctypes.c_int),
            (self.user, "GetWindowThreadProcessId", [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
        ]
        for dll, name, args, result in bindings:
            function = getattr(dll, name)
            function.argtypes = args
            function.restype = result

    def parents(self) -> dict[int, int]:
        handle = self.kernel.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if handle == ctypes.c_void_p(-1).value:
            raise _error("Cannot enumerate application processes (CreateToolhelp32Snapshot)")
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            parents = {}
            ok = self.kernel.Process32FirstW(handle, ctypes.byref(entry))
            while ok:
                parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
                ok = self.kernel.Process32NextW(handle, ctypes.byref(entry))
            if ctypes.get_last_error() != _ERROR_NO_MORE_FILES:
                raise _error("Cannot enumerate application processes (Process32NextW)")
            return parents
        finally:
            self.kernel.CloseHandle(handle)

    def window_processes(self) -> set[int]:
        pids: set[int] = set()
        callback_errors: list[Exception] = []

        @self.window_callback
        def visit(hwnd, _lparam):
            try:
                # Read title length only; window titles can contain private content.
                if self.user.IsWindowVisible(hwnd) and self.user.GetWindowTextLengthW(hwnd) > 0:
                    pid = wintypes.DWORD()
                    if self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) and pid.value:
                        pids.add(pid.value)
                return True
            except Exception as exc:
                callback_errors.append(exc)
                return False

        ok = self.user.EnumWindows(visit, 0)
        if callback_errors:
            raise OSError("Cannot inspect desktop application windows.") from callback_errors[0]
        if not ok:
            raise _error("Cannot enumerate desktop application windows (EnumWindows)")
        return pids

    def open(self, pid: int):
        handle = self.kernel.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE, False, pid)
        if not handle and ctypes.get_last_error() not in _UNAVAILABLE_PROCESS_ERRORS:
            raise _error(f"Cannot inspect application process {pid} (OpenProcess)")
        return handle

    def identity(self, handle, pid: int) -> tuple[str, int] | None:
        state = self.kernel.WaitForSingleObject(handle, 0)
        if state == _WAIT_OBJECT_0:
            return None
        if state != _WAIT_TIMEOUT:
            raise _error(f"Cannot check application process {pid} (WaitForSingleObject)")
        path = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(path))
        if not self.kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
            if ctypes.get_last_error() in _UNAVAILABLE_PROCESS_ERRORS:
                return None
            raise _error(f"Cannot inspect application process {pid} (QueryFullProcessImageNameW)")
        creation, exit_time, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
        if not self.kernel.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_time), ctypes.byref(kernel_time), ctypes.byref(user_time)):
            if ctypes.get_last_error() in _UNAVAILABLE_PROCESS_ERRORS:
                return None
            raise _error(f"Cannot inspect application process {pid} (GetProcessTimes)")
        if exit_time.dwLowDateTime or exit_time.dwHighDateTime:
            return None
        return path.value, (creation.dwHighDateTime << 32) | creation.dwLowDateTime


@dataclass(frozen=True, slots=True)
class ApplicationAudioSource:
    pid: int
    name: str
    executable: str
    creation_time: int

    is_application: ClassVar[bool] = True
    isloopback: ClassVar[bool] = False
    channels: ClassVar[int] = 2

    @property
    def id(self) -> str:
        return f"application:{self.pid}:{self.creation_time}"

    def recorder(self, **kwargs) -> ProcessRecorder:
        if not process_audio_supported():
            raise OSError("Application audio capture requires Windows build 20348 or newer.")
        native = _WindowsProcesses()
        handle = native.open(self.pid)
        if not handle:
            raise ProcessLookupError(f"Application process {self.pid} closed or is inaccessible; refresh application inputs.")
        try:
            identity = native.identity(handle, self.pid)
            if identity is None or identity[1] != self.creation_time or _path_key(identity[0]) != _path_key(self.executable):
                raise ProcessLookupError(f"Application process {self.pid} changed or closed; refresh application inputs.")
            # Keep original process alive as a kernel object until recorder owns a
            # handle too. Windows cannot recycle its PID in this interval.
            return ProcessRecorder(self.pid, **kwargs)
        finally:
            native.kernel.CloseHandle(handle)


def process_tree_pids(root: int, parents: dict[int, int] | None = None) -> frozenset[int]:
    """Kök süreç ve tüm alt süreçleri. parents: pid -> üst pid."""
    root = int(root)
    if parents is None:
        parents = _WindowsProcesses().parents()
    children: dict[int, list[int]] = {}
    for pid, parent in parents.items():
        children.setdefault(int(parent), []).append(int(pid))
    found = {root}
    pending = [root]
    while pending:
        for child in children.get(pending.pop(), ()):
            if child not in found:
                found.add(child)
                pending.append(child)
    return frozenset(found)


def application_inputs() -> list[ApplicationAudioSource]:
    """List visible desktop app roots, never substituting endpoint loopback."""
    if not process_audio_supported():
        return []
    native = _WindowsProcesses()
    parents = native.parents()
    own_pid = os.getpid()
    children: dict[int, list[int]] = {}
    for pid, parent in parents.items():
        children.setdefault(parent, []).append(pid)
    excluded = {0, 4, own_pid}
    pending = [own_pid]
    while pending:
        for pid in children.get(pending.pop(), ()):
            if pid not in excluded:
                excluded.add(pid)
                pending.append(pid)
    # Capturing an ancestor would include Ahenk's own speech output as well.
    parent = parents.get(own_pid, 0)
    while parent and parent not in excluded:
        excluded.add(parent)
        parent = parents.get(parent, 0)

    identities: dict[int, tuple[str, int] | None] = {}

    def inspect(pid: int) -> tuple[str, int] | None:
        if pid not in identities:
            handle = native.open(pid)
            if not handle:
                identities[pid] = None
            else:
                try:
                    identities[pid] = native.identity(handle, pid)
                finally:
                    native.kernel.CloseHandle(handle)
        return identities[pid]

    roots: dict[int, tuple[str, int]] = {}
    for window_pid in sorted(native.window_processes()):
        if window_pid in excluded or window_pid not in parents:
            continue
        identity = inspect(window_pid)
        if identity is None:
            continue
        pid = window_pid
        seen = {pid}
        while (parent := parents.get(pid, 0)) and parent not in seen:
            if parent in excluded:
                break
            parent_identity = inspect(parent)
            if parent_identity is None or _path_key(parent_identity[0]) != _path_key(identity[0]):
                break
            # Snapshot parent PIDs may refer to a new process after PID reuse.
            if parent_identity[1] > identity[1]:
                break
            seen.add(parent)
            pid, identity = parent, parent_identity
        roots[pid] = identity

    base_names = {
        pid: format_application_name(executable)
        for pid, (executable, _creation_time) in roots.items()
    }
    names = Counter(name.casefold() for name in base_names.values())
    sources = []
    for pid, (executable, creation_time) in roots.items():
        name = base_names[pid]
        if names[name.casefold()] > 1:
            name = f"{name} (PID {pid})"
        sources.append(ApplicationAudioSource(pid, name, executable, creation_time))
    return sorted(sources, key=lambda source: (source.name.casefold(), source.pid))
