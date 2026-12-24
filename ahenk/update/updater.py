"""GitHub Releases tabanlı güvenli Ahenk güncelleyicisi."""

from __future__ import annotations

import contextlib
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from ahenk.core.i18n import t
from ahenk.core.meta import __version__
from ahenk.update.changelog import ReleaseNotes, clean

REPOSITORY = "TheRaven815/voice_translate"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=30"
ASSET_NAME = "Ahenk.exe"
CHECKSUM_NAME = f"{ASSET_NAME}.sha256"
HELPER_ARG = "--ahenk-apply-update"
_CLEANUP_ENV = "AHENK_UPDATE_CLEANUP"
_READY_ENV = "AHENK_UPDATE_READY"
_ERROR_ENV = "AHENK_UPDATE_ERROR"
_MAX_METADATA_BYTES = 2 * 1024 * 1024
_MAX_ASSET_BYTES = 1024 * 1024 * 1024
_ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
}
_VERSION_RE = re.compile(r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(RuntimeError):
    """Kullanıcıya gösterilebilecek güncelleme hatası."""


class UpdateCancelled(UpdateError):
    """Kullanıcı güncellemenin indirilmesinden vazgeçti."""


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    download_url: str
    size: int
    sha256: str
    notes: tuple[ReleaseNotes, ...] = ()


def _is_gui_executable(path: Path) -> bool:
    """GUI onefile. CLI ve .exe olmayan hedefler güncellenmez."""
    name = path.name.lower()
    return path.suffix.lower() == ".exe" and not name.endswith("-cli.exe")


def can_self_update() -> bool:
    """Yalnız Windows PyInstaller onefile GUI dağıtımı kendi dosyasını güncelleyebilir.

    Yerel exe adı Ahenk.exe olmak zorunda değil; GitHub varlığı yine Ahenk.exe'dir.
    """
    if os.name != "nt" or not getattr(sys, "frozen", False) or not hasattr(sys, "_MEIPASS"):
        return False
    executable = Path(sys.executable)
    if not _is_gui_executable(executable):
        return False
    executable_dir = executable.resolve().parent
    bundle_dir = Path(sys._MEIPASS).resolve()
    return bundle_dir.parent != executable_dir


def _version(value: str) -> tuple[int, int, int]:
    match = _VERSION_RE.fullmatch(value.strip())
    if not match:
        raise UpdateError(t("update_bad_version").format(value=repr(value)))
    return tuple(map(int, match.groups()))


def _request(url: str, *, timeout: float = 12):
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Ahenk/{__version__}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        return urlopen(request, timeout=timeout)
    except HTTPError as exc:
        if exc.code == 404 and url == LATEST_RELEASE_API:
            raise UpdateError(t("update_no_release")) from exc
        raise UpdateError(t("update_http").format(code=exc.code)) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise UpdateError(t("update_unreachable").format(error=exc)) from exc


def _read_limited(response, limit: int) -> bytes:
    data = response.read(limit + 1)
    if len(data) > limit:
        raise UpdateError(t("update_response_large"))
    return data


def _validate_download_url(url: str, *, exact_asset: str) -> None:
    parsed = urlparse(url)
    expected_prefix = f"/{REPOSITORY}/releases/download/"
    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or not parsed.path.startswith(expected_prefix)
        or not parsed.path.endswith(f"/{exact_asset}")
    ):
        raise UpdateError(t("update_bad_url"))


def _asset_digest(assets: list[dict]) -> str:
    executable = next(
        (item for item in assets if isinstance(item, dict) and item.get("name") == ASSET_NAME),
        None,
    )
    if executable is None:
        raise UpdateError(t("update_asset_missing").format(name=ASSET_NAME))

    digest = str(executable.get("digest") or "").lower()
    if digest.startswith("sha256:") and _SHA256_RE.fullmatch(digest[7:]):
        return digest[7:]

    checksum = next(
        (item for item in assets if isinstance(item, dict) and item.get("name") == CHECKSUM_NAME),
        None,
    )
    if checksum is None:
        raise UpdateError(t("update_digest_missing").format(name=ASSET_NAME))
    checksum_url = str(checksum.get("browser_download_url") or "")
    _validate_download_url(checksum_url, exact_asset=CHECKSUM_NAME)
    try:
        with _request(checksum_url) as response:
            final_host = urlparse(response.geturl()).hostname
            if final_host not in _ALLOWED_DOWNLOAD_HOSTS:
                raise UpdateError(t("update_digest_redirect"))
            line = _read_limited(response, 512).decode("ascii", errors="strict").strip().lower()
    except UnicodeDecodeError as exc:
        raise UpdateError(t("update_digest_format")) from exc
    match = re.fullmatch(r"([0-9a-f]{64})\s+\*?ahenk\.exe", line)
    if not match:
        raise UpdateError(t("update_digest_format"))
    return match.group(1)


def _release_notes(latest: dict, current_version: str) -> tuple[ReleaseNotes, ...]:
    """Kurulu sürümden sonraki sürümlerin notları, yeniden eskiye.

    Notlar güncellemeyi engellemez: liste alınamazsa yalnız son sürümün metni gösterilir.
    """
    releases = [latest]
    try:
        with _request(RELEASES_API) as response:
            listed = json.loads(_read_limited(response, _MAX_METADATA_BYTES))
        if isinstance(listed, list):
            releases += listed
    except (UpdateError, OSError, ValueError):
        pass  # Atlanan sürümlerin notları eksik kalır.

    current, newest = _version(current_version), _version(str(latest.get("tag_name")))
    found: dict[tuple[int, int, int], ReleaseNotes] = {}
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        try:
            version = _version(str(release.get("tag_name") or ""))
        except UpdateError:
            continue
        text = clean(str(release.get("body") or ""))
        if text and current < version <= newest:
            date = str(release.get("published_at") or "")[:10]
            found.setdefault(version, ReleaseNotes(".".join(map(str, version)), date, text))
    return tuple(found[version] for version in sorted(found, reverse=True))


def check_for_update(current_version: str = __version__) -> UpdateInfo | None:
    """Son kararlı GitHub Release sürümünü denetler."""
    try:
        with _request(LATEST_RELEASE_API) as response:
            payload = json.loads(_read_limited(response, _MAX_METADATA_BYTES))
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as exc:
        raise UpdateError(t("update_response_unreadable")) from exc

    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        raise UpdateError(t("update_response_invalid"))
    tag = str(payload.get("tag_name") or "")
    latest = _version(tag)
    if latest <= _version(current_version):
        return None

    assets = payload.get("assets")
    if not isinstance(assets, list):
        raise UpdateError(t("update_response_invalid"))
    asset = next((item for item in assets if isinstance(item, dict) and item.get("name") == ASSET_NAME), None)
    if asset is None or asset.get("state") != "uploaded":
        raise UpdateError(t("update_asset_missing").format(name=ASSET_NAME))

    url = str(asset.get("browser_download_url") or "")
    _validate_download_url(url, exact_asset=ASSET_NAME)
    try:
        size = int(asset.get("size"))
    except (TypeError, ValueError) as exc:
        raise UpdateError(t("update_size_invalid")) from exc
    if not 0 < size <= _MAX_ASSET_BYTES:
        raise UpdateError(t("update_size_limit"))

    return UpdateInfo(
        version=".".join(map(str, latest)),
        download_url=url,
        size=size,
        sha256=_asset_digest(assets),
        notes=_release_notes(payload, current_version),
    )


def _current_executable() -> Path:
    if not can_self_update():
        raise UpdateError(t("update_onefile_only"))
    return Path(sys.executable).resolve()


def download_update(
    info: UpdateInfo,
    on_progress: Callable[[int, int], None] | None = None,
    *,
    cancel: threading.Event | None = None,
) -> Path:
    """Güncellemeyi çalışmakta olan exe ile aynı diske indirip doğrular."""
    def check_cancel() -> None:
        if cancel is not None and cancel.is_set():
            raise UpdateCancelled()

    check_cancel()
    target = _current_executable()
    safe_version = info.version.replace(".", "-")
    staged = target.with_name(f".{target.stem}.update-{safe_version}.exe")
    partial = staged.with_suffix(".part")
    for path in (partial, staged):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise UpdateError(t("update_cleanup_failed").format(error=exc)) from exc

    digest = hashlib.sha256()
    downloaded = 0
    if on_progress is not None:
        on_progress(0, info.size)
    try:
        check_cancel()
        with _request(info.download_url, timeout=30) as response, partial.open("xb") as output:
            final_host = urlparse(response.geturl()).hostname
            if final_host not in _ALLOWED_DOWNLOAD_HOSTS:
                raise UpdateError(t("update_redirect"))
            # read1 returns available data rather than filling the entire chunk first.
            read = getattr(response, "read1", response.read)
            while True:
                check_cancel()
                chunk = read(1024 * 1024)
                check_cancel()
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > info.size or downloaded > _MAX_ASSET_BYTES:
                    raise UpdateError(t("update_too_large"))
                output.write(chunk)
                digest.update(chunk)
                if on_progress is not None:
                    on_progress(downloaded, info.size)
            output.flush()
            os.fsync(output.fileno())
        if downloaded != info.size:
            raise UpdateError(t("update_incomplete"))
        if digest.hexdigest() != info.sha256:
            raise UpdateError(t("update_hash_mismatch"))
        check_cancel()
        os.replace(partial, staged)
        return staged
    except UpdateError:
        raise
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise UpdateError(t("update_download_failed").format(error=exc)) from exc
    finally:
        with contextlib.suppress(OSError):
            partial.unlink()


def launch_update_helper(staged: Path, info: UpdateInfo) -> None:
    """Yeni exe'yi yardımcı modda başlatır; çağıran uygulama ardından kapanmalıdır."""
    target = _current_executable()
    try:
        subprocess.Popen(
            [str(staged), HELPER_ARG, str(os.getpid()), str(target), info.sha256],
            cwd=str(target.parent),
            close_fds=True,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    except OSError as exc:
        raise UpdateError(t("update_launch_failed").format(error=exc)) from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _wait_for_process(pid: int, timeout_seconds: int = 60) -> None:
    if os.name != "nt":
        raise UpdateError(t("update_helper_windows"))
    from ctypes import wintypes

    synchronize = 0x00100000
    open_process = ctypes.windll.kernel32.OpenProcess
    open_process.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    open_process.restype = wintypes.HANDLE
    close_handle = ctypes.windll.kernel32.CloseHandle
    close_handle.argtypes = (wintypes.HANDLE,)
    wait = ctypes.windll.kernel32.WaitForSingleObject
    wait.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    handle = open_process(synchronize, False, pid)
    if not handle:
        return
    try:
        result = wait(handle, timeout_seconds * 1000)
        if result == 0x00000102:
            raise UpdateError(t("update_close_timeout"))
        if result == 0xFFFFFFFF:
            raise UpdateError(t("update_wait_failed"))
    finally:
        close_handle(handle)


def _start_target(
    target: Path,
    *,
    cleanup: Path | None = None,
    error: str | None = None,
    ready: Path | None = None,
):
    env = os.environ.copy()
    if cleanup is not None:
        env[_CLEANUP_ENV] = str(cleanup)
    if error:
        env[_ERROR_ENV] = error[:1000]
    if ready is not None:
        env[_READY_ENV] = str(ready)
    return subprocess.Popen([str(target)], cwd=str(target.parent), env=env, close_fds=True)


def _wait_until_started(process, ready: Path, timeout_seconds: int = 30) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if ready.exists():
            return True
        if process.poll() is not None:
            return False
        time.sleep(0.1)
    try:
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    return False


def run_update_helper(pid_text: str, target_text: str, expected_sha256: str) -> int:
    """İndirilen yeni exe içinde çalışır; eski exe'yi atomik olarak değiştirir."""
    source = Path(sys.executable).resolve()
    target = Path(target_text).resolve()
    backup = target.with_suffix(target.suffix + ".old")
    replacement = target.with_suffix(target.suffix + ".new")
    ready = target.with_name(f".{target.stem}.update-ready-{os.urandom(8).hex()}")
    updated = False
    try:
        pid = int(pid_text)
        if (
            not _is_gui_executable(target)
            or source.parent != target.parent
            or source.suffix.lower() != ".exe"
            or not source.name.startswith(f".{target.stem}.update-")
        ):
            raise UpdateError(t("update_helper_paths"))
        expected_sha256 = expected_sha256.lower()
        if not _SHA256_RE.fullmatch(expected_sha256) or _sha256(source) != expected_sha256:
            raise UpdateError(t("update_hash_mismatch"))

        _wait_for_process(pid)
        shutil.copyfile(source, replacement)
        if _sha256(replacement) != expected_sha256:
            raise UpdateError(t("update_hash_mismatch"))

        backup.unlink(missing_ok=True)
        for attempt in range(30):
            try:
                os.replace(target, backup)
                break
            except OSError as exc:
                if attempt == 29:
                    raise UpdateError(t("update_target_locked")) from exc
                time.sleep(0.25)
        try:
            os.replace(replacement, target)
        except OSError as exc:
            os.replace(backup, target)
            raise UpdateError(t("update_activate_failed")) from exc
        updated = True

        process = _start_target(target, cleanup=source, ready=ready)
        if not _wait_until_started(process, ready):
            if backup.exists():
                try:
                    os.replace(backup, target)
                except OSError:
                    target.unlink(missing_ok=True)
                    os.replace(backup, target)
                updated = False
                _start_target(target, cleanup=source, error=t("update_rolled_back"))
            else:
                _start_target(target, cleanup=source, error=t("update_no_backup"))
            return 1
        with contextlib.suppress(OSError):
            backup.unlink(missing_ok=True)
        return 0
    except Exception as exc:
        try:
            replacement.unlink(missing_ok=True)
            if backup.exists() and (updated or not target.exists()):
                try:
                    os.replace(backup, target)
                except OSError:
                    target.unlink(missing_ok=True)
                    os.replace(backup, target)
            if target.exists():
                _start_target(target, cleanup=source, error=t("update_apply_failed").format(error=exc))
        except OSError:
            pass
        return 1
    finally:
        with contextlib.suppress(OSError):
            ready.unlink(missing_ok=True)


def cleanup_previous_update() -> bool:
    """Yardımcı exe'nin geçici dosyalarını siler; bu açılış bir güncellemenin sonucuysa True döner."""
    cleanup_text = os.environ.pop(_CLEANUP_ENV, "")
    ready_text = os.environ.pop(_READY_ENV, "")
    if not can_self_update():
        return False
    target = Path(sys.executable).resolve()
    candidates: list[Path] = [target.with_suffix(target.suffix + ".new")]
    if ready_text:
        ready = Path(ready_text).resolve()
        if ready.parent == target.parent and ready.name.startswith(f".{target.stem}.update-ready-"):
            with contextlib.suppress(OSError):
                ready.touch()
    if cleanup_text:
        cleanup = Path(cleanup_text).resolve()
        if cleanup.parent == target.parent and cleanup.name.startswith(f".{target.stem}.update-"):
            candidates.append(cleanup)

    def remove_files() -> None:
        time.sleep(3)
        for path in candidates:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)

    threading.Thread(target=remove_files, name="update-cleanup", daemon=True).start()
    return bool(ready_text)


def consume_update_error() -> str:
    return os.environ.pop(_ERROR_ENV, "")
