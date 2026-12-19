"""live_translate regresyon testleri. Ağ gerektirmez (istemci taklit edilir).

Kilitlenen bug'lar:
- run() içinde session/kuyruk atamasının düşmesi (AttributeError: 'NoneType').
- soundcard akışlarının thread'ler arası paylaşılması (GetCurrentPadding
  erişim ihlali): yakalama tek thread'de, oynatma loop thread'inde olmalı.
- google-genai SDK alan adı kayması (audio_transcription_config kaldırıldı).
"""

import asyncio
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import pytest

from audio import pcm16_to_float, to_16k_mono
from devices import pick_loopback
from loop import SystemAudioLoop, build_config, merge_transcript


def test_resample_48k_stereo_to_16k_mono():
    t = np.arange(960) / 48000
    frame = np.stack(
        [0.5 * np.sin(2 * np.pi * 440 * t)] * 2, axis=1
    ).astype(np.float32)
    pcm = to_16k_mono(frame)
    assert len(pcm) == 320 * 2  # 20 ms @16k mono int16
    assert to_16k_mono(np.zeros((960, 2), dtype=np.float32)) == bytes(640)

def test_resample_1d_mono():
    mono_1d = np.zeros(960, dtype=np.float32)
    pcm = to_16k_mono(mono_1d)
    assert len(pcm) == 640


def test_pcm16_to_float_stays_in_unit_range():
    pcm = np.array([0, 32767, -32768, 16384], dtype=np.int16).tobytes()
    f = pcm16_to_float(pcm)
    assert f.dtype == np.float32
    assert abs(float(f[3]) - 0.5) < 1e-4
    assert float(np.max(np.abs(f))) <= 1.0 + 1e-6
def test_pcm16_to_float_handles_odd_and_short_bytes():
    assert pcm16_to_float(b"").size == 0
    assert pcm16_to_float(b"\x00").size == 0
    # 5 bytes -> truncated to 4 bytes (2 int16 samples) without crash
    f = pcm16_to_float(b"\x00\x00\x00\x40\xff")
    assert f.size == 2


def test_pcm16_to_float_carries_odd_byte_across_packets():
    leftover = bytearray()
    samples = np.array([1000, -2000, 3000, -4000], dtype=np.int16).tobytes()
    first = pcm16_to_float(samples[:3], leftover)
    assert first.size == 1
    assert bytes(leftover) == samples[2:3]
    rest = pcm16_to_float(samples[3:], leftover)
    assert not leftover
    joined = np.concatenate([first, rest])
    assert np.array_equal(joined, pcm16_to_float(samples))



def test_build_config_matches_installed_sdk(monkeypatch):
    from loop import DEFAULT_MODEL

    assert DEFAULT_MODEL == "models/gemini-4-live-translate"
    monkeypatch.delenv("GEMINI_LIVE_MODEL", raising=False)
    assert SystemAudioLoop("en", "tr", None, "dummy_key").model == "models/gemini-4-live-translate"
    monkeypatch.setenv("GEMINI_LIVE_MODEL", "models/custom-live")
    assert SystemAudioLoop("en", "tr", None, "dummy_key").model == "models/custom-live"
    assert SystemAudioLoop("en", "tr", None, "dummy_key", model="models/explicit-live").model == "models/explicit-live"

    cfg = build_config("en", "tr")
    assert cfg.translation_config.target_language_code == "tr"
    assert cfg.response_modalities == ["AUDIO"]
    assert cfg.input_audio_transcription.language_codes == ["en"]
    auto = build_config(None, "tr")
    assert auto.translation_config.target_language_code == "tr"
    assert not auto.input_audio_transcription.language_codes


def test_live_translate_leaves_context_compression_to_server():
    # Ayarlardaki erişim testi ve canlı çeviri aynı oturum ayarını kullanmalı.
    probe = build_config(None, "tr")
    live = SystemAudioLoop("en", "tr", None, "dummy_key").config
    assert probe.context_window_compression is None
    assert live.context_window_compression is None


def test_merge_transcript_joins_deltas_and_cumulative():
    full, delta = merge_transcript("", "Onlar da dedi")
    assert delta == "Onlar da dedi"
    full, delta = merge_transcript(full, " ki gördüğün gibi")
    assert full == "Onlar da dedi ki gördüğün gibi"
    assert delta == " ki gördüğün gibi"
    full, delta = merge_transcript("Onlar da", "Onlar da dedi")
    assert full == "Onlar da dedi"
    assert delta == " dedi"

def test_post_drops_oldest_chunk_when_queue_full():
    loop = SystemAudioLoop("en", "tr", None, "dummy_key")
    loop.out_queue = asyncio.Queue(maxsize=2)
    loop._post("chunk1")
    loop._post("chunk2")
    loop._post("chunk3")
    assert loop.out_queue.qsize() == 2
    assert loop.out_queue.get_nowait() == "chunk2"
    assert loop.out_queue.get_nowait() == "chunk3"


class _Ctx:
    def __init__(self, inner):
        self._inner = inner

    def __enter__(self):
        return self._inner

    def __exit__(self, *args):
        return False


class FakeMic:
    def recorder(self, **kwargs):
        return _Ctx(self)

    def record(self, numframes):
        time.sleep(0.005)
        t = np.arange(numframes) / 48000
        tone = 0.3 * np.sin(2 * np.pi * 440 * t)
        return np.stack([tone, tone], axis=1).astype(np.float32)


class FakeSpeaker:
    def __init__(self):
        self.played: list = []

    def player(self, **kwargs):
        return _Ctx(self)
    def play(self, data):
        self.played.append(np.asarray(data, dtype=np.float32).copy())


def _canned_response(text, finished=False):
    return SimpleNamespace(
        data=None,
        text=None,
        server_content=SimpleNamespace(
            output_transcription=SimpleNamespace(text=text, finished=finished),
            input_transcription=None,
        ),
    )


class FakeSession:
    def __init__(self):
        self.send_realtime_input = AsyncMock()
        self.send_client_content = AsyncMock()
        self.stop_event = asyncio.Event()

    def receive(self):
        return self._gen()
    async def _gen(self):
        yield _canned_response("Bir, iki")
        yield _canned_response(", üç.", finished=True)
        await asyncio.Event().wait()

class FakeConnect:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        return False


def _stub_client(session):
    return SimpleNamespace(
        aio=SimpleNamespace(
            live=SimpleNamespace(
                connect=lambda model, config: FakeConnect(session)
            )
        )
    )


def test_goaway_grace_uses_remaining_window_instead_of_cutting_now():
    from loop import _goaway_grace_seconds, _goaway_seconds

    soon = SimpleNamespace(time_left="60s")
    assert _goaway_seconds(soon) == 60
    assert _goaway_grace_seconds(soon) == 58
    assert _goaway_grace_seconds(SimpleNamespace(time_left="1.5s")) == 0.5
    assert _goaway_seconds(SimpleNamespace(time_left=SimpleNamespace(seconds=9, nanos=500_000_000))) == 9.5
    assert _goaway_grace_seconds(SimpleNamespace(time_left=None)) is None


def test_go_away_schedules_silent_handoff_without_cutting_audio():
    messages = []
    loop = SystemAudioLoop("en", "tr", None, "dummy_key", on_text=messages.append)
    scheduled = []

    class TaskGroup:
        def create_task(self, coro):
            scheduled.append(coro.cr_code.co_name)
            coro.close()
            return None

    class ExpiringSession:
        def receive(self):
            return self._gen()

        async def _gen(self):
            yield SimpleNamespace(
                data=None, text=None, server_content=None,
                go_away=SimpleNamespace(time_left="60s"),
            )
            await asyncio.Event().wait()

    loop._tg = TaskGroup()
    loop.session = ExpiringSession()

    async def _until_noted():
        task = asyncio.create_task(loop.receive())
        try:
            for _ in range(20):
                if loop._goaway_noted:
                    break
                await asyncio.sleep(0.01)
            assert loop._goaway_noted
            assert loop._renew_requested
            assert not task.done()
            assert len(scheduled) == 1
            assert scheduled == ["_handoff_session"]
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    try:
        asyncio.run(_until_noted())
        assert not any("oturumu yenileniyor" in str(message) for message in messages)
    finally:
        loop.close()


def test_handoff_swaps_socket_without_restarting_the_loop():
    messages = []
    loop = SystemAudioLoop("en", "tr", None, "dummy_key", on_text=messages.append)
    seen = []
    exited = []

    class CM:
        def __init__(self, session):
            self.session = session

        async def __aenter__(self):
            return self.session

        async def __aexit__(self, *args):
            exited.append(self.session)
            return False

    new_session = SimpleNamespace(name="new")

    def connect(*, model, config):
        seen.append(config)
        return CM(new_session)

    old_cm = CM(SimpleNamespace(name="old"))
    loop.client = SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(connect=connect)))
    loop.session = old_cm.session
    loop._session_cm = old_cm
    loop._session_generation = 1
    loop._resume_handle = "resume-token"
    loop._handoff_lock = asyncio.Lock()
    loop._goaway_noted = True

    asyncio.run(loop._handoff_session())

    assert loop.session is new_session
    assert loop._session_generation == 2
    assert not loop._goaway_noted
    assert seen[0].session_resumption.handle == "resume-token"
    assert exited == [old_cm.session]
    assert any(
        isinstance(m, tuple) and m[0] == "log" and "Yeniden bağlandı" in m[1]
        for m in messages
    )
    loop.close()


def test_reconnect_success_is_logged():
    heard: list = []
    session = FakeSession()
    loop_obj = SystemAudioLoop(
        "en", "tr", FakeMic(), "dummy-key",
        on_text=heard.append,
        console_input=False,
    )
    loop_obj.client = _stub_client(session)
    loop_obj._announce_reconnect = True
    errors: list = []
    worker = threading.Thread(target=_run_worker, args=(loop_obj, errors), daemon=True)
    worker.start()
    try:
        deadline = time.time() + 15
        while time.time() < deadline and not any(
            isinstance(m, tuple) and m[0] == "log" and "Yeniden bağlandı" in str(m[1])
            for m in heard
        ):
            time.sleep(0.05)
        assert any(
            isinstance(m, tuple) and m[0] == "log" and "Yeniden bağlandı" in str(m[1])
            for m in heard
        ), heard
    finally:
        loop_obj.request_stop()
        worker.join(timeout=20)
    assert not worker.is_alive()
    assert errors == []


def test_go_away_requests_reconnection_instead_of_access_denial():
    messages = []
    loop = SystemAudioLoop("en", "tr", None, "dummy_key", on_text=messages.append)

    class ExpiringSession:
        async def receive(self):
            yield SimpleNamespace(data=None, text=None, server_content=None,
                                  go_away=SimpleNamespace(time_left="10s"))

    loop.session = ExpiringSession()
    try:
        with pytest.raises(ConnectionError, match="GoAway"):
            asyncio.run(loop.receive())
        assert any("oturumu yenileniyor" in str(message) for message in messages)
    finally:
        loop.close()


def _run_worker(loop_obj, errors):
    try:
        asyncio.run(loop_obj.run())
    except asyncio.CancelledError:
        pass  # normal durdurma
    except Exception as e:  # noqa: BLE001
        errors.append(e)


def test_run_initializes_session_and_queues_then_stops():
    """Düşen init satırları (bug 2) bu testte AttributeError verirdi."""
    heard: list = []
    session = FakeSession()
    loop_obj = SystemAudioLoop(
        "en", "tr", FakeMic(), "dummy-key",
        output_speaker=FakeSpeaker(),
        on_text=heard.append,
        console_input=False,
    )
    loop_obj.client = _stub_client(session)
    errors: list = []
    t = threading.Thread(target=_run_worker, args=(loop_obj, errors), daemon=True)
    t.start()
    try:
        deadline = time.time() + 15
        while loop_obj.session is None and time.time() < deadline:
            time.sleep(0.05)
        assert loop_obj.session is not None, "session kurulamadı"
        deadline = time.time() + 15
        while not session.send_realtime_input.await_count and time.time() < deadline:
            time.sleep(0.05)
        assert session.send_realtime_input.await_count > 0, "ses akışı gönderilmedi"
        sent = session.send_realtime_input.await_args.kwargs["audio"]
        assert len(sent["data"]) == 640, "16k mono chunk boyutu yanlış"
        trans = "".join(m[1] for m in heard if isinstance(m, tuple) and m[0] == "trans")
        assert "Bir, iki, üç." in trans, f"çeviri metni gelmedi: {heard}"
        assert not any(isinstance(m, str) and "[çeviri]" in m for m in heard)
    finally:
        loop_obj.request_stop()
        t.join(timeout=20)
    assert not t.is_alive(), "worker durmadı"
    assert errors == [], f"worker hatası: {errors}"


def test_playback_converts_pcm16_to_unit_float():
    speaker = FakeSpeaker()
    session = FakeSession()
    loop_obj = SystemAudioLoop(
        "en", "tr", FakeMic(), "dummy-key",
        output_speaker=speaker,
        on_text=lambda *_: None,
        console_input=False,
    )
    loop_obj.client = _stub_client(session)
    errors: list = []
    t = threading.Thread(target=_run_worker, args=(loop_obj, errors), daemon=True)
    t.start()
    try:
        deadline = time.time() + 15
        while (loop_obj.audio_in_queue is None or loop_obj._loop is None) and time.time() < deadline:
            time.sleep(0.05)
        pcm = np.full(2400, 16384, dtype=np.int16).tobytes()
        loop_obj._loop.call_soon_threadsafe(loop_obj.audio_in_queue.put_nowait, pcm)
        deadline = time.time() + 5
        while not speaker.played and time.time() < deadline:
            time.sleep(0.05)
        assert speaker.played, "oynatma çağrılmadı"
        chunk = np.concatenate(speaker.played)
        assert chunk.dtype == np.float32
        assert float(np.max(np.abs(chunk))) <= 1.0 + 1e-5
        fade_n = max(2, int(24000 * 0.008))
        body = chunk[fade_n:] if chunk.size > fade_n else chunk
        assert abs(float(np.mean(body)) - 0.5) < 0.05
    finally:
        loop_obj.request_stop()
        t.join(timeout=20)
    assert errors == [], f"worker hatası: {errors}"


def test_request_stop_without_run_is_safe():
    loop_obj = SystemAudioLoop.__new__(SystemAudioLoop)
    loop_obj._loop = None
    loop_obj._stop = None
    loop_obj._cap_stop = __import__("threading").Event()
    loop_obj._play_stop = __import__("threading").Event()
    loop_obj._user_stop = __import__("threading").Event()
    loop_obj._play_q = None
    loop_obj.request_stop()  # yükseltmemeli
    assert loop_obj._user_stop.is_set()


@pytest.mark.parametrize("console_input", [False, True])
@pytest.mark.parametrize("stop_at", ["before_run", "connecting", "connected"])
def test_stop_prevents_audio_start_during_connection(monkeypatch, stop_at, console_input):
    async def scenario():
        entered = asyncio.Event()
        released = asyncio.Event()
        closed = asyncio.Event()
        events = []
        session = FakeSession()

        class DelayedConnect(FakeConnect):
            async def __aenter__(self):
                entered.set()
                try:
                    if stop_at == "connected":
                        # Stop arrives from the GUI as connection entry completes.
                        await asyncio.to_thread(loop_obj.request_stop)
                    else:
                        await released.wait()
                    return self._session
                except asyncio.CancelledError:
                    closed.set()
                    raise

            async def __aexit__(self, *args):
                closed.set()
                return False

        client = _stub_client(session)
        client.aio.live.connect = lambda **kwargs: DelayedConnect(session)
        monkeypatch.setattr("google.genai.Client", lambda **kwargs: client)
        loop_obj = SystemAudioLoop(
            "en", "tr", FakeMic(), "dummy-key",
            output_speaker=FakeSpeaker(), on_text=events.append,
            console_input=console_input,
        )
        started = []

        async def audio_started():
            started.append(True)

        monkeypatch.setattr(loop_obj, "listen_system", audio_started)
        monkeypatch.setattr(loop_obj, "play", audio_started)
        if stop_at == "before_run":
            loop_obj.request_stop()
        worker = asyncio.create_task(loop_obj.run())
        try:
            if stop_at != "before_run":
                await asyncio.wait_for(entered.wait(), timeout=2)
            if stop_at == "connecting":
                await asyncio.to_thread(loop_obj.request_stop)
            # wait() does not cancel the worker on timeout: stop must finish it.
            done, _ = await asyncio.wait({worker}, timeout=2)
            assert worker in done, "Durdur, bekleyen bağlantıyı iptal etmedi"
            with pytest.raises(asyncio.CancelledError):
                await worker
            assert not started, "Durdur sonrasında ses aygıtları başlatıldı"
            session.send_realtime_input.assert_not_awaited()
            assert not events, "Durdur sonrasında oturum çıktısı üretildi"
            if stop_at == "before_run":
                assert not entered.is_set(), "Durdurulmuş oturum bağlantı açtı"
            else:
                assert closed.is_set(), "Bekleyen bağlantı temizlenmedi"
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    asyncio.run(scenario())


def test_none_speaker_skips_playback_keeps_text():
    heard: list = []
    session = FakeSession()
    loop_obj = SystemAudioLoop(
        "en", "tr", FakeMic(), "dummy-key",
        output_speaker=None,
        on_text=heard.append,
        console_input=False,
    )
    loop_obj.client = _stub_client(session)
    errors: list = []
    t = threading.Thread(target=_run_worker, args=(loop_obj, errors), daemon=True)
    t.start()
    try:
        deadline = time.time() + 15
        while loop_obj.session is None and time.time() < deadline:
            time.sleep(0.05)
        assert loop_obj.session is not None, "session kurulamadı"
        deadline = time.time() + 15
        while not session.send_realtime_input.await_count and time.time() < deadline:
            time.sleep(0.05)
        trans = "".join(m[1] for m in heard if isinstance(m, tuple) and m[0] == "trans")
        assert "Bir, iki, üç." in trans, f"çeviri metni gelmedi: {heard}"
        assert loop_obj.audio_in_queue is None
        assert loop_obj._play_q is None
    finally:
        loop_obj.request_stop()
        t.join(timeout=20)
    assert not t.is_alive(), "worker durmadı"
    assert errors == [], f"worker hatası: {errors}"



@pytest.mark.device
def test_duplex_with_real_devices_stays_alive():
    """Gerçek aygıtlarla yakalama+oynatma: çökmeden (AV) akmalı.

    Eski desen (her chunk'ta ayrı thread'den COM çağrısı) bu testi
    erişim ihlaliyle öldürürdü; makinede aygıt yoksa atlanır.
    """
    try:
        import soundcard as sc

        source = pick_loopback(None)
        speaker = sc.default_speaker()
    except Exception:  # noqa: BLE001
        pytest.skip("ses aygıtı yok")
    heard: list = []
    session = FakeSession()
    loop_obj = SystemAudioLoop(
        "en", "tr", source, "dummy-key",
        output_speaker=speaker,
        on_text=heard.append,
        console_input=False,
    )
    loop_obj.client = _stub_client(session)
    # Oynatma yolunu da işlet: sentetik 24k ton kuyruğa doldurulur.
    tone = (0.2 * np.sin(2 * np.pi * 440 * np.arange(1024) / 24000) * 32767).astype(np.int16)
    errors: list = []
    t = threading.Thread(target=_run_worker, args=(loop_obj, errors), daemon=True)
    t.start()
    try:
        deadline = time.time() + 15
        while (loop_obj.audio_in_queue is None or loop_obj._loop is None) and time.time() < deadline:
            time.sleep(0.05)
        assert loop_obj.audio_in_queue is not None, "kuyruk kurulamadı"
        for _ in range(5):
            loop_obj._loop.call_soon_threadsafe(
                loop_obj.audio_in_queue.put_nowait, tone.tobytes())
        deadline = time.time() + 4.0
        while session.send_realtime_input.await_count == 0 and time.time() < deadline:
            time.sleep(0.05)
        assert session.send_realtime_input.await_count > 0, "yakalama akmadı"
    finally:
        loop_obj.request_stop()
        t.join(timeout=20)
    assert not t.is_alive(), "worker durmadı"
    assert errors == [], f"worker hatası: {errors}"

def test_build_config_text_only():
    cfg = build_config("en", "tr", modalities=["TEXT"])
    assert cfg.response_modalities == ["TEXT"]
    assert cfg.output_audio_transcription is None
    # Live Translation yalnız AUDIO yanıtını destekler; hoparlör yoksa ses yerelde atılır.
    loop_obj = SystemAudioLoop("en", "tr", FakeMic(), "dummy-key", output_speaker=None)
    assert loop_obj.config.response_modalities == ["AUDIO"]
    assert loop_obj.config.output_audio_transcription is not None


def test_capture_thread_device_disconnect_raises():
    class BrokenMic:
        name = "BrokenMic"
        def recorder(self, *args, **kwargs):
            raise RuntimeError("USB unplugged")

    loop_obj = SystemAudioLoop("en", "tr", BrokenMic(), "dummy-key", output_speaker=None)

    async def _run():
        loop_obj._loop = asyncio.get_running_loop()
        await loop_obj.listen_system()

    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(_run())
    assert "Giriş ses aygıtı hatası" in str(exc_info.value)


def test_play_thread_device_disconnect_raises():
    class BrokenSpeaker:
        name = "BrokenSpeaker"
        def player(self, *args, **kwargs):
            raise RuntimeError("Speaker unplugged")

    loop_obj = SystemAudioLoop("en", "tr", FakeMic(), "dummy-key", output_speaker=BrokenSpeaker())

    async def _run():
        loop_obj._loop = asyncio.get_running_loop()
        loop_obj.audio_in_queue = asyncio.Queue()
        await loop_obj.play()

    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(_run())
    assert "Çıkış ses aygıtı hatası" in str(exc_info.value)

def test_queue_drop_oldest_on_full_via_receive():
    """G03: receive() metodunun tam dolu audio_in_queue üzerinde en eskiyi atıp yeniyi eklemesini doğrula."""
    loop_obj = SystemAudioLoop("en", "tr", FakeMic(), "dummy-key", output_speaker=FakeSpeaker())
    loop_obj.audio_in_queue = asyncio.Queue(maxsize=2)
    # 2 eleman doldur
    loop_obj.audio_in_queue.put_nowait(b"oldest")
    loop_obj.audio_in_queue.put_nowait(b"middle")
    assert loop_obj.audio_in_queue.full()

    class StreamSession:
        def receive(self):
            async def _gen():
                # receive() bu veriyi alıp audio_in_queue'ya koyacak; dolu olduğu için 'oldest' atılmalı
                yield SimpleNamespace(data=b"newest", text=None, server_content=None)
                await asyncio.sleep(3600)
            return _gen()

    loop_obj.session = StreamSession()

    async def _run():
        task = asyncio.create_task(loop_obj.receive())
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(_run())
    assert loop_obj.audio_in_queue.qsize() == 2
    assert loop_obj.audio_in_queue.get_nowait() == b"middle"
    assert loop_obj.audio_in_queue.get_nowait() == (0, b"newest")


def test_g06_bounded_byte_queue_caps_latency():
    """G06: BoundedByteQueue toplam byte bütçesini aşan eski ses paketlerini atarak gecikmeyi sınırlar."""
    from loop import BoundedByteQueue
    bq = BoundedByteQueue(max_bytes=100)
    # 40'ar byte'lık 4 parça (toplam 160 byte > 100)
    bq.put_nowait(b"A" * 40)
    bq.put_nowait(b"B" * 40)
    bq.put_nowait(b"C" * 40)
    bq.put_nowait(b"D" * 40)

    # En eski A ve B atılmış olmalı; C ve D (80 byte <= 100) kalmalı
    item1 = bq.get(timeout=0.1)
    assert item1 == b"C" * 40
    item2 = bq.get(timeout=0.1)
    assert item2 == b"D" * 40
    assert bq.curr_bytes == 0
def test_receive_handles_both_audio_and_transcription():
    emitted = []
    loop_obj = SystemAudioLoop(
        "en", "tr", FakeMic(), "dummy-key",
        output_speaker=FakeSpeaker(),
        on_text=lambda msg: emitted.append(msg),
    )
    loop_obj.audio_in_queue = asyncio.Queue()

    class CombinedSession:
        def receive(self):
            async def _gen():
                yield SimpleNamespace(
                    data=b"\x01\x02\x03\x04",
                    text=None,
                    server_content=SimpleNamespace(
                        output_transcription=SimpleNamespace(text="Merged audio-text", finished=True),
                        input_transcription=None,
                    ),
                )
                await asyncio.sleep(3600)
            return _gen()

    loop_obj.session = CombinedSession()

    async def _run():
        task = asyncio.create_task(loop_obj.receive())
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(_run())
    assert not loop_obj.audio_in_queue.empty()
    assert loop_obj.audio_in_queue.get_nowait() == (0, b"\x01\x02\x03\x04")
    assert ("trans", "Merged audio-text") in emitted
    assert ("trans_end",) in emitted


def test_turn_complete_flushes_both_transcripts_without_finished_flags():
    emitted = []
    loop_obj = SystemAudioLoop("en", "tr", None, "dummy-key", on_text=emitted.append)

    class Session:
        async def receive(self):
            yield SimpleNamespace(data=None, text=None, server_content=SimpleNamespace(
                input_transcription=SimpleNamespace(text="Hello"),
                output_transcription=SimpleNamespace(text="Merhaba"),
                turn_complete=True,
            ))
            yield SimpleNamespace(data=None, text=None, server_content=SimpleNamespace(turn_complete=True))
            loop_obj._user_stop.set()

    try:
        loop_obj.session = Session()
        asyncio.run(loop_obj.receive())
        assert emitted == [("heard", "Hello"), ("trans", "Merhaba"), ("heard_end",), ("trans_end",)]
    finally:
        loop_obj.close()

def test_audio_converter_sample_rate_resampling():
    from audio import AudioConverter
    conv48 = AudioConverter(48000, 16000)
    total_bytes = sum(len(conv48.process(np.zeros(960, dtype=np.float32))) for _ in range(50))
    # 1 second of 48k input must produce 16k mono 16-bit samples = 32000 bytes
    assert total_bytes == 32000

    conv44 = AudioConverter(44100, 16000)
    total_bytes_44 = sum(len(conv44.process(np.zeros(882, dtype=np.float32))) for _ in range(50))
    # 1 second of 44.1k input must produce 16k mono 16-bit samples = 32000 bytes
    assert total_bytes_44 == 32000

def test_pause_resume_and_volume_controls():
    loop_obj = SystemAudioLoop("auto", "tr", "fake_mic", "test_key", volume=0.8, vad_threshold=0.01)
    assert not loop_obj.is_paused
    loop_obj.pause()
    assert loop_obj.is_paused
    loop_obj.resume()
    assert not loop_obj.is_paused

    loop_obj.set_volume(1.5)
    assert loop_obj.volume == 1.5
    loop_obj.set_volume(5.0)  # clamped to 2.0
    assert loop_obj.volume == 2.0
    loop_obj.set_muted(True)
    assert loop_obj.muted is True


def test_build_config_glossary_and_system_instruction():
    cfg = build_config(
        "en",
        "tr",
        system_instruction="Always translate in professional tone.",
    )
    assert cfg.system_instruction is not None
    assert "professional tone" in cfg.system_instruction.parts[0].text

    loop_obj = SystemAudioLoop(
        "en",
        "tr",
        "fake_mic",
        "test_key",
        glossary={"Kubernetes": "K8s", "Docker": "Konteyner"},
    )
    assert loop_obj.config.system_instruction is not None
    txt = loop_obj.config.system_instruction.parts[0].text
    assert "Kubernetes: K8s" in txt
    assert "Docker: Konteyner" in txt


def test_receive_latency_and_detected_language():
    emitted = []
    loop_obj = SystemAudioLoop("auto", "tr", "fake_mic", "test_key", on_text=emitted.append)
    loop_obj.audio_in_queue = asyncio.Queue()
    loop_obj._last_speech_time = time.monotonic() - 0.250  # 250 ms ago
    loop_obj._waiting_response = True

    class MockSession:
        def receive(self):
            async def _gen():
                yield SimpleNamespace(
                    data=b"\x00\x01",
                    text=None,
                    server_content=SimpleNamespace(
                        output_transcription=SimpleNamespace(text="Hello", finished=True),
                        input_transcription=SimpleNamespace(text="Bonjour", language_code="fr", finished=True),
                    ),
                )
                await asyncio.sleep(3600)
            return _gen()

    loop_obj.session = MockSession()

    async def _run():
        task = asyncio.create_task(loop_obj.receive())
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(_run())
    assert loop_obj.detected_src == "fr"
    assert ("detected_src", "fr") in emitted
    assert any(item[0] == "latency" and item[1] >= 200 for item in emitted if isinstance(item, tuple))

@pytest.mark.parametrize("output_id", ["dev_A", "dev_B", None])
def test_capture_routes_echo_to_silence_without_stopping_stream(output_id):
    """Aynı çıkışta yankı susturulur; farklı çıkış/Hiçbiri kaynak sesi korur."""
    posted = []

    class Mic(FakeMic):
        id = "dev_A"
        name = "Hoparlör A"
        isloopback = True

        def record(self, numframes):
            loop_obj._cap_stop.set()
            return np.full((numframes, 2), 0.1, dtype=np.float32)

    speaker = SimpleNamespace(id=output_id) if output_id else None
    loop_obj = SystemAudioLoop("en", "tr", Mic(), "key", output_speaker=speaker)
    loop_obj._post = posted.append
    loop_obj._playback_until = time.monotonic() + 10.0
    try:
        loop_obj._capture_inner()
        assert len(posted) == 1
        assert len(posted[0]["data"]) == 640
        assert bool(any(posted[0]["data"])) is (output_id != "dev_A")
        assert loop_obj.last_level > 0.3
    finally:
        loop_obj.close()

def test_capture_gain_restores_source_ducked_by_dubbing():
    """Dublaj oturum sesini kısınca yakalanan PCM eski düzeye geri yükselir."""
    posted = []

    class Mic(FakeMic):
        id = "mic"
        name = "Mikrofon"
        isloopback = False
        is_application = False

        def record(self, numframes):
            loop_obj._cap_stop.set()
            return np.full((numframes, 2), 0.02, dtype=np.float32)

    loop_obj = SystemAudioLoop("en", "tr", Mic(), "key", output_speaker=None)
    loop_obj._post = posted.append
    loop_obj.set_capture_gain(5.0)
    try:
        loop_obj._capture_inner()
        pcm = np.frombuffer(posted[0]["data"], dtype=np.int16).astype(np.float32) / 32768.0
        assert float(np.mean(pcm)) == pytest.approx(0.1, abs=0.01)
    finally:
        loop_obj.close()


def test_h13_audio_converter_anti_aliasing():
    """H13: 48 kHz -> 16 kHz dönüşümünde 8 kHz üstü frekanslar (örn 12 kHz) filtrelenmeli."""
    from audio import AudioConverter
    conv = AudioConverter(in_rate=48000, out_rate=16000)
    t = np.arange(48000) / 48000.0
    # 12 kHz sinyal
    sig_12k = (0.7 * np.sin(2 * np.pi * 12000.0 * t)).astype(np.float32)
    out_bytes = b""
    for chunk in np.array_split(sig_12k, 50):
        out_bytes += conv.process(chunk)
    out_samples = np.frombuffer(out_bytes, dtype=np.int16) / 32768.0
    # 12 kHz aliased genliği en az -30 dB (yaklaşık 0.02'den küçük) olmalı
    max_out = np.max(np.abs(out_samples[500:]))
    assert max_out < 0.02


def test_h14_play_thread_single_volume_scaling_and_mute_preroll():
    """H14: Ses kazancı bir kez uygulanmalı (çift ölçekleme olmamalı) ve mute preroll'u atlamamalı."""
    import queue
    played_blocks = []

    class RecordingPlayer:
        def __init__(self, **_kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            pass
        def play(self, data):
            played_blocks.append(np.array(data, copy=True))

    class MockSpeaker:
        name = "MockSpeaker"
        def player(self, **kwargs):
            return RecordingPlayer(**kwargs)

    # 1. Volume 0.5 test
    loop_obj = SystemAudioLoop("en", "tr", None, "key", output_speaker=MockSpeaker())
    loop_obj.volume = 0.5
    loop_obj._play_q = queue.Queue()

    # 1 saniyelik 0.8 genlikli float ses verisi
    raw_float = np.full(4000, 0.8, dtype=np.float32)
    pcm_bytes = (raw_float * 32767.0).astype(np.int16).tobytes()
    loop_obj._play_q.put(pcm_bytes)
    loop_obj._play_q.put(None)  # durma sinyali

    loop_obj._play_thread()

    assert len(played_blocks) > 0
    concatenated = np.concatenate(played_blocks)
    # Kazanç bir kez uygulanmış olmalı: 0.8 * 0.5 = ~0.4 (0.25 gibi çift çarpılmış olmamalı)
    fade_n = max(2, int(24000 * 0.008))
    body = concatenated[fade_n:] if concatenated.size > fade_n else concatenated
    assert np.allclose(body, 0.4, atol=0.02)
    assert abs(float(concatenated[0])) < 0.05

    # 2. Mute test (preroll tamponundayken bile mute sesi engellemeli)
    played_blocks.clear()
    loop_obj_muted = SystemAudioLoop("en", "tr", None, "key", output_speaker=MockSpeaker())
    loop_obj_muted.muted = True
    loop_obj_muted._play_q = queue.Queue()
    loop_obj_muted._play_q.put(pcm_bytes)
    loop_obj_muted._play_q.put(None)

    loop_obj_muted._play_thread()
    assert len(played_blocks) == 0


def _recording_speaker(played_blocks, on_play=None):
    class RecordingPlayer:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def play(self, data):
            block = np.array(data, copy=True)
            played_blocks.append(block)
            if on_play is not None:
                on_play(block)

    class MockSpeaker:
        name = "MockSpeaker"

        def player(self, **kwargs):
            return RecordingPlayer(**kwargs)

    return MockSpeaker()


def test_write_playback_releases_only_filled_frames():
    """Kısa paket, boş WASAPI alanının tamamını serbest bırakırsa çıt çıkar."""
    from loop import write_playback

    released: list[int] = []
    copied: list[int] = []

    class Player:
        channelmap = [0]

        def __init__(self, available: int):
            self.available = available

        def _render_available_frames(self):
            return self.available

        def _render_buffer(self, n):
            return [bytearray(n * 4)]

        def _render_release(self, n):
            released.append(n)

        def play(self, _data):
            raise AssertionError("başlatılmamış kuyruk bırakan play() kullanılmamalı")

    def memmove(dest, src, n):
        copied.append(n)
        dest[:n] = src

    wide = Player(4096)
    short = np.linspace(-0.2, 0.2, 300, dtype=np.float32)
    assert write_playback(wide, short, memmove=memmove) == 300
    assert released == [300]
    assert copied == [300 * 4]

    released.clear()
    copied.clear()
    periodic = Player(480)
    assert write_playback(periodic, np.zeros(1000, dtype=np.float32), memmove=memmove) == 1000
    assert released == [480, 480, 40]
    assert copied == [480 * 4, 480 * 4, 40 * 4]


@pytest.mark.parametrize("quick_resume", [False, True])
def test_pause_closes_player_without_finishing_the_queued_phrase(quick_resume, monkeypatch):
    import queue
    import loop

    writing = threading.Event()
    closed = threading.Event()
    playing_again = threading.Event()
    resume_sent = threading.Event()
    played = []
    opened = []
    thread_id = []

    class Player:
        def __enter__(self):
            thread_id.append(threading.get_ident())
            opened.append(self)
            return self

        def __exit__(self, *_args):
            assert threading.get_ident() == thread_id[-1]
            if self is opened[0]:
                closed.set()

    speaker = SimpleNamespace(player=lambda **_kwargs: Player())
    audio_loop = SystemAudioLoop("en", "tr", None, "key", output_speaker=speaker)
    audio_loop._play_q = queue.Queue()

    def fake_write(player, frames, *, stop):
        played.append((player, frames.copy()))
        if player is opened[0]:
            # Simulate a write blocked on WASAPI's full render buffer.
            writing.set()
            assert resume_sent.wait(2)
            assert stop()
            return 0
        playing_again.set()
        return len(frames)

    monkeypatch.setattr(loop, "write_playback", fake_write)
    stale = np.full(24000, 16000, dtype=np.int16).tobytes()
    fresh = np.full(2400, -16000, dtype=np.int16).tobytes()
    audio_loop._play_q.put((0, stale))
    audio_loop._play_q.put((0, stale))
    worker = threading.Thread(target=audio_loop._play_thread, daemon=True)
    worker.start()
    try:
        assert writing.wait(2)
        audio_loop.pause()
        assert not audio_loop.is_playing_audio()
        if quick_resume:
            audio_loop.resume()
        resume_sent.set()
        assert closed.wait(0.5)
        assert len(played) == 1
        if not quick_resume:
            audio_loop.resume()
        audio_loop._play_q.put((1, fresh))
        assert playing_again.wait(2)
        assert len(opened) == 2
        assert np.max(played[1][1]) <= 0
        assert np.min(played[1][1]) < -0.1
    finally:
        resume_sent.set()
        audio_loop.request_stop()
        worker.join(timeout=2)
    assert not worker.is_alive()


def test_soften_join_ramps_only_a_real_step():
    from audio import soften_join

    steady = np.full(64, 0.2, dtype=np.float32)
    assert soften_join(0.22, steady) is steady
    stepped = np.full(64, 0.9, dtype=np.float32)
    out = soften_join(0.1, stepped)
    assert out is not stepped
    assert abs(float(out[0]) - 0.1) < 1e-5
    assert abs(float(out[-1]) - 0.9) < 1e-5
    assert float(np.max(np.abs(np.diff(out)))) < 0.05


def test_play_thread_pushes_the_cushion_to_the_device_immediately():
    """İlk yastık Python'da 50 ms bekletilmez; paket aralığından önce cihaza yazılır."""
    import queue

    played_blocks = []
    started = threading.Event()
    sr = 24000
    preroll_n = int(sr * 0.08)
    fade_n = max(2, int(sr * 0.008))
    pcm = np.full(preroll_n, 16000, dtype=np.int16).tobytes()

    loop_obj = SystemAudioLoop(
        "en", "tr", None, "key",
        output_speaker=_recording_speaker(played_blocks, lambda _block: started.set()),
    )
    loop_obj._play_q = queue.Queue()
    seen: dict[str, object] = {}

    def feeder():
        try:
            time.sleep(0.02)
            loop_obj._play_q.put(pcm)
            seen["early"] = started.wait(0.04)
            seen["samples"] = sum(int(block.size) for block in played_blocks)
        finally:
            loop_obj._play_q.put(None)

    feeder_t = threading.Thread(target=feeder, daemon=True)
    feeder_t.start()
    loop_obj._play_thread()
    feeder_t.join(timeout=2)
    assert not feeder_t.is_alive()
    assert seen.get("early") is True, "yastık, paket boşluğu dolmadan cihaza yazılmadı"
    assert seen["samples"] == preroll_n - fade_n


def test_play_thread_stays_smooth_across_packet_gaps():
    """50 ms paket aralığı cümleyi bölmez; tek fade-in, dalga kaymaz."""
    import queue

    played_blocks = []
    sr = 24000
    fade_n = max(2, int(sr * 0.008))
    n = int(sr * 0.5)
    t = np.arange(n, dtype=np.float32) / np.float32(sr)
    sig = (0.4 + 0.1 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)
    pcm = np.clip(sig * 32767.0, -32768, 32767).astype(np.int16).tobytes()
    chunk = int(sr * 0.10) * 2

    loop_obj = SystemAudioLoop(
        "en", "tr", None, "key", output_speaker=_recording_speaker(played_blocks),
    )
    loop_obj._play_q = queue.Queue()

    def feeder():
        time.sleep(0.02)
        for i in range(0, len(pcm), chunk):
            loop_obj._play_q.put(pcm[i:i + chunk])
            time.sleep(0.05)
        loop_obj._play_q.put(None)

    feeder_t = threading.Thread(target=feeder, daemon=True)
    feeder_t.start()
    loop_obj._play_thread()
    feeder_t.join(timeout=5)

    assert played_blocks, "oynatma çağrılmadı"
    out = np.concatenate(played_blocks)
    assert out.size >= n - 1
    assert abs(float(out[0])) < 0.08
    m = min(out.size, sig.size)
    assert np.allclose(out[fade_n:m], sig[fade_n:m], atol=0.03)
    # Ara fade olsaydı 0.4±0.1 sinyal 0.2 altına inerdi
    assert float(np.min(out[fade_n:m])) > 0.25


def test_play_thread_ramps_to_silence_between_phrases():
    """Cümle arasındaki gerçek boşluk sıçramaz; ses iner, sonrakisi yeniden girer."""
    import queue

    played_blocks = []
    sr = 24000
    fade_n = max(2, int(sr * 0.008))
    n = int(sr * 0.12)
    pcm = np.full(n, int(0.55 * 32767), dtype=np.int16).tobytes()

    loop_obj = SystemAudioLoop(
        "en", "tr", None, "key", output_speaker=_recording_speaker(played_blocks),
    )
    loop_obj._play_q = queue.Queue()

    def feeder():
        time.sleep(0.02)
        loop_obj._play_q.put(pcm)
        time.sleep(0.2)
        loop_obj._play_q.put(pcm)
        loop_obj._play_q.put(None)

    feeder_t = threading.Thread(target=feeder, daemon=True)
    feeder_t.start()
    loop_obj._play_thread()
    feeder_t.join(timeout=3)

    assert played_blocks, "oynatma çağrılmadı"
    out = np.concatenate(played_blocks)
    assert out.size == 2 * n
    assert abs(float(out[0])) < 0.08
    assert float(np.min(out[n - fade_n:n + fade_n])) < 0.08
    assert float(np.mean(out[fade_n:n - fade_n])) > 0.4
    assert float(np.max(np.abs(np.diff(out)))) < 0.05


def test_vad_preserves_audio_timing_and_resumes_speech():
    """Uzun sessizlik paket atmaz; eşik altı giriş susturulur, konuşma geri gelir."""
    posted = []

    class Mic(FakeMic):
        blocks = 0

        def record(self, numframes):
            index = self.blocks
            self.blocks += 1
            if index == 81:
                loop_obj._cap_stop.set()
            level = 0.1 if index in (0, 81) else 0.001
            return np.full((numframes, 2), level, dtype=np.float32)

    loop_obj = SystemAudioLoop("en", "tr", Mic(), "key", vad_threshold=0.05)
    loop_obj._post = posted.append
    try:
        loop_obj._capture_inner()
        assert len(posted) == 82
        assert all(len(msg["data"]) == 640 for msg in posted)
        assert any(posted[0]["data"])
        assert all(not any(msg["data"]) for msg in posted[1:-1])
        assert any(posted[-1]["data"])
    finally:
        loop_obj.close()


def test_r02_merge_transcript_preserves_repeated_words():
    """R02: merge_transcript peş peşe gelen aynı kelimeleri (ha ha, no no) silmemeli."""
    # Tekrarlanan parçalar
    full, delta = merge_transcript("ha", "ha")
    assert full == "haha"
    assert delta == "ha"

    # Kümülatif büyüyen parça
    full, delta = merge_transcript("hello", "hello world")
    assert full == "hello world"
    assert delta == " world"

def test_r04_loop_close_and_finally_closes_client():
    """R04: loop_obj.close() metodu client kaynaklarını serbest bırakmalı."""
    from unittest.mock import MagicMock
    loop_obj = SystemAudioLoop("en", "tr", None, "key", output_speaker=None)
    mock_client = MagicMock()
    loop_obj.client = mock_client
    loop_obj.close()
    mock_client.close.assert_called_once()


class _NamedMic(FakeMic):
    def __init__(self, name):
        self.name = name
        self.isloopback = False
        self.channels = 2
        self.calls = 0

    def record(self, numframes):
        self.calls += 1
        return super().record(numframes)


def test_hotswap_input_keeps_session_alive():
    """Giriş hot-swap: çeviri oturumu ölmeden yeni cihaz devreye girer."""
    mic_a = _NamedMic("Mic A")
    mic_b = _NamedMic("Mic B")
    session = FakeSession()
    loop_obj = SystemAudioLoop(
        "en", "tr", mic_a, "dummy-key",
        output_speaker=FakeSpeaker(),
        on_text=lambda *_: None,
        console_input=False,
    )
    loop_obj.client = _stub_client(session)
    errors: list = []
    t = threading.Thread(target=_run_worker, args=(loop_obj, errors), daemon=True)
    t.start()
    try:
        deadline = time.time() + 15
        while session.send_realtime_input.await_count == 0 and time.time() < deadline:
            time.sleep(0.05)
        assert session.send_realtime_input.await_count > 0
        assert loop_obj.swap_input(mic_b) is True
        deadline = time.time() + 5
        while loop_obj.source_mic is not mic_b and time.time() < deadline:
            time.sleep(0.05)
        assert loop_obj.source_mic is mic_b
        assert loop_obj.swap_input(mic_b) is False  # aynı aygıt: no-op
        before = session.send_realtime_input.await_count
        time.sleep(0.4)
        assert session.send_realtime_input.await_count > before
        assert mic_b.calls > 0
        assert t.is_alive()
    finally:
        loop_obj.request_stop()
        t.join(timeout=20)
    assert not t.is_alive(), "worker durmadı"
    assert errors == [], f"worker hatası: {errors}"


def test_hotswap_output_to_none_and_back():
    """Çıkış hot-swap: hoparlör -> Hiçbiri -> hoparlör, oturum sağ kalır."""
    spk_a = FakeSpeaker()
    spk_b = FakeSpeaker()
    session = FakeSession()
    loop_obj = SystemAudioLoop(
        "en", "tr", FakeMic(), "dummy-key",
        output_speaker=spk_a,
        on_text=lambda *_: None,
        console_input=False,
    )
    loop_obj.client = _stub_client(session)
    errors: list = []
    t = threading.Thread(target=_run_worker, args=(loop_obj, errors), daemon=True)
    t.start()
    try:
        deadline = time.time() + 15
        while (loop_obj.audio_in_queue is None or loop_obj._loop is None) and time.time() < deadline:
            time.sleep(0.05)
        assert loop_obj.audio_in_queue is not None
        pcm = (np.full(2400, 16384, dtype=np.int16)).tobytes()
        loop_obj._loop.call_soon_threadsafe(loop_obj.audio_in_queue.put_nowait, pcm)
        deadline = time.time() + 5
        while not spk_a.played and time.time() < deadline:
            time.sleep(0.05)
        assert spk_a.played, "ilk hoparlör çalmadı"
        assert loop_obj.swap_output(None) is True
        deadline = time.time() + 5
        while loop_obj.output_speaker is not None and time.time() < deadline:
            time.sleep(0.05)
        assert loop_obj.output_speaker is None
        time.sleep(0.3)
        assert t.is_alive(), "drain modunda oturum öldü"
        assert loop_obj.swap_output(spk_b) is True
        deadline = time.time() + 5
        while loop_obj.output_speaker is not spk_b and time.time() < deadline:
            time.sleep(0.05)
        assert loop_obj.output_speaker is spk_b
        loop_obj._loop.call_soon_threadsafe(loop_obj.audio_in_queue.put_nowait, pcm)
        deadline = time.time() + 5
        while not spk_b.played and time.time() < deadline:
            time.sleep(0.05)
        assert spk_b.played, "yeni hoparlör devreye girmedi"
    finally:
        loop_obj.request_stop()
        t.join(timeout=20)
    assert not t.is_alive(), "worker durmadı"
    assert errors == [], f"worker hatası: {errors}"


def test_silent_playback_keeps_capture_flowing_after_speech(monkeypatch):
    """Sessiz yanıt paketleri ilk çeviriden sonra loopback girişini kilitlemez."""
    import queue
    import loop as loop_module

    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(loop_module, "time", SimpleNamespace(monotonic=lambda: clock.now))
    posted = []
    captured = []

    class Mic(FakeMic):
        id = "speaker"
        name = "Speaker"
        isloopback = True

        def record(self, numframes):
            loop_obj._cap_stop.set()  # Her oynatma diliminde tek yakalama bloğu.
            return np.full((numframes, 2), 0.1, dtype=np.float32)

    class Speaker(FakeSpeaker):
        id = "speaker"
        name = "Speaker"

        def play(self, data):
            super().play(data)
            loop_obj._cap_stop.clear()
            before = len(posted)
            loop_obj._capture_inner()
            captured.append(posted[before:])
            clock.now += len(data) / 24000

    speaker = Speaker()
    loop_obj = SystemAudioLoop("en", "tr", Mic(), "key", output_speaker=speaker)
    loop_obj._post = posted.append
    loop_obj._play_q = queue.Queue()
    speech = np.full(2048, 8192, dtype=np.int16).tobytes()
    # Nicemleme tabanındaki çok küçük örnekler de konuşma sayılmamalı.
    silence = np.full(2048, 1, dtype=np.int16).tobytes()
    for pcm in [speech, *([silence] * 8), speech]:
        loop_obj._play_q.put_nowait(pcm)
    loop_obj._play_q.put_nowait(None)
    try:
        loop_obj._play_thread()
        assert len(captured) >= 2
        assert all(len(batch) == 1 for batch in captured), "Gemini giriş akışı kesildi"
        assert all(batch[0]["mime_type"] == "audio/pcm;rate=16000" for batch in captured)
        assert all(len(batch[0]["data"]) == 640 for batch in captured)
        assert not any(captured[0][0]["data"]), "Çeviri sesi yeniden modele gönderildi"
        assert any(
            any(batch[0]["data"]) for batch in captured[1:-1]
        ), "Sessiz çıkış sonraki cümleyi engelledi"
        assert not any(captured[-1][0]["data"]), "İkinci çeviride yankı koruması kayboldu"
        assert loop_obj.last_level > 0.3, "Yankı koruması VU göstergesini dondurdu"
    finally:
        loop_obj.close()


class _FlakyRec:
    def __init__(self, mic):
        self._mic = mic

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def record(self, numframes):
        self._mic.calls += 1
        if self._mic.calls <= 2:
            raise RuntimeError("kısa kopma")
        time.sleep(0.005)
        t = np.arange(numframes) / 48000
        tone = 0.3 * np.sin(2 * np.pi * 440 * t)
        return np.stack([tone, tone], axis=1).astype(np.float32)


class _FlakyMic:
    name = "Flaky"
    isloopback = False
    channels = 2

    def __init__(self):
        self.calls = 0

    def recorder(self, **kwargs):
        return _FlakyRec(self)


def test_capture_recovers_after_transient_error():
    """Kısa giriş kopması oturumu öldürmez; akış kendiliğinden döner."""
    heard: list = []
    session = FakeSession()
    loop_obj = SystemAudioLoop(
        "en", "tr", _FlakyMic(), "dummy-key",
        output_speaker=FakeSpeaker(),
        on_text=heard.append,
        console_input=False,
    )
    loop_obj.client = _stub_client(session)
    errors: list = []
    t = threading.Thread(target=_run_worker, args=(loop_obj, errors), daemon=True)
    t.start()
    try:
        deadline = time.time() + 15
        while session.send_realtime_input.await_count == 0 and time.time() < deadline:
            time.sleep(0.05)
        assert session.send_realtime_input.await_count > 0, "akış geri dönmedi"
        assert t.is_alive()
        assert any("yeniden deneniyor" in str(m) for m in heard), f"uyarı loglanmadı: {heard}"
    finally:
        loop_obj.request_stop()
        t.join(timeout=20)
    assert not t.is_alive(), "worker durmadı"
    assert errors == [], f"worker hatası: {errors}"


def test_discontinuity_notice_once_at_threshold():
    emitted: list = []
    loop_obj = SystemAudioLoop(
        "en", "tr", FakeMic(), "dummy-key",
        output_speaker=FakeSpeaker(), on_text=emitted.append, console_input=False,
    )
    for _ in range(25):
        loop_obj._note_discontinuity()
    assert loop_obj._disc_count == 25
    notices = [m for m in emitted if "kesinti" in str(m)]
    assert len(notices) == 1, f"sürekli kesinti tek satırda kısılmalı: {notices}"


def test_capture_suppresses_discontinuity_warnings():
    """WASAPI kesinti uyarısı log'a taşmaz, sayaçta izlenir, akış sürer."""
    import warnings

    class WarnMic:
        name = "WarnMic"
        isloopback = False
        channels = 2

        def __init__(self):
            self.calls = 0

        def recorder(self, **kwargs):
            return WarnMic._Rec(self)

        class _Rec:
            def __init__(self, mic):
                self._mic = mic

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def record(self, numframes):
                self._mic.calls += 1
                warnings.warn("data discontinuity in recording", RuntimeWarning)
                t = np.arange(numframes) / 48000
                tone = 0.3 * np.sin(2 * np.pi * 440 * t)
                return np.stack([tone, tone], axis=1).astype(np.float32)

    mic = WarnMic()
    posted: list = []
    leaked: list[str] = []
    loop_obj = SystemAudioLoop(
        "en", "tr", mic, "dummy-key",
        output_speaker=FakeSpeaker(), on_text=lambda *_a: None, console_input=False,
    )
    loop_obj._post = lambda msg: posted.append(msg)
    orig_show = warnings.showwarning

    def _track(message, category, filename, lineno, file=None, line=None):
        leaked.append(str(message))
        return orig_show(message, category, filename, lineno, file, line)

    warnings.showwarning = _track
    t = threading.Thread(target=loop_obj._capture_thread, daemon=True)
    try:
        t.start()
        deadline = time.time() + 3
        while loop_obj._disc_count < 5 and time.time() < deadline:
            time.sleep(0.01)
        loop_obj._cap_stop.set()
        t.join(timeout=2.0)
    finally:
        warnings.showwarning = orig_show
    assert not t.is_alive()
    assert mic.calls >= 5
    assert len(posted) > 0, "uyarı bastırma akışı kesmemeli"
    assert loop_obj._disc_count >= 5, f"kesinti sayılmadı: {loop_obj._disc_count}"
    assert not any("data discontinuity" in m for m in leaked)


def test_unsupported_mic_fails_fast_with_guidance():
    """soundcard'ın açamadığı mikrofon sonsuz 'yeniden deneniyor' seline girmez.

    Gerçek raporda: `[Sistem] 24G4HA` -> `[Mikrofon]` swap'inden sonra
    `[uyarı] Giriş aygıtı sorunu (); ...` satırları art arda geldi; `str(e)`
    boş `AssertionError` idi (sürücü mix biçimi WAVE_FORMAT_EXTENSIBLE değil).
    Deterministik uyumsuzluk hızlı ve yol gösterici hataya dönüşmeli.
    """
    from loop import describe_audio_error

    class AssertMic:
        name = "Mikrofon (High Definition Audio Device)"
        isloopback = False
        channels = 2

        def recorder(self, **kwargs):
            raise AssertionError()

    emitted: list = []
    loop_obj = SystemAudioLoop(
        "en", "tr", AssertMic(), "dummy-key",
        output_speaker=FakeSpeaker(), on_text=emitted.append, console_input=False,
    )
    # Önce çalışan bir aygıt varmış gibi yap (hot-swap senaryosu: retry yolu).
    loop_obj._capture_opened_once = True
    errors: list = []
    t = threading.Thread(
        target=lambda: errors.append(_run_capture_expect_raise(loop_obj)),
        daemon=True,
    )
    t.start()
    t.join(timeout=5.0)
    assert not t.is_alive(), "desteklenmeyen aygıt thread'i kilitledi"
    assert errors and isinstance(errors[0], RuntimeError), f"beklenen RuntimeError: {errors}"
    text = str(errors[0])
    assert "48000" in text, f"yol gösterici mesaj yok: {text}"
    assert "()" not in text, f"boş hata metni sızdı: {text}"

    # Yardımcı da boş AssertionError'i açıklasın.
    hint = describe_audio_error(AssertionError(), AssertMic())
    assert "Mikrofon" in hint and "48000" in hint, f"ipucu yetersiz: {hint}"


def _run_capture_expect_raise(loop_obj):
    try:
        loop_obj._capture_thread()
    except BaseException as e:  # noqa: BLE001 - test bilerek yakalar
        return e
    return None


def test_device_label_helpers():
    """devices: görünen ad eşleme ve kimlik karşılaştırma."""
    from types import SimpleNamespace

    from devices import (
        NONE_OUTPUT,
        device_key,
        display_input_label,
        find_input_by_label,
        find_output_by_label,
    )

    loop_dev = SimpleNamespace(id="1", name="Hoparlör X", isloopback=True)
    mic_dev = SimpleNamespace(id="2", name="Mikrofon Y", isloopback=False)
    app_dev = SimpleNamespace(
        id="application:3:4", name="chrome.exe", isloopback=False, is_application=True
    )
    assert display_input_label(loop_dev) == "[Sistem] Hoparlör X"
    assert display_input_label(mic_dev) == "[Mikrofon] Mikrofon Y"
    assert display_input_label(app_dev) == "[Uygulama] chrome.exe"
    assert find_input_by_label([loop_dev, mic_dev], "[Sistem] Hoparlör X") is loop_dev
    assert find_input_by_label([loop_dev, mic_dev], "Mikrofon Y") is mic_dev
    assert find_input_by_label([loop_dev, mic_dev, app_dev], "[Uygulama] chrome.exe") is app_dev
    assert find_output_by_label([loop_dev], NONE_OUTPUT) is None
    assert find_output_by_label([loop_dev], "Hoparlör X") is loop_dev
    assert find_output_by_label([loop_dev], "Yok") is None
    assert device_key(None) == (None, None, None)
    assert device_key(loop_dev) != device_key(mic_dev)
    assert device_key(app_dev) != device_key(mic_dev)


def test_capture_falls_back_to_44100_and_mono_when_48k_fails():
    """48 kHz veya stereo açılmayan mikrofonda 44.1 kHz / mono geri-düşüşü çalışmalı."""
    attempts: list[tuple[int, int | None]] = []

    class Mic44kMono:
        name = "USB Podcast Mic"
        isloopback = False
        channels = 2

        def recorder(self, *, samplerate, blocksize=None, channels=None, **kwargs):
            ch = channels[0] if isinstance(channels, list) else channels
            attempts.append((samplerate, ch))
            if samplerate != 44100 or ch != 1:
                raise AssertionError("unsupported mix format")
            return self._Rec(samplerate)

        class _Rec:
            def __init__(self, rate: int):
                self._rate = rate

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def record(self, numframes: int):
                t_arr = np.arange(numframes) / self._rate
                tone = (0.25 * np.sin(2 * np.pi * 440 * t_arr)).astype(np.float32)
                return tone.reshape(-1, 1)

    emitted: list = []
    posted: list = []
    loop_obj = SystemAudioLoop(
        "en",
        "tr",
        Mic44kMono(),
        "dummy-key",
        output_speaker=FakeSpeaker(),
        on_text=emitted.append,
        console_input=False,
    )
    loop_obj._post = lambda msg: posted.append(msg)
    worker = threading.Thread(target=loop_obj._capture_thread, daemon=True)
    worker.start()
    deadline = time.time() + 3.0
    while len(posted) < 4 and time.time() < deadline:
        time.sleep(0.01)
    loop_obj._cap_stop.set()
    worker.join(timeout=2.0)

    assert not worker.is_alive()
    assert (48000, 2) in attempts
    assert (44100, 1) in attempts
    assert len(posted) >= 4
    # Her 20 ms 16 kHz mono int16 çerçevesi tam 640 bayt olmalı
    assert all(len(pkt["data"]) == 640 for pkt in posted)
    info_logs = [m[1] for m in emitted if isinstance(m, tuple) and m[0] == "log" and "44100" in m[1]]
    assert len(info_logs) == 1


def test_playback_active_emits_ducking_transitions_with_holdoff():
    """Oynatma aktifliği ve susturma/ses sıfırlama geçişleri playback_active yaymalı."""
    events: list = []
    loop_obj = SystemAudioLoop(
        "en",
        "tr",
        FakeMic(),
        "dummy-key",
        output_speaker=FakeSpeaker(),
        on_text=events.append,
        console_input=False,
    )
    assert loop_obj.is_playing_audio() is False
    loop_obj._playback_until = time.monotonic() + 0.25
    loop_obj._set_duck_active(True)
    loop_obj._set_duck_active(True)  # yinelenen bildirim gönderilmemeli
    assert loop_obj.is_playing_audio(hold_s=0.1) is True
    assert events.count(("playback_active", True)) == 1

    # Çeviri susturulunca anında playback_active=False bildirilmeli
    loop_obj.set_muted(True)
    assert loop_obj.is_playing_audio() is False
    assert events[-1] == ("playback_active", False)


def test_r11_audio_converter_fast_path_decimation_fidelity_and_continuity():
    from audio import AudioConverter

    duration_s = 0.5
    chunk_sizes = [137, 960, 419, 500, 1024, 333]
    for in_rate in (48000, 32000):
        n_samples = int(in_rate * duration_s)
        t_arr = np.arange(n_samples, dtype=np.float64) / in_rate
        mono = (0.5 * np.sin(2.0 * np.pi * 1000.0 * t_arr)).astype(np.float32)
        stereo = np.column_stack([mono, mono])

        single = AudioConverter(in_rate=in_rate, out_rate=16000)
        single_i16 = np.frombuffer(single.process(stereo), dtype=np.int16)

        chunked = AudioConverter(in_rate=in_rate, out_rate=16000)
        parts: list[bytes] = []
        pos = 0
        idx = 0
        while pos < n_samples:
            step = chunk_sizes[idx % len(chunk_sizes)]
            idx += 1
            raw = chunked.process(stereo[pos:pos + step])
            if raw:
                parts.append(raw)
            pos += step
        chunked_i16 = np.frombuffer(b"".join(parts), dtype=np.int16)

        assert chunked_i16.size == single_i16.size
        assert int(np.max(np.abs(chunked_i16.astype(np.int32) - single_i16.astype(np.int32)))) <= 1

        # Steady-state SNR (skipping initial FIR transient) vs ideal 16 kHz 1 kHz sine
        # Estimate phase/amplitude via quadrature projection to ignore constant FIR group delay.
        tail = single_i16[200:].astype(np.float64)
        tt = np.arange(tail.size, dtype=np.float64) / 16000.0
        cos_ref = np.cos(2.0 * np.pi * 1000.0 * tt)
        sin_ref = np.sin(2.0 * np.pi * 1000.0 * tt)
        a_cos = 2.0 * np.mean(tail * cos_ref)
        a_sin = 2.0 * np.mean(tail * sin_ref)
        fitted = a_cos * cos_ref + a_sin * sin_ref
        err = tail - fitted
        snr_db = 10.0 * np.log10(np.sum(fitted ** 2) / max(np.sum(err ** 2), 1e-12))
        assert snr_db > 60.0
