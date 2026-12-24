"""Windows genelinde çalışan, bağımlılıksız klavye kısayolları."""

from __future__ import annotations

import ctypes
import queue
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes

from ahenk.core.i18n import t
from ahenk.core.logger import log_ignored

_MODIFIERS = {
    "Alt": 0x0001,
    "Ctrl": 0x0002,
    "Shift": 0x0004,
}
_MOD_NOREPEAT = 0x4000
_NAMED_KEYS = {
    "Backspace": 0x08,
    "Tab": 0x09,
    "Enter": 0x0D,
    "Pause": 0x13,
    "CapsLock": 0x14,
    "Escape": 0x1B,
    "Space": 0x20,
    "PageUp": 0x21,
    "PageDown": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "Left": 0x25,
    "Up": 0x26,
    "Right": 0x27,
    "Down": 0x28,
    "Insert": 0x2D,
    "Delete": 0x2E,
}
_EXTRA_KEYS = {
    # Noktalama / OEM tuşları (Windows sanal tuş kodları)
    "Semicolon": 0xBA,
    "Plus": 0xBB,
    "Comma": 0xBC,
    "Minus": 0xBD,
    "Period": 0xBE,
    "Slash": 0xBF,
    "Backtick": 0xC0,
    "BracketLeft": 0xDB,
    "Backslash": 0xDC,
    "BracketRight": 0xDD,
    "Quote": 0xDE,
    # Sayısal tuş takımı
    "Num0": 0x60,
    "Num1": 0x61,
    "Num2": 0x62,
    "Num3": 0x63,
    "Num4": 0x64,
    "Num5": 0x65,
    "Num6": 0x66,
    "Num7": 0x67,
    "Num8": 0x68,
    "Num9": 0x69,
    "NumMultiply": 0x6A,
    "NumAdd": 0x6B,
    "NumSeparator": 0x6C,
    "NumSubtract": 0x6D,
    "NumDecimal": 0x6E,
    "NumDivide": 0x6F,
}
_KEY_VK = {**_NAMED_KEYS, **_EXTRA_KEYS}
_KEY_BY_UPPER = {name.upper(): name for name in _KEY_VK}
_VK_TO_KEY_NAME = {code: name for name, code in _KEY_VK.items()}
_KEY_ALIASES = {
    "RETURN": "Enter",
    "ESC": "Escape",
    "PRIOR": "PageUp",
    "NEXT": "PageDown",
    "CAPITAL": "CapsLock",
}
_MODIFIER_ALIASES = {
    "CONTROL": "Ctrl",
    "CTRL": "Ctrl",
    "ALT": "Alt",
    "SHIFT": "Shift",
}
_MODIFIER_ORDER = ("Ctrl", "Alt", "Shift")


class ShortcutError(ValueError):
    pass


def _normal_key_name(value: str) -> str:
    raw = value.strip()
    if not raw:
        raise ShortcutError(t("shortcut_key_missing"))
    upper = raw.upper()
    if upper in _KEY_ALIASES:
        return _KEY_ALIASES[upper]
    if len(raw) == 1 and raw.isascii() and raw.isalnum():
        return raw.upper()
    if upper.startswith("F") and upper[1:].isdigit() and 1 <= int(upper[1:]) <= 24:
        return upper
    if upper in _KEY_BY_UPPER:
        return _KEY_BY_UPPER[upper]
    raise ShortcutError(t("shortcut_key_unsupported").format(key=raw))


def _key_name_from_vk(code: int) -> str | None:
    """Windows sanal tuş kodunu kanonik tuş adına çevirir."""
    if 0x30 <= code <= 0x39 or 0x41 <= code <= 0x5A:
        return chr(code)
    if 0x70 <= code <= 0x87:
        return f"F{code - 0x70 + 1}"
    return _VK_TO_KEY_NAME.get(code)


def parse_shortcut(shortcut: str) -> tuple[str, int, int]:
    """Kısayolu kanonik metin, Windows modifier ve virtual-key değerine çevirir."""
    parts = [part.strip() for part in shortcut.split("+") if part.strip()]
    if not parts:
        raise ShortcutError(t("shortcut_empty"))
    modifiers: set[str] = set()
    for part in parts[:-1]:
        modifier = _MODIFIER_ALIASES.get(part.upper())
        if modifier is None or modifier in modifiers:
            raise ShortcutError(t("shortcut_bad_modifier").format(key=part))
        modifiers.add(modifier)
    key = _normal_key_name(parts[-1])
    if not modifiers and not (key.startswith("F") and key[1:].isdigit()):
        raise ShortcutError(t("shortcut_needs_modifier"))
    if modifiers == {"Shift"} and key != "Pause" and not (key.startswith("F") and key[1:].isdigit()):
        # Shift+A sistemden alınırsa hiçbir programda büyük A yazılamaz.
        raise ShortcutError(t("shortcut_shift_only"))
    modifier_value = _MOD_NOREPEAT
    for modifier in modifiers:
        modifier_value |= _MODIFIERS[modifier]
    if len(key) == 1:
        virtual_key = ord(key)
    elif key.startswith("F") and key[1:].isdigit():
        virtual_key = 0x70 + int(key[1:]) - 1
    else:
        virtual_key = _KEY_VK[key]
    canonical = "+".join([*(name for name in _MODIFIER_ORDER if name in modifiers), key])
    return canonical, modifier_value, virtual_key


# Ctrl+harf/rakam dışında, Windows'un veya çoğu programın kullandığı birleşimler.
_COMMON_SHORTCUTS = frozenset({
    "Alt+Tab", "Alt+F4", "Alt+Space", "Alt+Enter", "Alt+Escape", "Alt+Left", "Alt+Right",
    "Ctrl+Space", "Ctrl+Enter", "Ctrl+Tab", "Ctrl+Escape", "Ctrl+Backspace", "Ctrl+Delete", "Ctrl+Insert",
    "Ctrl+Left", "Ctrl+Right", "Ctrl+Up", "Ctrl+Down", "Ctrl+Home", "Ctrl+End",
    "Ctrl+PageUp", "Ctrl+PageDown", "Ctrl+Plus", "Ctrl+Minus", "Ctrl+F4",
    "Ctrl+Shift+Escape", "Ctrl+Shift+Tab", "Ctrl+Shift+Left", "Ctrl+Shift+Right",
    "F1", "F5", "F11", "F12",
})


def _altgr_character(virtual_key: int, *, shift: bool) -> str:
    """Tuşun AltGr (Ctrl+Alt) ile yazdığı karakter; yüklü klavye düzenlerine bakar."""
    if sys.platform != "win32":
        return ""
    try:
        user32 = ctypes.WinDLL("user32")
        user32.GetKeyboardLayoutList.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
        user32.MapVirtualKeyExW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
        user32.ToUnicodeEx.argtypes = [
            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_ubyte),
            wintypes.LPWSTR, ctypes.c_int, wintypes.UINT, ctypes.c_void_p,
        ]
        layouts = (ctypes.c_void_p * 32)()
        state = (ctypes.c_ubyte * 256)()
        for key in (0x11, 0x12, *((0x10,) if shift else ())):  # Ctrl, Alt, Shift
            state[key] = 0x80
        for layout in layouts[:user32.GetKeyboardLayoutList(32, layouts)]:
            buffer = ctypes.create_unicode_buffer(8)
            scan = user32.MapVirtualKeyExW(virtual_key, 0, layout)
            # 0x4: bekleyen ölü tuş durumunu değiştirme.
            count = user32.ToUnicodeEx(virtual_key, scan, state, buffer, 8, 0x4, layout)
            if count and buffer.value[:1].isprintable() and buffer.value:
                return buffer.value[0]
    except (OSError, AttributeError):
        pass
    return ""


def shortcut_warning(shortcut: str) -> str | None:
    """Kabul edilen ama başka programları bozabilecek kısayol için uyarı metni."""
    canonical, _, virtual_key = parse_shortcut(shortcut)
    modifiers, _, key = canonical.rpartition("+")
    if canonical in _COMMON_SHORTCUTS or (modifiers == "Ctrl" and len(key) == 1):
        return t("shortcut_common").format(shortcut=canonical)
    if modifiers in ("Ctrl+Alt", "Ctrl+Alt+Shift"):
        character = _altgr_character(virtual_key, shift=modifiers.endswith("Shift"))
        if character:
            return t("shortcut_altgr").format(shortcut=canonical, character=character)
    return None


def shortcut_from_tk_event(event) -> str:
    """Tk KeyPress olayını güvenli bir genel kısayola çevirir.

    Windows'ta tuş, klavye düzeninden bağımsız olarak sanal tuş kodundan
    (``event.keycode``) çözülür; böylece Shift'li noktalama ve sayısal tuş
    takımı da yakalanabilir ve RegisterHotKey ile aynı tuşa kaydolur.
    """
    keysym = str(getattr(event, "keysym", ""))
    if keysym in {"Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R"}:
        return ""
    state = int(getattr(event, "state", 0))
    modifiers = []
    if state & 0x0004:
        modifiers.append("Ctrl")
    # Windows'ta Mod1Mask (0x0008) NumLock'tur, Alt değildir. Alt = ALT_MASK (0x20000).
    # X11'de Alt normalde Mod1 (0x0008) olarak gelir.
    alt_bit = 0x20000 if sys.platform == "win32" else 0x0008
    if state & alt_bit:
        modifiers.append("Alt")
    if state & 0x0001:
        modifiers.append("Shift")
    name = ""
    if sys.platform == "win32":
        name = _key_name_from_vk(int(getattr(event, "keycode", 0) or 0)) or ""
    if not name:
        name = _normal_key_name(keysym)
    canonical, _, _ = parse_shortcut("+".join([*modifiers, name]))
    return canonical


class GlobalHotkeys:
    """RegisterHotKey kayıtlarını kendi Windows mesaj thread'inde yönetir."""

    _IDS = {"mute": 1, "start_stop": 2, "pause": 3}
    _WM_HOTKEY = 0x0312
    _WM_TIMER = 0x0113
    _WM_COMMAND = 0x8001
    _PM_NOREMOVE = 0x0000
    _PTT_POLL_MS = 30
    _MOD_VKS = (
        (0x0001, 0x12),  # Alt -> VK_MENU
        (0x0002, 0x11),  # Ctrl -> VK_CONTROL
        (0x0004, 0x10),  # Shift -> VK_SHIFT
    )

    def __init__(self, callback: Callable[[str], None], *, push_to_talk: bool = False):
        self._callback = callback
        self._push_to_talk = bool(push_to_talk)
        self._ptt_held = False
        self._ptt_timer_id = 0
        self._commands: queue.Queue = queue.Queue()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._startup_error = ""
        self._closed = False
        if sys.platform != "win32":
            self._startup_error = t("hotkeys_windows_only")
            self._ready.set()
            return
        self._thread = threading.Thread(target=self._run, name="global-hotkeys", daemon=True)
        self._thread.start()
        if not self._ready.wait(2.0):
            self._startup_error = t("hotkeys_not_ready")

    def set_push_to_talk(self, enabled: bool) -> None:
        """Bas-Konuş modunu açar/kapatır; basılı kalmış tuş varsa güvenli bırakır."""
        self._push_to_talk = bool(enabled)
        if not self._closed and self._thread_id:
            self._commands.put(("ptt_mode", self._push_to_talk, None, None))
            self._wake()

    def bind(self, action: str, shortcut: str) -> str | None:
        """Kısayolu kaydeder; başarıda None, hatada kullanıcı mesajı döndürür."""
        if action not in self._IDS:
            return t("shortcut_unknown_action").format(action=action)
        if self._closed:
            return t("hotkeys_closed")
        if self._startup_error:
            return self._startup_error
        combo = None
        if shortcut.strip():
            try:
                combo = parse_shortcut(shortcut)
            except ShortcutError as exc:
                return str(exc)
        response: queue.Queue = queue.Queue(maxsize=1)
        self._commands.put(("bind", action, combo, response))
        error = self._wake()
        if error:
            return error
        try:
            return response.get(timeout=2.0)
        except queue.Empty:
            return t("hotkeys_timeout")
    def replace(self, shortcuts: dict[str, str]) -> str | None:
        """Tüm kayıtları atomik değiştirir; hata olursa eski kayıtları geri yükler."""
        if self._closed:
            return t("hotkeys_closed")
        if self._startup_error:
            return self._startup_error
        parsed: dict[str, tuple[str, int, int]] = {}
        for action, shortcut in shortcuts.items():
            if action not in self._IDS:
                return t("shortcut_unknown_action").format(action=action)
            if shortcut.strip():
                try:
                    parsed[action] = parse_shortcut(shortcut)
                except ShortcutError as exc:
                    return str(exc)
        combos = [combo[0] for combo in parsed.values()]
        if len(combos) != len(set(combos)):
            return t("shortcut_duplicate")
        response: queue.Queue = queue.Queue(maxsize=1)
        self._commands.put(("replace", parsed, None, response))
        error = self._wake()
        if error:
            return error
        try:
            return response.get(timeout=2.0)
        except queue.Empty:
            return t("hotkeys_timeout")


    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        thread = self._thread
        if thread is None or not thread.is_alive():
            return
        self._commands.put(("close", None, None, None))
        self._wake()
        thread.join(timeout=1.0)

    def _wake(self) -> str | None:
        if not self._thread_id:
            return t("hotkeys_not_ready")
        if self._user32.PostThreadMessageW(self._thread_id, self._WM_COMMAND, 0, 0):
            return None
        return self._windows_error(t("hotkeys_message_failed"))

    def _is_combo_down(self, modifiers: int, virtual_key: int) -> bool:
        user32 = getattr(self, "_user32", None)
        if user32 is None:
            return False
        if (int(user32.GetAsyncKeyState(virtual_key)) & 0x8000) == 0:
            return False
        for mask, mod_vk in self._MOD_VKS:
            if (modifiers & mask) and (int(user32.GetAsyncKeyState(mod_vk)) & 0x8000) == 0:
                return False
        return True

    def _stop_ptt_hold(self, *, emit_release: bool) -> None:
        user32 = getattr(self, "_user32", None)
        if self._ptt_timer_id and user32 is not None:
            try:
                user32.KillTimer(None, self._ptt_timer_id)
            except OSError as exc:
                log_ignored(exc, "push-to-talk timer")
        self._ptt_timer_id = 0
        was_held = self._ptt_held
        self._ptt_held = False
        if emit_release and was_held:
            self._notify("pause_release")

    def _notify(self, action: str) -> None:
        try:
            self._callback(action)
        except Exception as exc:  # Alıcıdaki hata kısayol thread'ini durdurmasın.
            log_ignored(exc, "hotkey action")

    def _dispatch_hotkey(self, action: str, registered: dict[str, tuple[str, int, int]]) -> None:
        if action == "pause" and self._push_to_talk:
            if not self._ptt_held:
                self._ptt_held = True
                user32 = getattr(self, "_user32", None)
                if user32 is not None and not self._ptt_timer_id:
                    self._ptt_timer_id = int(user32.SetTimer(None, 0, self._PTT_POLL_MS, None) or 0)
                self._notify("pause_press")
            return
        self._notify(action)

    def _check_ptt_release(self, registered: dict[str, tuple[str, int, int]]) -> None:
        if not self._ptt_held:
            return
        combo = registered.get("pause")
        if not self._push_to_talk or combo is None:
            self._stop_ptt_hold(emit_release=True)
            return
        _, modifiers, virtual_key = combo
        if not self._is_combo_down(modifiers, virtual_key):
            self._stop_ptt_hold(emit_release=True)

    def _run(self) -> None:
        try:
            self._configure_winapi()
            self._thread_id = int(self._kernel32.GetCurrentThreadId())
            msg = wintypes.MSG()
            self._user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, self._PM_NOREMOVE)
            self._ready.set()
            registered: dict[str, tuple[str, int, int]] = {}
            while True:
                result = self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break
                if msg.message == self._WM_HOTKEY:
                    action = next((name for name, ident in self._IDS.items() if ident == msg.wParam), None)
                    if action is not None:
                        self._dispatch_hotkey(action, registered)
                elif msg.message == self._WM_TIMER:
                    self._check_ptt_release(registered)
                elif msg.message == self._WM_COMMAND and self._drain_commands(registered):
                    break
        except Exception as exc:
            self._startup_error = t("hotkeys_start_failed").format(error=exc)
            self._ready.set()
        finally:
            self._stop_ptt_hold(emit_release=False)
            user32 = getattr(self, "_user32", None)
            if user32 is not None:
                for ident in self._IDS.values():
                    user32.UnregisterHotKey(None, ident)

    def _drain_commands(self, registered: dict[str, tuple[str, int, int]]) -> bool:
        while True:
            try:
                command, action, combo, response = self._commands.get_nowait()
            except queue.Empty:
                return False
            if command == "close":
                self._stop_ptt_hold(emit_release=False)
                return True
            if command == "ptt_mode":
                if not action and self._ptt_held:
                    self._stop_ptt_hold(emit_release=True)
                continue
            if command == "replace":
                if self._ptt_held and "pause" not in action:
                    self._stop_ptt_hold(emit_release=True)
                previous = dict(registered)
                for ident in self._IDS.values():
                    self._user32.UnregisterHotKey(None, ident)
                registered.clear()
                error = None
                for name, new_combo in action.items():
                    _, modifiers, virtual_key = new_combo
                    if self._user32.RegisterHotKey(None, self._IDS[name], modifiers, virtual_key):
                        registered[name] = new_combo
                        continue
                    error = self._windows_error(t("shortcut_in_use").format(shortcut=new_combo[0]))
                    break
                if error:
                    for ident in self._IDS.values():
                        self._user32.UnregisterHotKey(None, ident)
                    registered.clear()
                    for name, old_combo in previous.items():
                        _, modifiers, virtual_key = old_combo
                        if self._user32.RegisterHotKey(None, self._IDS[name], modifiers, virtual_key):
                            registered[name] = old_combo
                response.put(error)
                continue
            if action == "pause" and self._ptt_held:
                self._stop_ptt_hold(emit_release=True)
            ident = self._IDS[action]
            previous = registered.pop(action, None)
            if previous is not None:
                self._user32.UnregisterHotKey(None, ident)
            error = None
            if combo is not None:
                _, modifiers, virtual_key = combo
                if self._user32.RegisterHotKey(None, ident, modifiers, virtual_key):
                    registered[action] = combo
                else:
                    error = self._windows_error(t("shortcut_in_use").format(shortcut=combo[0]))
                    if previous is not None:
                        _, old_modifiers, old_key = previous
                        if self._user32.RegisterHotKey(None, ident, old_modifiers, old_key):
                            registered[action] = previous
            response.put(error)

    def _configure_winapi(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        self._user32.RegisterHotKey.restype = wintypes.BOOL
        self._user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        self._user32.UnregisterHotKey.restype = wintypes.BOOL
        self._user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        self._user32.GetMessageW.restype = wintypes.BOOL
        self._user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        self._user32.PeekMessageW.restype = wintypes.BOOL
        self._user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self._user32.PostThreadMessageW.restype = wintypes.BOOL
        self._user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self._user32.GetAsyncKeyState.restype = ctypes.c_short
        self._user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        self._user32.SetTimer.restype = ctypes.c_size_t
        self._user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
        self._user32.KillTimer.restype = wintypes.BOOL
        self._kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    @staticmethod
    def _windows_error(prefix: str) -> str:
        code = ctypes.get_last_error()
        detail = ctypes.FormatError(code).strip() if code else t("unknown_windows_error")
        return f"{prefix}: {detail}"
