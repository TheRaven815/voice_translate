"""Gemini Live oturumu: yakala → çevir → oynat."""

from __future__ import annotations

import asyncio
import contextlib
import math
import os
import queue
import re
import sys
import threading
import time
from collections import deque
from functools import cached_property
from statistics import median
from types import SimpleNamespace
from typing import TYPE_CHECKING

from ahenk.audio.capture import SEND_MIME_TYPE, CaptureMixin, describe_audio_error, ensure_discontinuity_suppressed
from ahenk.audio.dsp import SEND_SAMPLE_RATE
from ahenk.audio.playback import BoundedByteQueue, PlaybackMixin
from ahenk.core.i18n import Status
from ahenk.core.i18n import t as _t
from ahenk.core.logger import get_logger, log_ignored
from ahenk.translation.latency import LatencyMeter
from ahenk.translation.reconnect import _live_error_code

if TYPE_CHECKING:
    from google.genai import types

# İçindeki "GoAway" yenilemeyi ağ kopmasından ayırır (reconnect._is_planned_renewal).
_GOAWAY_MESSAGE = "Gemini Live GoAway: the server asked to renew the session."
DEFAULT_MODEL = "models/gemini-4-live-translate"

# Google 20-40 ms'lik parça öneriyor. 40 ms ileti sayısını yarıya indirir,
# gecikmeye en çok 20 ms ekler.
SEND_CHUNK_BYTES = int(SEND_SAMPLE_RATE * 2 * 0.04)

LOST_AUDIO_NOTICE_S = 10.0  # Atlanan ses günlüğe en sık bu aralıkla yazılır.

# Bu süre ses vermeyen aygıt yeni bir thread'de yeniden açılır.
STALL_S = 6.0
STALL_RETRIES = 4


def _goaway_seconds(go_away) -> float | None:
    """GoAway.time_left süresini saniyeye çevirir; biçim tanınmazsa None."""
    raw = getattr(go_away, "time_left", None)
    if raw is None:
        raw = getattr(go_away, "timeLeft", None)
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if raw >= 0 else None
    total = getattr(raw, "total_seconds", None)
    if callable(total):
        try:
            value = float(total())
        except (TypeError, ValueError):
            value = None
        if value is not None and value >= 0:
            return value
    seconds = getattr(raw, "seconds", None)
    if isinstance(seconds, int) and not isinstance(raw, str):
        nanos = getattr(raw, "nanos", 0) or 0
        try:
            return float(seconds) + float(nanos) / 1_000_000_000
        except (TypeError, ValueError):
            pass
    text = str(raw).strip().lower()
    match = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", text)
    if match and any(match.groups()):
        hours = float(match.group(1) or 0)
        minutes = float(match.group(2) or 0)
        secs = float(match.group(3) or 0)
        return hours * 3600 + minutes * 60 + secs
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value >= 0 else None


def _resumption_rejected(err: BaseException) -> bool:
    """Sunucu session resumption alanını tanımıyorsa sessizce kapatmak için."""
    msg = str(err).lower()
    return any(token in msg for token in (
        "session_resumption", "sessionresumption", "unknown field",
        "cannot find field", "unknown name", "invalid json payload",
    ))


def build_config(
    src: str | None,
    dst: str,
    modalities: list[str] | None = None,
    system_instruction: str | None = None,
) -> types.LiveConnectConfig:
    from google.genai import types

    input_tr = types.AudioTranscriptionConfig(language_codes=[src] if src else None)
    mods = modalities or ["AUDIO"]
    out_tr = types.AudioTranscriptionConfig() if "AUDIO" in mods else None
    sys_inst = None
    if system_instruction:
        sys_inst = types.Content(parts=[types.Part(text=system_instruction)])
    # Live Translate bağlamı sunucuda yönetir; sıfır eşikler 1007 ile reddedilir.
    return types.LiveConnectConfig(
        response_modalities=mods,
        input_audio_transcription=input_tr,
        output_audio_transcription=out_tr,
        translation_config=types.TranslationConfig(
            target_language_code=dst,
        ),
        system_instruction=sys_inst,
    )


async def validate_live_api_key(api_key: str) -> None:
    """Anahtarı uygulamanın kullandığı gerçek Live modeliyle doğrular."""
    from google import genai

    client = genai.Client(http_options={"api_version": "v1beta"}, api_key=api_key)
    try:
        async with client.aio.live.connect(
            model=os.environ.get("GEMINI_LIVE_MODEL") or DEFAULT_MODEL,
            config=build_config(None, "tr"),
        ):
            return
    finally:
        await client.aio.aclose()
        client.close()


def merge_transcript(prev: str, incoming: str) -> tuple[str, str]:
    """Gelen parça delta veya kümülatif olabilir; (tam metin, eklenecek) döner."""
    if not incoming:
        return prev, ""
    if prev and len(incoming) > len(prev) and incoming.startswith(prev):
        return incoming, incoming[len(prev) :]
    return prev + incoming, incoming


class SystemAudioLoop(CaptureMixin, PlaybackMixin):
    def __init__(
        self,
        src: str | None,
        dst: str,
        source_mic,
        api_key: str,
        output_speaker=None,
        on_text=None,
        console_input: bool = True,
        model: str | None = None,
        volume: float = 1.0,
        muted: bool = False,
        vad_threshold: float = 0.0,
        system_instruction: str | None = None,
        glossary: dict[str, str] | list[str] | str | None = None,
    ):
        self.model = model or os.environ.get("GEMINI_LIVE_MODEL") or DEFAULT_MODEL
        # Arayüz bu nesneyi başlat/durdur için hemen kullanır. SDK'yı yalnız
        # bağlantıyı açan oturum thread'inde yükle.
        self.client = None
        self._api_key = api_key
        self.source_mic = source_mic
        self.output_speaker = output_speaker
        full_instruction = system_instruction or ""
        if glossary:
            if isinstance(glossary, dict):
                terms = "\n".join(f"- {k}: {v}" for k, v in glossary.items())
            elif isinstance(glossary, list):
                terms = "\n".join(f"- {item}" for item in glossary)
            else:
                terms = str(glossary).strip()
            glossary_text = f"Custom translation glossary and terminology:\n{terms}"
            full_instruction = (
                f"{full_instruction}\n\n{glossary_text}".strip()
                if full_instruction
                else glossary_text
            )
        self._config_args = (src, dst, full_instruction or None)
        self._emit = on_text or self._console_emit
        self.console_input = console_input
        self.volume = max(0.0, min(2.0, float(volume)))
        self.muted = bool(muted)
        self.vad_threshold = max(0.0, float(vad_threshold))
        self._paused = threading.Event()
        self._play_generation = 0
        self.detected_src: str | None = None
        self._latency = LatencyMeter()
        self.last_latency_ms: float = 0.0
        self.session = None
        self.connected_at: float = 0.0
        # Yeniden bağlanma başarısını ayrıca yazmak için; ilk bağlantıda kapalı.
        self._announce_reconnect = False
        self._goaway_noted = False
        self._renew_requested = False
        # GoAway'de ses hattını düşürmeden bir sonraki sokete geçmek için.
        self._resume_handle: str | None = None
        self._connected_handle: str | None = None  # Son bağlantının açıldığı belirteç.
        self._resumption_disabled = False
        self._session_generation = 0
        self._session_cm = None
        self._handoff_lock: asyncio.Lock | None = None
        self.audio_in_queue: asyncio.Queue | None = None
        self.out_queue: asyncio.Queue | None = None
        self._stop: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._cap_stop = threading.Event()
        self._play_stop = threading.Event()
        self._user_stop = threading.Event()
        self._play_q: queue.Queue | None = None
        self._bufs = {"heard": "", "trans": ""}
        self._active_stream: str | None = None
        self.last_level: float = 0.0
        self._playback_until: float = 0.0
        self._duck_active: bool = False
        self._fallback_rate_logged_gen: int = -1
        # --- Hot-swap + dayanıklılık durumu ---------------------------------
        # Ses thread'leri tek sahiplidir: soundcard COM nesneleri yalnızca
        # kendisini açan thread'de kapatılır. GUI/başka thread yalnızca
        # bekleyen aygıtı yazar; açma/kapama kararı ses thread'indedir.
        self._io_lock = threading.Lock()
        self._pending_input = None
        self._has_pending_input: bool = False
        self._pending_output = None
        self._has_pending_output: bool = False
        # (önceki aygıt,): yeni seçilen aygıt ses verene dek geri dönüş için.
        self._input_fallback: tuple | None = None
        self._output_fallback: tuple | None = None
        self._input_generation: int = 0
        self._output_generation: int = 0
        # Dublajın istediği dışlama; aynı hoparlörde _want_exclude bunu kendisi açar.
        self._dub_exclude = False
        self._dub_generation: int = 0
        # "Çeviri çalarken konuşma kaybolur" uyarısı oturumda bir kez yazılır.
        self._echo_notice_given: bool = False
        # Dublaj oturum düzeyinde kısarken yakalamayı eski düzeye çıkarır.
        self._capture_gain: float = 1.0
        self._capture_heartbeat: float = time.monotonic()
        self._play_heartbeat: float = time.monotonic()
        self._capture_opened_once: bool = False
        self._play_opened_once: bool = False
        self._stalls = {"input": 0, "output": 0}  # Üst üste yeniden açma sayısı.
        self._restarted_at = {"input": 0.0, "output": 0.0}
        self._restart_capture = None
        self._restart_play = None
        # Kuyruk dolunca atılan ses (saniye); yalnız olay döngüsünde değişir.
        self._lost_audio = {"playback_lost": 0.0, "capture_lost": 0.0}
        self._lost_notice_at = -math.inf
        # Saniyede iki örnek: gönderilmeyi ve çalınmayı bekleyen ses (sn).
        self._waiting_audio = {"send": deque(maxlen=20000), "play": deque(maxlen=20000)}
        self._play_task = None
        self._tg = None
        # WASAPI kesinti sayacı: 10 sn pencerede 20'yi bulunca aygıt başına
        # tek satır uyarı (kilitli; swap'e kadar tekrarlamaz).
        self._disc_count: int = 0
        self._disc_window_start: float = time.monotonic()
        self._disc_notice_given: bool = False
        self._disc_lock = threading.Lock()
        # soundcard importundaki 'always' filtresinin önüne geçen global susturma;
        # blok başına değil, bir kez kurulur.
        ensure_discontinuity_suppressed()

    @cached_property
    def config(self) -> types.LiveConnectConfig:
        src, dst, instruction = self._config_args
        return build_config(src, dst, modalities=["AUDIO"], system_instruction=instruction)

    def pause(self) -> None:
        if not self.is_paused:
            self._paused.set()
            self._play_generation += 1
            self._latency.reset()
            self._wake_player()

    def resume(self) -> None:
        self._paused.clear()

    @property
    def is_paused(self) -> bool:
        return self._paused.is_set()

    # -- Hot-swap API (thread-safe; çeviri oturumunu öldürmez) --------------
    @staticmethod
    def _device_key(dev) -> tuple:
        if dev is None:
            return (None, None, None)
        return (
            getattr(dev, "id", None),
            getattr(dev, "name", None),
            bool(getattr(dev, "isloopback", False)),
        )

    def _same_device(self, a, b) -> bool:
        ka, kb = self._device_key(a), self._device_key(b)
        if ka[0] is not None and kb[0] is not None:
            return ka == kb
        return ka[1] == kb[1] and ka[2] == kb[2] and ka[1] is not None

    def _emit_safely(self, message) -> None:
        """Alıcıdaki bir hata ses thread'ini durdurmasın."""
        try:
            self._emit(message)
        except Exception as exc:
            log_ignored(exc, "loop message")

    def _note(self, text: str) -> None:
        self._emit_safely(("log", text))

    def request_stop(self):
        """GUI'den thread-safe durdurma; worker zaten ölmüşse sessiz geç."""
        if hasattr(self, "_user_stop"):
            self._user_stop.set()
        self._cap_stop.set()
        self._play_stop.set()
        if self._play_q is not None:
            with contextlib.suppress(queue.Full, AttributeError):
                self._play_q.put_nowait(None)
        try:
            if self._loop is not None and self._stop is not None:
                self._loop.call_soon_threadsafe(self._stop.set)
        except RuntimeError:
            pass

    async def watch_stop(self):
        await self._stop.wait()

    async def send_text(self):
        q: queue.Queue[str] = queue.Queue()
        stop_evt = threading.Event()

        def _reader():
            while not stop_evt.is_set():
                try:
                    line = sys.stdin.readline()
                    if not line:
                        break
                    q.put(line)
                except (OSError, ValueError) as exc:  # Konsol kapandı.
                    log_ignored(exc, "console input")
                    break

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        try:
            while not (self._stop and self._stop.is_set()):
                try:
                    line = q.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.1)
                    continue
                text = line.strip()
                if text.lower() == "q":
                    break
                if text and self.session is not None:
                    from google.genai import types

                    content = types.Content(role="user", parts=[types.Part(text=text)])
                    await self.session.send_client_content(turns=content, turn_complete=True)
        finally:
            stop_evt.set()

    async def send_realtime(self):
        pending = bytearray()
        while True:
            pending += (await self.out_queue.get())["data"]
            if len(pending) < SEND_CHUNK_BYTES:
                continue
            msg = {"data": bytes(pending), "mime_type": SEND_MIME_TYPE}
            pending.clear()
            session = self.session
            if session is None:
                continue
            try:
                await session.send_realtime_input(audio=msg)
            except Exception:
                # Emekli sokete giden parça; yenisine bir kez daha ver.
                if session is not self.session and self.session is not None:
                    await self.session.send_realtime_input(audio=msg)
                else:
                    raise

    def _note_revert(self, failed, previous, err: BaseException) -> None:
        self._note("[uyarı] " + _t("device_reverted").format(
            failed=getattr(failed, "name", "?"),
            previous=getattr(previous, "name", None) or _t("none_output_short"),
            error=describe_audio_error(err, failed),
        ) + "\n")

    def _post(self, msg):
        try:
            self.out_queue.put_nowait(msg)
        except asyncio.QueueFull:
            try:
                dropped = self.out_queue.get_nowait()
                self._lost_audio["capture_lost"] += len(dropped["data"]) / (SEND_SAMPLE_RATE * 2)
            except asyncio.QueueEmpty:
                pass
            with contextlib.suppress(asyncio.QueueFull):
                self.out_queue.put_nowait(msg)

    def _console_emit(self, msg):
        if not isinstance(msg, tuple):
            print(msg, end="", flush=True)
            return
        kind = msg[0]
        if kind == "level":
            return
        if kind in ("heard", "trans"):
            if self._active_stream != kind:
                if self._active_stream is not None:
                    print()
                self._active_stream = kind
                print("Duyulan:\n" if kind == "heard" else "Çeviri:\n", end="", flush=True)
            print(msg[1], end="", flush=True)
        elif kind in ("heard_end", "trans_end"):
            if self._active_stream == kind.removesuffix("_end"):
                self._active_stream = None
            print("\n", flush=True)
        elif kind == "log" and len(msg) > 1:
            print(msg[1], end="", flush=True)

    def _handle_tr(self, stream: str, tr) -> None:
        if stream == "heard" and tr is not None:
            lang = getattr(tr, "language_code", None)
            if lang and lang != self.detected_src:
                self.detected_src = lang
                self._emit(("detected_src", lang))
        text = getattr(tr, "text", None) or ""
        if text:
            full, delta = merge_transcript(self._bufs[stream], text)
            self._bufs[stream] = full
            if delta:
                self._measure_latency(stream, delta)
                self._emit((stream, delta))
        if getattr(tr, "finished", False):
            self._finish_tr(stream)

    def _measure_latency(self, stream: str, delta: str) -> None:
        if self.is_paused:
            return
        now = time.monotonic()
        if stream == "heard":
            self._latency.heard(delta, now)
        elif (seconds := self._latency.translated(delta, now)) is not None:
            self.last_latency_ms = seconds * 1000.0
            self._emit(("latency", round(self.last_latency_ms, 1)))

    def _finish_tr(self, stream: str) -> None:
        self._latency.finish(stream)
        if self._bufs[stream]:
            self._bufs[stream] = ""
            self._emit((f"{stream}_end",))

    def _take_resume_handle(self, response) -> None:
        update = getattr(response, "session_resumption_update", None)
        if update is None:
            return
        handle = getattr(update, "new_handle", None)
        if getattr(update, "resumable", False) and handle:
            self._resume_handle = handle

    def _next_config(self):
        """Bir sonraki soket: varsa devam belirteci, yoksa yeni oturum."""
        from google.genai import types

        if self._resumption_disabled:
            return self.config
        try:
            return self.config.model_copy(update={
                "session_resumption": types.SessionResumptionConfig(
                    handle=self._resume_handle or None,
                ),
            })
        except Exception as exc:
            log_ignored(exc, "session resumption config")
            return self.config

    async def _aexit(self, cm) -> None:
        if cm is None:
            return
        try:
            await cm.__aexit__(None, None, None)
        except Exception as exc:
            log_ignored(exc, "close live session")

    async def _connect_new(self):
        config = self._next_config()
        if self.client is None:
            from google import genai

            if self._user_stop.is_set():
                raise asyncio.CancelledError("user stop")
            self.client = genai.Client(http_options={"api_version": "v1beta"}, api_key=self._api_key)
        if self._user_stop.is_set():
            raise asyncio.CancelledError("user stop")
        cm = self.client.aio.live.connect(model=self.model, config=config)
        try:
            session = await cm.__aenter__()
        except BaseException as exc:
            await self._aexit(cm)
            if isinstance(exc, Exception) and not self._resumption_disabled:
                if _resumption_rejected(exc):
                    self._resumption_disabled = True
                    return await self._connect_new()
                if self._resume_handle and _live_error_code(exc) in (400, 404, 1007, 1008):
                    # Belirtecin süresi dolmuş olabilir: bağlamsız, yeni oturum aç.
                    get_logger().info("Devam belirteci reddedildi, yeni oturum açılıyor: %s", exc)
                    self._resume_handle = None
                    return await self._connect_new()
            raise
        self._connected_handle = None if self._resumption_disabled else self._resume_handle
        return cm, session

    async def _close_session(self) -> None:
        cm = self._session_cm
        self._session_cm = None
        await self._aexit(cm)

    async def _handoff_session(self) -> None:
        """GoAway penceresinde yeni soketi aç, ses hattını yerinde değiştir.

        Mikrofon ve hoparlör açık kalır. Yeni soket ısınırken eski çeviri
        çalmaya devam eder; geçişten sonra eski soket kapanır.
        """
        if self._user_stop.is_set() or (self._stop is not None and self._stop.is_set()):
            return
        if self._handoff_lock is None:
            self._handoff_lock = asyncio.Lock()
        if self._handoff_lock.locked():
            return
        async with self._handoff_lock:
            if self._user_stop.is_set() or (self._stop is not None and self._stop.is_set()):
                return
            new_cm = None
            retired = None
            try:
                # Yavaş kısım (yeni soket) eski çeviri sürerken biter.
                # İki soketi birden okumak SDK'de çakışır; okumayı tek receive
                # döngüsü, geçişten sonra devralır.
                new_cm, new_session = await asyncio.wait_for(self._connect_new(), timeout=12)
                if self._user_stop.is_set() or (self._stop is not None and self._stop.is_set()):
                    raise asyncio.CancelledError()
                retired = self._session_cm
                self._session_cm = new_cm
                new_cm = None
                self.session = new_session
                self._session_generation += 1
                self._goaway_noted = False
                self._renew_requested = False
                self.connected_at = time.monotonic()
                self._note(f"[bilgi] {_t('reconnected_log')}\n")
                get_logger().info("Gemini Live bağlantısı kesintisiz yenilendi.")
                await asyncio.sleep(0.05)
                await self._aexit(retired)
                retired = None
            except asyncio.CancelledError:
                await self._aexit(new_cm)
                await self._aexit(retired)
                raise
            except Exception as exc:
                await self._aexit(new_cm)
                await self._aexit(retired)
                self._note(f"[uyarı] {_t('renew_fallback')}\n")
                get_logger().info("Sessiz GoAway yenilemesi olmadı: %s", exc)
                raise ConnectionError(_GOAWAY_MESSAGE) from exc

    def _schedule_goaway(self, go_away) -> None:
        """Kesintisiz el değiştir; TaskGroup yoksa eski sert yenilemeye düş."""
        if self._goaway_noted:
            return
        self._goaway_noted = True
        self._renew_requested = True
        left = _goaway_seconds(go_away)
        get_logger().info("Gemini Live GoAway alındı; bağlantı arka planda yenilenecek (kalan=%s).", left)
        tg = getattr(self, "_tg", None)
        if tg is None:
            self._note(f"[bilgi] {_t('session_renewing')}\n")
            raise ConnectionError(_GOAWAY_MESSAGE)
        try:
            tg.create_task(self._handoff_session())
        except Exception:
            raise ConnectionError(_GOAWAY_MESSAGE) from None

    async def receive(self):
        while not self._user_stop.is_set():
            session = self.session
            generation = self._session_generation
            if session is None:
                await asyncio.sleep(0.05)
                continue
            try:
                turn = session.receive()
                async for response in turn:
                    if generation != self._session_generation or session is not self.session:
                        break
                    self._take_resume_handle(response)
                    play_generation = self._play_generation
                    if (data := response.data) and not self.is_paused and self.audio_in_queue is not None:
                        try:
                            self.audio_in_queue.put_nowait((play_generation, data))
                        except asyncio.QueueFull:
                            try:
                                dropped = self.audio_in_queue.get_nowait()
                                self._count_lost_playback(BoundedByteQueue._size(dropped))
                            except asyncio.QueueEmpty:
                                pass
                            with contextlib.suppress(asyncio.QueueFull):
                                self.audio_in_queue.put_nowait((play_generation, data))
                    content = getattr(response, "server_content", None)
                    if content is not None:
                        self._handle_tr("heard", getattr(content, "input_transcription", None))
                        out_tr = getattr(content, "output_transcription", None)
                        if out_tr is not None:
                            self._handle_tr("trans", out_tr)
                        else:
                            text = response.text or ""
                            if text:
                                self._handle_tr("trans", SimpleNamespace(text=text))
                        if getattr(content, "turn_complete", False):
                            self._finish_tr("heard")
                            self._finish_tr("trans")
                    go_away = getattr(response, "go_away", None)
                    if go_away is not None:
                        # Eski soket çevirmeye devam eder; yeni soket arkada açılır.
                        self._schedule_goaway(go_away)
            except asyncio.CancelledError:
                raise
            except Exception:
                if generation != self._session_generation or session is not self.session:
                    continue
                raise
            # Çeviride turn_complete kuyruğu boşaltmaz: her cümle bir turn,
            # kuyruk silinince ses kesik kesik kalır.

    def _report_lost_audio(self, now: float) -> None:
        if now - self._lost_notice_at < LOST_AUDIO_NOTICE_S:
            return
        for key, seconds in self._lost_audio.items():
            if seconds >= 0.05:
                self._lost_notice_at = now
                self._lost_audio[key] = 0.0
                self._note(f"[uyarı] {_t(key).format(s=f'{seconds:.1f}')}\n")

    def _sample_waiting_audio(self) -> None:
        if self.out_queue is not None:
            self._waiting_audio["send"].append(self.out_queue.qsize() * 0.02)
        if self._play_q is not None:
            self._waiting_audio["play"].append(getattr(self._play_q, "seconds", 0.0))

    def _log_session_summary(self) -> None:
        """Gecikmenin sunucudan mı, bizim kuyruklarımızdan mı geldiğini günlüğe yazar."""
        latencies = self._latency.history
        if not latencies:
            return

        def usual_and_worst(values) -> str:
            return f"{median(values):.2f}/{max(values):.2f}" if values else "-"

        get_logger().info(
            "Oturum özeti (ortanca/en çok sn): çeviri gecikmesi %s (%d cümle), gönderim kuyruğu %s, "
            "oynatma kuyruğu %s; geç gelen paket %d (en uzun %.2f sn), ses yastığı %.2f sn.",
            usual_and_worst(latencies), len(latencies),
            usual_and_worst(self._waiting_audio["send"]), usual_and_worst(self._waiting_audio["play"]),
            self._late_packets, self._late_longest_s, self._cushion_s,
        )

    def _recover_stall(self, side: str, heartbeat: float, pending: bool, restart, now: float) -> None:
        """Yanıt vermeyen aygıtı yeni thread'de aç; takılan çağrı dışarıdan kesilemez."""
        silent = now - heartbeat
        if silent <= STALL_S:
            if heartbeat != self._restarted_at[side]:
                self._stalls[side] = 0  # Atış aygıttan geldi, yeniden açmadan değil.
            return
        tries = self._stalls[side]
        if restart is None:
            return
        # Kullanıcı başka aygıt seçtiyse takılı olanı bekleme.
        if not pending and (tries >= STALL_RETRIES or silent <= STALL_S * 2 ** tries):
            return
        self._stalls[side] = tries + 1
        if tries == 0:
            self._note(f"[uyarı] {_t(f'{side}_stalled')}\n")
        elif tries + 1 == STALL_RETRIES:
            self._note(f"[uyarı] {_t(f'{side}_unresponsive')}\n")
        restart()
        self._restarted_at[side] = self._capture_heartbeat if side == "input" else self._play_heartbeat

    async def _watch_audio(self):
        """Gözetmen: takılan aygıtı yeniden açar, atılan sesi günlüğe yazar ve
        text-only'den hoparlöre geçişte oynatma hattını oturumu öldürmeden kurar."""
        try:
            while True:
                await asyncio.sleep(0.5)
                if self._cap_stop.is_set() or self._user_stop.is_set():
                    return
                if self._stop is not None and self._stop.is_set():
                    return
                now = time.monotonic()
                self._report_lost_audio(now)
                self._sample_waiting_audio()
                self._recover_stall(
                    "input", self._capture_heartbeat, self._peek_pending_input(), self._restart_capture, now,
                )
                play_task = self._play_task
                play_alive = play_task is not None and not play_task.done()
                if play_alive:
                    self._recover_stall(
                        "output", self._play_heartbeat, self._peek_pending_output(), self._restart_play, now,
                    )
                # Text-only başladıktan sonra hoparlör seçildiyse hattı kur.
                wants_audio = self.output_speaker is not None or self._peek_pending_output()
                tg = getattr(self, "_tg", None)
                if wants_audio and not play_alive and tg is not None:
                    if self.audio_in_queue is None:
                        self.audio_in_queue = asyncio.Queue(maxsize=200)
                    try:
                        self._play_task = tg.create_task(self.play())
                    except RuntimeError as exc:  # Oturum tam bu sırada kapanıyor.
                        log_ignored(exc, "start playback")
        except asyncio.CancelledError:
            pass

    async def run(self):
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        run_task = asyncio.current_task()

        async def cancel_on_stop():
            await self._stop.wait()
            run_task.cancel()

        stop_task = asyncio.create_task(cancel_on_stop())
        try:
            # request_stop() may have run before the event loop was available.
            if self._user_stop.is_set():
                raise asyncio.CancelledError("user stop")
            self._handoff_lock = asyncio.Lock()
            # Bağlantı TaskGroup'un dışında açılır: bekleyen connect iptali
            # ExceptionGroup'a sarılmasın, GoAway el değişimi de aynı soketi
            # değiştirebilsin.
            cm, session = await self._connect_new()
            self._session_cm = cm
            self.session = session
            self._session_generation += 1
            self._goaway_noted = False
            if self._user_stop.is_set():
                raise asyncio.CancelledError("user stop")
            async with asyncio.TaskGroup() as tg:
                self.connected_at = time.monotonic()
                if self._emit is not None:
                    self._emit(("status", Status.LISTENING))
                if self._announce_reconnect:
                    self._note(f"[bilgi] {_t('reconnected_log')}\n")
                    get_logger().info("Gemini Live oturumu yeniden bağlandı.")
                self.audio_in_queue = (
                    asyncio.Queue(maxsize=200) if self.output_speaker is not None else None
                )
                self.out_queue = asyncio.Queue(maxsize=100)  # 20 ms'lik bloklarla 2 sn
                self._tg = tg
                self._play_task = None
                tg.create_task(self.send_realtime())
                tg.create_task(self.listen_system())
                tg.create_task(self.receive())
                tg.create_task(self._watch_audio())
                if self.output_speaker is not None:
                    self._play_task = tg.create_task(self.play())
                if self.console_input:
                    await self.send_text()
                else:
                    await self.watch_stop()
                raise asyncio.CancelledError("user stop")
        finally:
            self._log_session_summary()
            self._cap_stop.set()
            self._play_stop.set()
            self._tg = None
            stop_task.cancel()
            await asyncio.gather(stop_task, return_exceptions=True)
            await self._close_session()
            self.session = None
            if hasattr(self.client, "aio") and hasattr(self.client.aio, "aclose"):
                try:
                    await self.client.aio.aclose()
                except Exception as exc:
                    log_ignored(exc, "close live client")
            self.close()

    def close(self):
        """SDK istemci kaynaklarını serbest bırakır (R04)."""
        if hasattr(self.client, "close"):
            try:
                self.client.close()
            except Exception as exc:
                log_ignored(exc, "close live client")
