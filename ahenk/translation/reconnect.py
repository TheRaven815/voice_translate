"""Tkinter bağımsız hata sınıflandırma, yerelleştirme ve ortak yeniden bağlanma motoru."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable

from ahenk.core.errors import AudioDeviceError
from ahenk.core.i18n import t

# Wi-Fi değişimi veya uykudan uyanma dakikalar sürebilir: yaklaşık 4 dakika dene.
RETRY_DELAYS = (2, 4, 8, 15, 30, 30, 30, 30, 30, 30, 30)

# Ağ yokken Windows'un döndürdüğü hatalar. İletileri sistem dilinde olduğundan
# metinden tanınmaz; bağlantı henüz kurulamadığı için ConnectionError da değildir.
_NETWORK_ERROR_CODES = frozenset({
    64, 121, 1231, 1232, 1236,
    10050, 10051, 10052, 10053, 10054, 10060, 10061, 10064, 10065,
    11001, 11002, 11003, 11004,
})

_PERMANENT_LIVE_ERRORS = (
    "api_key_invalid",
    "api key not valid",
    "permission_denied",
    "forbidden",
    "denied access",
    "resource_exhausted",
    "quota",
    "not_found",
)


def _live_error_code(err: BaseException) -> int | None:
    code = getattr(err, "code", None)
    received = getattr(err, "rcvd", None)
    code = getattr(received, "code", None) or code
    if isinstance(code, int):
        return code
    if re.search(r"\b1008\b", str(err)):
        return 1008
    return None


def _is_network_os_error(err: BaseException) -> bool:
    if not isinstance(err, OSError):
        return False
    codes = {getattr(err, "winerror", None), err.errno}
    # asyncio birden çok adres deneyince kodları yalnız iletide bırakır.
    codes.update(int(code) for code in re.findall(r"\[(?:WinError|Errno) (\d+)\]", str(err)))
    return not _NETWORK_ERROR_CODES.isdisjoint(codes)


def _is_planned_renewal(err: BaseException) -> bool:
    """Sunucunun oturum süre sınırında (~60 dk) istediği yenileme; ağ kopması değil."""
    return "goaway" in str(err).lower()


def _is_retryable_error(err: BaseException, *, session_established: bool = False) -> bool:
    code = _live_error_code(err)
    msg = str(err).lower()
    if code in {400, 401, 403, 404, 429} or any(token in msg for token in _PERMANENT_LIVE_ERRORS):
        return False
    session_expired = any(token in msg for token in (
        "session expired", "session has expired", "session duration",
        "session time limit", "maximum session", "max session",
        "connection duration", "maximum connection", "deadline exceeded",
    ))
    if code == 1008:
        # 1008 genel bir WebSocket politika kodudur; tek başına erişim reddi değildir.
        # Açık erişim/anahtar/kota hataları yukarıda elenir. Belirsiz kapanış
        # yalnızca zaten açılmış oturumda sınırlı yeniden denemeye alınır.
        return session_expired or session_established
    if session_expired:
        return True
    if code in {1000, 1001, 1006, 1011, 1012, 1013} or (isinstance(code, int) and 500 <= code < 600):
        return True
    if isinstance(err, (ConnectionError, TimeoutError)) or _is_network_os_error(err):
        return True
    kind = " ".join(cls.__name__.lower() for cls in type(err).__mro__)
    return any(token in kind or token in msg for token in (
        "connection", "socket", "timeout", "gaierror", "network", "transporterror",
        "remoteprotocolerror", "keepalive ping", "service unavailable",
    ))


def _worker_error(err: BaseException) -> BaseException:
    """TaskGroup içindeki asıl hatayı bul; kalıcı hatalar önceliklidir."""
    if isinstance(err, BaseExceptionGroup):
        errors = [_worker_error(child) for child in err.exceptions]
        return next((child for child in errors if not _is_retryable_error(child)), errors[0])
    return err


def format_user_error(err: BaseException) -> str:
    """Teknik istisnaları geçerli arayüz dilinde (TR/EN) anlaşılır mesaja çevirir."""
    msg = str(err)
    kind = type(err).__name__
    msg_lower = msg.lower()

    if isinstance(err, AssertionError):
        return t("err_audio_format")
    if not msg.strip():
        return t("err_no_details").format(kind=kind)
    if isinstance(err, ProcessLookupError) or "application process" in msg_lower:
        return t("err_app_closed")
    if isinstance(err, AudioDeviceError):
        return t("err_audio_device").format(error=msg)
    if "denied access" in msg_lower:
        return t("err_denied")
    if "api_key_invalid" in msg_lower or "api key not valid" in msg_lower:
        return t("err_api_key")
    if "429" in msg or "resource_exhausted" in msg_lower or "quota" in msg_lower:
        return t("err_quota")
    if "404" in msg or "not_found" in msg_lower:
        return t("err_model")
    if "403" in msg or "permission_denied" in msg_lower or "forbidden" in msg_lower:
        return t("err_permission")
    if "goaway" in msg_lower:
        return t("err_goaway")
    if _live_error_code(err) == 1008:
        return t("err_closed_1008").format(error=msg)
    if any(k in kind.lower() or k in msg_lower for k in ("connection", "socket", "timeout", "gaierror", "network")):
        return t("err_network").format(kind=kind)
    if "soundcard" in msg_lower:
        return t("err_audio_device").format(error=msg)
    return f"{kind}: {msg}"


def clone_loop_for_retry(old_loop, base_kwargs: dict, loop_factory: Callable):
    """Çalışma anında değişen ses/durum alanlarını koruyarak yeni oturum kurar."""
    kwargs = dict(base_kwargs)
    if old_loop is not None:
        old_vars = vars(old_loop)
        for name in ("source_mic", "output_speaker", "volume", "muted", "vad_threshold"):
            if name in old_vars:
                kwargs[name] = getattr(old_loop, name)
    new_loop = loop_factory(**kwargs)
    if old_loop is not None:
        if getattr(old_loop, "is_paused", False):
            new_loop.pause()
        if getattr(old_loop, "_dub_exclude", False):
            new_loop.set_dub_exclude(True)
        new_loop._echo_notice_given = getattr(old_loop, "_echo_notice_given", False)
        set_capture_gain = getattr(new_loop, "set_capture_gain", None)
        if set_capture_gain is not None:
            set_capture_gain(getattr(old_loop, "_capture_gain", 1.0))
        handle = getattr(old_loop, "_resume_handle", None)
        # Sunucu belirteci kabul edip yenisini vermeden kapattıysa aynı belirteç
        # her denemeyi düşürebilir; o zaman bağlamsız başla.
        if handle and handle != getattr(old_loop, "_connected_handle", None):
            new_loop._resume_handle = handle
        new_loop._resumption_disabled = getattr(old_loop, "_resumption_disabled", False)
        # Bağlantı yokken seçilen aygıt eski nesnede bekliyor.
        if getattr(old_loop, "_has_pending_input", None) is True:
            new_loop.swap_input(old_loop._pending_input)
        if getattr(old_loop, "_has_pending_output", None) is True:
            new_loop.swap_output(old_loop._pending_output)
    new_loop._announce_reconnect = True
    return new_loop


def run_with_retries(
    get_loop: Callable,
    *,
    rebuild_loop: Callable | None = None,
    stopping=None,
    retry_now=None,
    delays: tuple[float, ...] = RETRY_DELAYS,
    on_error: Callable[[BaseException, bool], None] | None = None,
    on_permanent: Callable[[BaseException], None] | None = None,
    on_reconnecting: Callable[[int, int, float], None] | None = None,
    on_exhausted: Callable[[BaseException], None] | None = None,
) -> BaseException | None:
    """GUI ve CLI için ortak, artan beklemeli yeniden bağlanma döngüsü.

    ``retry_now`` olayı beklemeyi erken bitirir; durduran taraf ``stopping``
    ile birlikte onu da kurmalıdır.

    Normal bitişte veya durdurma olayında None, kullanıcı kesintisinde
    KeyboardInterrupt/CancelledError, kalıcı/tükenen hatada ilgili istisnayı döndürür.
    """
    retries = 0
    while stopping is None or not stopping.is_set():
        current = get_loop()
        try:
            asyncio.run(current.run())
            return None
        except (KeyboardInterrupt, asyncio.CancelledError) as stopped:
            return stopped
        except BaseException as exc:
            if stopping is not None and stopping.is_set():
                return None
            root_err = _worker_error(exc)
            if isinstance(root_err, (KeyboardInterrupt, asyncio.CancelledError)):
                return root_err
            connected_at = getattr(current, "connected_at", 0.0)
            session_established = isinstance(connected_at, (int, float)) and connected_at > 0
            renewal = _is_planned_renewal(root_err) or (
                getattr(current, "_renew_requested", False)
                and _is_retryable_error(root_err, session_established=session_established)
            )
            if on_error is not None:
                on_error(root_err, renewal)
            if not _is_retryable_error(root_err, session_established=session_established):
                if on_permanent is not None:
                    on_permanent(root_err)
                return root_err
            if session_established and time.monotonic() - connected_at >= 30.0:
                retries = 0
            retries += 1
            if retries <= len(delays):
                delay = 0.5 if renewal else delays[retries - 1]
                if retry_now is not None:
                    retry_now.clear()
                if on_reconnecting is not None:
                    on_reconnecting(retries, len(delays), delay)
                wake = retry_now if retry_now is not None else stopping
                if wake is not None:
                    # Durdurma, clear() ile bekleme arasında gelmiş olabilir.
                    if stopping is None or not stopping.is_set():
                        wake.wait(delay)
                    if stopping is not None and stopping.is_set():
                        return None
                else:
                    try:
                        time.sleep(delay)
                    except KeyboardInterrupt as interrupted:
                        return interrupted
                if rebuild_loop is not None and (stopping is None or not stopping.is_set()):
                    rebuild_loop()
            else:
                if on_exhausted is not None:
                    on_exhausted(root_err)
                return root_err
    return None
