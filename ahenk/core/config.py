"""Kullanıcı ayarları. Dosya APPDATA / ~/.config altında; git'e düşmez.

Öncelik: CLI argümanı > GEMINI_API_KEY > kayıtlı dosya.
VOICE_TRANSLATE_CONFIG ile yol override edilir (test).
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass, fields
from pathlib import Path

from ahenk.core.i18n import t

APP_NAME = "Ahenk"
LEGACY_APP_NAME = "voice_translate"

# Windows harici ortamlarda geriye dönük uyumluluk için gömülü anahtar
_SECRET_KEY = b"Ahenk_Gemini_Secret_Key_v1"
if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]

    _CryptProtectData = ctypes.windll.crypt32.CryptProtectData
    _CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _CryptProtectData.restype = wintypes.BOOL

    _CryptUnprotectData = ctypes.windll.crypt32.CryptUnprotectData
    _CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _CryptUnprotectData.restype = wintypes.BOOL

    def _dpapi_protect(data: bytes) -> bytes:
        in_blob = _DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data), ctypes.POINTER(ctypes.c_byte)))
        out_blob = _DATA_BLOB()
        if not _CryptProtectData(ctypes.byref(in_blob), "AhenkKey", None, None, None, 0, ctypes.byref(out_blob)):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)

    def _dpapi_unprotect(cipher: bytes) -> bytes:
        in_blob = _DATA_BLOB(len(cipher), ctypes.cast(ctypes.create_string_buffer(cipher), ctypes.POINTER(ctypes.c_byte)))
        out_blob = _DATA_BLOB()
        if not _CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def _encrypt_key(plain: str) -> str:
    if not plain:
        return ""
    if os.name == "nt":
        try:
            enc = _dpapi_protect(plain.encode("utf-8"))
            return "dpapi:" + base64.b64encode(enc).decode("ascii")
        except Exception as exc:
            raise OSError(t("config_encrypt_failed").format(error=exc)) from exc
    # Windows harici ise düz metin (0600 izni ile)
    return plain

def _decrypt_key(stored: str) -> str:
    if not stored:
        return ""
    if stored.startswith("dpapi:") and os.name == "nt":
        try:
            raw = base64.b64decode(stored[6:].encode("ascii"), validate=True)
            return _dpapi_unprotect(raw).decode("utf-8")
        except (OSError, ValueError) as exc:
            # Başka Windows hesabının dosyası ya da bozuk kayıt; anahtar yeniden istenir.
            from ahenk.core.logger import log_ignored

            log_ignored(exc, "decrypt API key")
            return ""
    if stored.startswith("AIza"):
        return stored
    # Eski XOR sifreli kayitlar icin geriye donuk cozumleme
    try:
        data = base64.b64decode(stored.encode("ascii"), validate=True)
        return bytes(b ^ _SECRET_KEY[i % len(_SECRET_KEY)] for i, b in enumerate(data)).decode("utf-8")
    except ValueError:  # base64 ya da UTF-8 değil: düz metin.
        return stored

# Yalnız çeviri çalışırken kayıtlıdır; yine de sık kullanılan bir birleşim olmamalı.
DEFAULT_PAUSE_SHORTCUT = "Ctrl+Shift+F8"


@dataclass
class Settings:
    api_key: str = ""
    input_device: str = ""
    input_application: str = ""
    output_device: str = ""
    src_lang: str = ""
    dst_lang: str = ""
    theme: str = "dark"
    window_geom: str = ""
    window_zoomed: bool = False
    overlay_geom: str = ""
    always_on_top: bool = False
    transcript_font_size: int = 10
    overlay_open: bool = False
    overlay_lines: int = 1
    overlay_hide_s: int = 0  # 0: kendiliğinden gizlenmez.
    overlay_font_size: int = 13
    overlay_alpha: float = 0.92
    overlay_click_through: bool = False
    ui_lang: str = "tr"
    save_history: bool = False
    mute_shortcut: str = "Ctrl+Shift+M"
    start_stop_shortcut: str = "Ctrl+Shift+Space"
    pause_shortcut: str = DEFAULT_PAUSE_SHORTCUT
    push_to_talk: bool = False
    # Açıkken mikrofon, çeviri kapalıyken de kullanımda kalır.
    mic_preview: bool = False
    dub_mute_source: bool = False
    dub_background: bool = False
    # 1/6 ≈ −15.6 dB: duyulan orijinalin katı. source_mute.DUB_BACKGROUND ile aynı.
    dub_background_gain: float = 1.0 / 6.0
    dub_ducking: bool = True
    glossary: str = ""


def parse_glossary(raw: str | None) -> list[str] | None:
    """Çok satırlı sözlük metnini temiz terim listesine çevirir."""
    if not raw or not str(raw).strip():
        return None
    items: list[str] = []
    for line in str(raw).splitlines():
        cleaned = line.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        if cleaned.startswith(("- ", "* ", "• ")):
            cleaned = cleaned[2:].strip()
        if cleaned:
            items.append(cleaned)
    return items or None

def config_dir() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    elif os.environ.get("XDG_CONFIG_HOME"):
        root = Path(os.environ["XDG_CONFIG_HOME"])
    else:
        root = Path.home() / ".config"
    return root / APP_NAME


def config_path() -> Path:
    override = os.environ.get("AHENK_CONFIG") or os.environ.get("VOICE_TRANSLATE_CONFIG")
    if override:
        return Path(override)
    return config_dir() / "config.json"


class ConfigUnreadableError(OSError):
    """Ayar dosyası var ama okunamadı. Üzerine yazmak kayıtlı ayarları siler."""


# Antivirüs veya eşitleme yazılımı dosyayı kısa süre kilitleyebilir.
_IO_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4)

# load() bu dosyayı okuyamadıysa uygulama varsayılanlarla çalışıyordur. O
# değerler, dosya yeniden okunabilir olsa bile diske yazılmamalı.
_unreadable_path: Path | None = None


def _retry_io(action):
    """Geçici dosya kilidinde kısa aralıklarla yeniden dener."""
    for delay in _IO_RETRY_DELAYS:
        try:
            return action()
        except FileNotFoundError:
            raise
        except OSError:
            time.sleep(delay)
    return action()


def _read_bytes(path: Path) -> bytes | None:
    """Dosya içeriği; dosya yoksa None, okunamıyorsa ConfigUnreadableError."""
    try:
        return _retry_io(path.read_bytes)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        raise ConfigUnreadableError(t("config_unreadable").format(path=path, error=exc)) from exc


def _parse(content: bytes) -> dict | None:
    try:
        data = json.loads(content.decode("utf-8"))
    except ValueError:  # JSONDecodeError ve UnicodeDecodeError
        return None
    return data if isinstance(data, dict) else None


def _backup_corrupt(path: Path, content: bytes) -> None:
    """Bozuk içeriği sakla. Aynı içerik ikinci kez yedeklenmez, eski yedek ezilmez."""
    try:
        backup = path.with_suffix(".json.bak")
        if backup.exists():
            if any(old.read_bytes() == content for old in path.parent.glob(f"{path.stem}.json*.bak")):
                return
            backup = path.with_suffix(f".json.{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6:06d}.bak")
        backup.write_bytes(content)
    except OSError:
        pass


def _salvage(content: bytes) -> dict:
    """Bozuk JSON'dan okunabilen ayar alanlarını tek tek kurtarır."""
    text = content.decode("utf-8", errors="ignore")
    recovered: dict = {}
    for item in fields(Settings):
        match = re.search(
            rf'"{item.name}"\s*:\s*("(?:[^"\\]|\\.)*"|true|false|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)', text
        )
        if match is None:
            continue
        with contextlib.suppress(ValueError):
            recovered[item.name] = json.loads(match.group(1), strict=False)
    return recovered


def _read_raw() -> dict:
    """Kayıtlı ayarlar. Dosya yoksa boş; okunamıyorsa ConfigUnreadableError."""
    path = config_path()
    content = _read_bytes(path)
    if content is None:
        legacy = _read_bytes(path.parent.parent / LEGACY_APP_NAME / path.name)
        data = _parse(legacy) if legacy is not None else None
        if data is None:
            return {}
        # Eski dosyayı yeni Ahenk konumuna otomatik taşı
        with contextlib.suppress(OSError):
            _write_raw(data)
        return data
    data = _parse(content)
    if data is not None:
        return data
    _backup_corrupt(path, content)
    return _salvage(content)


def read_blocked() -> bool:
    """Son load() dosyayı okuyamadı mı? Öyleyse hiçbir ayar yazılmaz."""
    return _unreadable_path is not None and _unreadable_path == config_path()


def _protect_legacy_key(raw: dict) -> None:
    """Eski sürümün düz veya XOR'lu anahtarını ilk kayıtta DPAPI ile sakla."""
    stored = raw.get("api_key")
    if os.name != "nt" or not isinstance(stored, str) or stored.startswith("dpapi:"):
        return
    plain = _decrypt_key(stored)
    if plain.startswith("AIza"):
        with contextlib.suppress(OSError):
            raw["api_key"] = _encrypt_key(plain)


def _read_for_update() -> dict:
    if read_blocked():
        raise ConfigUnreadableError(t("config_read_blocked").format(path=config_path()))
    raw = _read_raw()
    _protect_legacy_key(raw)
    return raw


def write_json_atomic(path: Path, data: dict) -> None:
    """Yarım dosya bırakmadan yaz; geçici ad her yazmada benzersizdir."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=path.stem + "-", suffix=".tmp", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        _retry_io(lambda: tmp.replace(path))
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def _write_raw(data: dict) -> Path:
    path = config_path()
    write_json_atomic(path, data)
    if os.name != "nt":
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)
    return path


def _safe_int(val, default: int, min_val: int | None = None, max_val: int | None = None) -> int:
    try:
        res = int(val)
        if min_val is not None and res < min_val:
            return default
        if max_val is not None and res > max_val:
            return default
        return res
    except (ValueError, TypeError):
        return default


def _clamp_unit(val, default: float) -> float:
    """0–1 aralığına sıkıştır. Bozuk değer varsayılana döner, aralık dışı kırpılır."""
    try:
        res = float(val)
    except (TypeError, ValueError):
        return default
    if res != res:  # NaN
        return default
    return max(0.0, min(1.0, res))


def _safe_float(val, default: float, min_val: float | None = None, max_val: float | None = None) -> float:
    try:
        res = float(val)
        if res != res:
            return default
        if min_val is not None and res < min_val:
            return default
        if max_val is not None and res > max_val:
            return default
        return res
    except (ValueError, TypeError):
        return default


_CHOICES = {"theme": ("dark", "light"), "ui_lang": ("tr", "en")}
# Aralık dışındaki değer bozuk sayılır ve varsayılana döner.
_RANGES = {
    "transcript_font_size": (8, 32),
    "overlay_lines": (1, 3),
    "overlay_hide_s": (0, 600),
    "overlay_font_size": (8, 72),
    "overlay_alpha": (0.1, 1.0),
}
_NOT_EMPTY = ("mute_shortcut", "start_stop_shortcut")


def _loaded(name: str, value):
    """Dosyadaki ham değer; bozuksa alanın varsayılanı."""
    default = getattr(Settings, name)
    if name in _CHOICES:
        value = str(value or default).lower().strip()
        return value if value in _CHOICES[name] else default
    if name == "dub_background_gain":
        return _clamp_unit(value, default)
    if isinstance(default, bool):
        return bool(value) if isinstance(value, (bool, int)) else default
    if isinstance(default, int):
        return _safe_int(value, default, *_RANGES[name])
    if isinstance(default, float):
        return _safe_float(value, default, *_RANGES[name])
    if not isinstance(value, str) or (not value and name in _NOT_EMPTY):
        return default
    return value


def _store(raw: dict, name: str, value) -> None:
    value = type(getattr(Settings, name))(value)
    if name == "overlay_alpha":
        value = max(0.1, min(1.0, value))
    elif name == "dub_background_gain":
        value = max(0.0, min(1.0, value))
    raw[name] = value


# API anahtarı şifreli saklanır; onu yalnız save ve save_api_key yazar.
_PREFERENCES = tuple(item.name for item in fields(Settings) if item.name != "api_key")


def load() -> Settings:
    global _unreadable_path
    try:
        raw = _read_raw()
        _unreadable_path = None
    except ConfigUnreadableError:
        raw = {}
        _unreadable_path = config_path()
    settings = Settings(
        api_key=_decrypt_key(str(raw.get("api_key") or "")),
        **{name: _loaded(name, raw.get(name)) for name in _PREFERENCES},
    )
    if settings.dub_mute_source:
        settings.dub_background = False
    return settings


def _write_preferences(raw: dict, changes: dict) -> Path:
    for name, value in changes.items():
        _store(raw, name, value)
    raw.pop("translation_volume", None)  # Eski sürümün artık kullanılmayan alanı.
    return _write_raw(raw)


def save(settings: Settings) -> Path:
    raw = _read_for_update()
    raw["api_key"] = _encrypt_key(settings.api_key)
    return _write_preferences(raw, {name: getattr(settings, name) for name in _PREFERENCES})


def save_api_key(key: str) -> Path:
    raw = _read_for_update()
    raw["api_key"] = _encrypt_key(key.strip())
    return _write_raw(raw)


def reset(*, preserve_api_key: bool = True) -> Path:
    """Tüm tercihleri varsayılana döndürür; API anahtarı korunabilir."""
    raw = _read_raw()
    fresh: dict = {}
    if preserve_api_key:
        stored = raw.get("api_key")
        if stored:
            fresh["api_key"] = stored
    return _write_raw(fresh)


def save_preferences(**changes) -> Path:
    """Verilen Settings alanlarını yazar; None olanlar değişmeden kalır."""
    if unknown := changes.keys() - set(_PREFERENCES):
        raise TypeError(f"Unknown preferences: {', '.join(sorted(unknown))}")
    return _write_preferences(
        _read_for_update(), {name: value for name, value in changes.items() if value is not None}
    )


def load_dotenv() -> None:
    try:
        import sys

        from dotenv import load_dotenv as _load

        _load()
        if getattr(sys, "frozen", False):
            exe_env = Path(sys.executable).resolve().parent / ".env"
            if exe_env.is_file():
                _load(exe_env)
    except ImportError:
        pass


def env_api_key() -> str:
    """Ortamdan veya .env dosyasından gelen anahtar; yoksa boş."""
    load_dotenv()
    return os.environ.get("GEMINI_API_KEY", "").strip()


def resolve_api_key(explicit: str | None = None, *, settings: Settings | None = None) -> str:
    if explicit is not None and explicit.strip():
        return explicit.strip()
    env = env_api_key()
    if env:
        return env
    return (settings if settings is not None else load()).api_key.strip()
