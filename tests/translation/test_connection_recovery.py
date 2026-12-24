"""API kopmaları: sınırlı yeniden deneme, iptal ve Windows bildirimi."""

import asyncio
import ctypes
import queue
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ahenk.gui.app import App
from ahenk.system.notifications import _NOTIFYICONDATAW, WindowsNotifier
from ahenk.translation.reconnect import (
    RETRY_DELAYS,
    _is_retryable_error,
    _worker_error,
    clone_loop_for_retry,
    format_user_error,
    run_with_retries,
)


@pytest.mark.parametrize("error", [
    ConnectionResetError("peer reset"),
    TimeoutError(),
    RuntimeError("keepalive ping timeout"),
    RuntimeError("Service unavailable"),
    type("RemoteProtocolError", (Exception,), {})("peer closed"),
    type("Closed", (Exception,), {"rcvd": SimpleNamespace(code=1011)})("internal error"),
    type("Closed", (Exception,), {"code": 1000})("normal closure"),
    type("ServerError", (Exception,), {"code": 503})("unavailable"),
])
def test_transient_errors_are_retryable(error):
    assert _is_retryable_error(error)


@pytest.mark.parametrize("error", [
    RuntimeError("API_KEY_INVALID"),
    RuntimeError("quota exceeded"),
    type("Closed", (Exception,), {"rcvd": SimpleNamespace(code=1008)})("policy violation"),
    RuntimeError("Giriş ses aygıtı hatası"),
    type("ClientError", (Exception,), {"code": 401})("unauthorized"),
])
def test_permanent_errors_are_not_retried(error):
    assert not _is_retryable_error(error)


def test_nested_task_group_errors_are_unwrapped():
    network = ConnectionResetError("reset")
    error = ExceptionGroup("outer", [ExceptionGroup("inner", [network])])
    assert _worker_error(error) is network
    permanent = RuntimeError("API_KEY_INVALID")
    assert _worker_error(ExceptionGroup("mixed", [network, permanent])) is permanent


@pytest.mark.parametrize("reason", [
    "1008 (policy violation) Maximum session duration exceeded",
    "1008 (policy violation) Session has expired",
    "1008 (policy violation) Session time limit exceeded",
])
def test_session_limits_are_not_misreported_as_access_denied(reason):
    error = RuntimeError(reason)
    assert _is_retryable_error(error)
    message = format_user_error(error)
    assert "Google projesinin Gemini Live erişimi reddedildi" not in message
    assert reason in message


def test_generic_1008_retries_only_after_session_was_established():
    error = RuntimeError("1008 (policy violation)")
    assert not _is_retryable_error(error)
    assert _is_retryable_error(error, session_established=True)


def test_explicit_access_denial_stays_permanent_in_long_sessions():
    error = RuntimeError("1008 (policy violation) Your project has been denied access. Please contact support.")
    assert not _is_retryable_error(error, session_established=True)
    assert "Live erişimi reddedildi" in format_user_error(error)


def test_invalid_key_takes_priority_over_generic_1008_message():
    message = format_user_error(RuntimeError("1008 policy violation: API_KEY_INVALID"))
    assert "Geçersiz API anahtarı" in message


def run_worker(monkeypatch, outcomes, *, stop_during_wait=False, stable=False, established=False):
    made = []
    waits = []
    stopping = threading.Event()
    retry_now = threading.Event()

    class FakeLoop:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)
            self.connected_at = 0.0
            made.append(self)

        async def run(self):
            result = outcomes[len(made) - 1]
            if established and len(made) == 1:
                self.connected_at = time.monotonic()
            if stable and len(made) == 3:
                self.connected_at = time.monotonic() - 60
            if isinstance(result, BaseException):
                raise result

        def pause(self):
            self.is_paused = True

        def set_dub_exclude(self, enabled):
            self._dub_exclude = enabled

    def wait(delay):
        waits.append(delay)
        if stop_during_wait:
            stopping.set()
        return stopping.is_set()

    monkeypatch.setattr(retry_now, "wait", wait)
    monkeypatch.setattr("ahenk.gui.panels.session._create_audio_loop", FakeLoop)
    monkeypatch.setattr("ahenk.gui.panels.session.log_exception", lambda *_: None)
    first = FakeLoop(source_mic="current input", output_speaker="current output", volume=0.5,
                     muted=True, vad_threshold=0.01, is_paused=True, _dub_exclude=True)
    app = SimpleNamespace(_session_id=7, _stopping=stopping, _retry_now=retry_now, loop_obj=first,
                          _loop_kwargs={}, log_queue=queue.Queue())
    App._run(app)
    return list(app.log_queue.queue), made, waits


def test_backoff_covers_minutes_then_one_notification(monkeypatch):
    messages, made, waits = run_worker(monkeypatch, [ConnectionError("network")] * 12)
    assert len(made) == 12  # İlk kopma + on bir yeniden bağlanma.
    assert waits[:5] == [2, 4, 8, 15, 30]
    assert waits == sorted(waits) and 180 <= sum(waits) <= 300
    assert messages.count(("connection_failed", 7)) == 1
    assert messages[-1] == ("__stopped__", 7)
    for loop in made[1:]:
        assert loop.source_mic == "current input"
        assert loop.output_speaker == "current output"
        assert loop.volume == 0.5
        assert loop.muted and loop.is_paused and loop._dub_exclude


def test_worker_retries_1008_after_active_session_then_notifies(monkeypatch):
    messages, made, waits = run_worker(monkeypatch, [
        RuntimeError("1008 policy violation"), *[ConnectionError("network")] * 11,
    ], established=True)
    assert len(made) == 12
    assert waits == list(RETRY_DELAYS)
    assert messages.count(("connection_failed", 7)) == 1


def test_worker_does_not_retry_explicit_access_denial_after_active_session(monkeypatch):
    messages, made, waits = run_worker(monkeypatch, [
        RuntimeError("1008 policy violation: Your project has been denied access."),
    ], established=True)
    assert len(made) == 1
    assert not waits
    assert not any(isinstance(msg, tuple) and msg[0] == "connection_failed" for msg in messages)


def test_goaway_renewal_reconnects_without_a_network_error_log(monkeypatch):
    messages, made, waits = run_worker(monkeypatch, [
        ConnectionError("Gemini Live GoAway: sunucu bağlantının yenilenmesini istedi."),
        None,
    ])
    assert waits == [0.5]
    assert made[1]._announce_reconnect is True
    assert any("Yeniden bağlanılıyor (1/11)" in str(m) for m in messages)
    assert not any(isinstance(m, str) and m.startswith("\n[hata]") for m in messages)
    assert not any(isinstance(m, tuple) and m[0] == "connection_failed" for m in messages)


def test_successful_reconnect_does_not_notify(monkeypatch):
    messages, made, _ = run_worker(monkeypatch, [ConnectionError("network"), None])
    assert len(made) == 2
    assert messages[-2][0] == "transcript_boundary"
    assert not any(isinstance(msg, tuple) and msg[0] == "connection_failed" for msg in messages)


def test_manual_stop_during_retry_does_not_notify(monkeypatch):
    messages, made, _ = run_worker(monkeypatch, [ConnectionError("network")], stop_during_wait=True)
    assert len(made) == 1
    assert not any(isinstance(msg, tuple) and msg[0] == "connection_failed" for msg in messages)


def test_stable_connection_resets_retry_budget(monkeypatch):
    # İlk iki deneme harcanır, üçüncü bağlantı 60 sn yaşayınca sayaç baştan başlar.
    messages, made, waits = run_worker(monkeypatch, [ConnectionError("network")] * 14, stable=True)
    assert len(made) == 14
    assert waits == [2, 4, *RETRY_DELAYS]
    assert messages.count(("connection_failed", 7)) == 1


def test_cancellation_does_not_retry_or_notify(monkeypatch):
    messages, made, waits = run_worker(monkeypatch, [asyncio.CancelledError()])
    assert len(made) == 1 and not waits
    assert messages == [("__stopped__", 7)]


def test_retry_now_and_stop_end_the_wait_early():
    class Loop:
        async def run(self):
            raise ConnectionError("network")

    for action in ("retry", "stop"):
        stopping, retry_now, seen = threading.Event(), threading.Event(), []

        def on_reconnecting(attempt, _total, _delay, *, action=action, stopping=stopping, retry_now=retry_now, seen=seen):
            seen.append(attempt)
            if action == "stop" or attempt == 2:
                stopping.set()  # Bekleme başlamadan gelen durdurma da kaçmamalı.
            threading.Timer(0.05, retry_now.set).start()

        started = time.monotonic()
        assert run_with_retries(
            Loop, stopping=stopping, retry_now=retry_now, delays=(20, 20), on_reconnecting=on_reconnecting,
        ) is None
        assert time.monotonic() - started < 5
        assert seen == ([1] if action == "stop" else [1, 2])


@pytest.mark.parametrize("error, retryable", [
    (OSError(22, "Ağa ulaşılamıyor", None, 10051), True),
    (OSError("Multiple exceptions: [WinError 1231] Ağ konumuna erişilemiyor, [Errno 10065] yok"), True),
    (OSError(22, "Aygıt hazır değil", None, 21), False),
])
def test_localized_windows_network_errors_are_retryable(error, retryable):
    assert _is_retryable_error(error) is retryable


def test_reconnect_keeps_context_and_pending_devices():
    from ahenk.translation.loop import SystemAudioLoop

    mic, new_mic, speaker = (SimpleNamespace(id=n, name=n) for n in ("mic", "new", "speaker"))
    base = {"src": "en", "dst": "tr", "source_mic": mic, "api_key": "key"}
    old = SystemAudioLoop(**base)
    old._resume_handle = "h1"
    old.swap_input(new_mic)
    old.swap_output(speaker)
    new = clone_loop_for_retry(old, base, SystemAudioLoop)
    assert new._resume_handle == "h1"
    assert new._take_pending_input() == (new_mic, True)
    assert new._take_pending_output() == (speaker, True)

    # Bu belirteçle açılan bağlantı yenisini vermeden koptuysa bağlamsız başla.
    new._connected_handle = "h1"
    assert clone_loop_for_retry(new, base, SystemAudioLoop)._resume_handle is None
    new._resume_handle = "h2"
    assert clone_loop_for_retry(new, base, SystemAudioLoop)._resume_handle == "h2"


@pytest.mark.parametrize("error, handles, kept", [
    (type("Closed", (Exception,), {"rcvd": SimpleNamespace(code=1008)})("session not found"), ["h1", None], None),
    (ConnectionResetError("reset"), ["h1"], "h1"),
])
def test_rejected_resume_handle_falls_back_to_a_new_session(error, handles, kept):
    from ahenk.translation.loop import SystemAudioLoop

    used = []

    class Connection:
        def __init__(self, config):
            self.handle = config.session_resumption.handle

        async def __aenter__(self):
            used.append(self.handle)
            if self.handle:
                raise error
            return "session"

        async def __aexit__(self, *_args):
            return None

    loop = SystemAudioLoop("en", "tr", None, "key")
    loop._resume_handle = "h1"
    loop.client = SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(
        connect=lambda model, config: Connection(config))))
    if kept:
        with pytest.raises(ConnectionResetError):
            asyncio.run(loop._connect_new())
    else:
        assert asyncio.run(loop._connect_new())[1] == "session"
    assert used == handles
    assert loop._resume_handle == kept


def fake_notifier():
    notifier = WindowsNotifier.__new__(WindowsNotifier)
    notifier._data = _NOTIFYICONDATAW()
    notifier._data.cbSize = ctypes.sizeof(notifier._data)
    notifier._added = False
    notifier._notify = Mock(return_value=True)
    return notifier


def test_native_notification_add_modify_and_cleanup():
    notifier = fake_notifier()
    assert notifier.show("Ahenk — bağlantı kesildi", "İnternet bağlantınızı kontrol edin.")
    assert notifier._data.szInfoTitle == "Ahenk — bağlantı kesildi"
    assert notifier._data.szInfo == "İnternet bağlantınızı kontrol edin."
    assert notifier._data.dwInfoFlags == 2
    assert notifier.show("Again", "Message")
    notifier.close()
    notifier.close()
    assert [call.args[0] for call in notifier._notify.call_args_list] == [0, 1, 1, 2]


def test_notification_failure_is_reported_and_cleaned_up():
    notifier = fake_notifier()
    notifier._notify.side_effect = [True, False, True]
    assert not notifier.show("Failure", "Message")
    assert not notifier._added
    assert [call.args[0] for call in notifier._notify.call_args_list] == [0, 1, 2]


def test_no_notification_when_icon_cannot_be_added():
    notifier = fake_notifier()
    notifier._notify.return_value = False
    assert not notifier.show("Failure", "Message")
    assert notifier._notify.call_count == 1
