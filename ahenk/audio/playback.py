"""Çeviri sesini çıkış aygıtında çalma."""

from __future__ import annotations

import asyncio
import contextlib
import queue
import threading
import time

import numpy as np

from ahenk.audio.capture import describe_audio_error
from ahenk.audio.dsp import RECEIVE_SAMPLE_RATE, SpeedUp, cosine_fade, pcm16_to_float, soften_join
from ahenk.core.errors import AudioDeviceError
from ahenk.core.i18n import t as _t

# Çeviri konuşulandan hızlı gelirse birikir. CATCH_UP_FROM_S'den sonra oynatma
# hızlanır, ses ancak PLAY_BACKLOG_S dolarsa atlanır.
PLAY_BACKLOG_S = 10.0
CATCH_UP_FROM_S = 2.0
CATCH_UP_FULL_S = 5.0
CATCH_UP_SPEED = 1.25
DUCK_HOLD_S = 0.40
# Çalmaya başlamadan biriktirilen süre. Ağdan geç gelen paket sesi kestikçe büyür,
# bağlantı düzelince küçülür: gecikme yalnız gerektiği kadar artar.
CUSHION_MIN_S = 0.08
CUSHION_MAX_S = 0.30
CUSHION_STEP_S = 0.04
CUSHION_CALM_S = 60.0
LATE_PACKET_S = 0.4  # Daha uzun boşluk geç kalan paket değil, cümle arasıdır.
UNDERRUN_LEAD_S = 0.025  # Cihaz susmadan bu kadar önce son örnekler sessizliğe indirilir.
IDLE_WAIT_S = 0.5  # Çalacak ses yokken bekleme; yeni iş geleni uyandırır.


def catch_up_speed(backlog_s: float) -> float:
    """Bekleyen çeviri süresine göre oynatma hızı."""
    share = (backlog_s - CATCH_UP_FROM_S) / (CATCH_UP_FULL_S - CATCH_UP_FROM_S)
    return 1.0 + (CATCH_UP_SPEED - 1.0) * max(0.0, min(1.0, share))


def write_playback(player, frames: np.ndarray, *, stop=None, memmove=None) -> int:
    """Float32 çerçeveleri cihaza yaz; bırakılan çerçeve sayısı kopyalanan kadardır.

    soundcard `Player.play` boş alanın tamamını ister ve kısa verinin
    doldurmadığı kuyruğu da serbest bırakır. O kuyruk başlatılmamış bellek
    olduğundan her paket sınırında çıt duyulur. `_render_buffer` yoksa
    (test çiftleri) `play` kullanılır.
    """
    samples = np.asarray(frames, dtype=np.float32)
    if samples.size == 0 or (stop is not None and stop()):
        return 0
    if getattr(player, "_render_buffer", None) is None or getattr(player, "_render_release", None) is None:
        player.play(samples)
        return int(samples.shape[0] if samples.ndim > 1 else samples.size)

    if memmove is None:
        from soundcard.mediafoundation import _ffi
        memmove = _ffi.memmove

    channels = len(set(getattr(player, "channelmap", [0]))) or 1
    mono = np.ascontiguousarray(samples.reshape(-1) if samples.ndim == 1 else samples[:, 0])
    data = mono.reshape(-1, 1) if channels == 1 else np.tile(mono.reshape(-1, 1), (1, channels))
    data = np.ascontiguousarray(data, dtype=np.float32)
    total = int(data.shape[0])
    offset = 0
    while offset < total:
        if stop is not None and stop():
            break
        available = int(player._render_available_frames())
        if available <= 0:
            time.sleep(0.005)  # Dolu tampon ~120 ms yeter; sık sormanın yararı yok.
            continue
        count = min(available, total - offset)
        piece = np.ascontiguousarray(data[offset:offset + count])
        raw = piece.ravel().tobytes()
        if len(raw) != count * channels * 4:
            raise AudioDeviceError(_t("playback_frame_mismatch"))
        buffer = player._render_buffer(count)
        memmove(buffer[0], raw, len(raw))
        player._render_release(count)
        offset += count
    return offset


class BoundedByteQueue:
    """Ses gecikmesini sınırlandırmak için byte/süre bütçeli kuyruk (G06)."""

    def __init__(self, max_bytes: int = int(RECEIVE_SAMPLE_RATE * 2 * PLAY_BACKLOG_S), on_drop=None):
        self.max_bytes = max_bytes
        self._on_drop = on_drop  # Yer açmak için atılan bayt sayısıyla çağrılır.
        self.curr_bytes = 0
        self._q: queue.Queue[tuple[int, bytes] | bytes | None] = queue.Queue()
        self._lock = threading.Lock()

    @staticmethod
    def _size(item: tuple[int, bytes] | bytes) -> int:
        return len(item[1] if isinstance(item, tuple) else item)

    @property
    def seconds(self) -> float:
        """Çalınmayı bekleyen çevirinin süresi."""
        return self.curr_bytes / (RECEIVE_SAMPLE_RATE * 2)

    def put_nowait(self, item: tuple[int, bytes] | bytes | None) -> None:
        lost = 0
        with self._lock:
            if item is None:
                self._q.put_nowait(None)
                return
            self.curr_bytes += self._size(item)
            while self.curr_bytes > self.max_bytes and not self._q.empty():
                try:
                    dropped = self._q.get_nowait()
                    if dropped is not None:
                        lost += self._size(dropped)
                        self.curr_bytes = max(0, self.curr_bytes - self._size(dropped))
                except queue.Empty:
                    break
            self._q.put_nowait(item)
        if lost and self._on_drop is not None:
            self._on_drop(lost)

    def get(self, timeout: float | None = None) -> tuple[int, bytes] | bytes | None:
        item = self._q.get(timeout=timeout)
        with self._lock:
            if item is not None:
                self.curr_bytes = max(0, self.curr_bytes - self._size(item))
        return item


class PlaybackMixin:
    """SystemAudioLoop'un oynatma yarısı; aygıtın tek sahibi oynatma thread'idir."""

    # Takılan ses thread'inin yerine yenisi geçer; eskisi sahibi değişti diye çıkar.
    _play_owner: threading.Thread | None = None
    _cushion_s = CUSHION_MIN_S
    _cushion_changed_at = 0.0
    _late_packets = 0
    _late_longest_s = 0.0

    def _adapt_cushion(self, late_s: float, now: float) -> None:
        """Ses bitti ve yeni paket ``late_s`` sonra geldi: yastığı ağa uydur.

        Son anda yetişen paket de geçtir; ses o sırada sessizliğe indirilmiştir.
        """
        if -UNDERRUN_LEAD_S <= late_s < LATE_PACKET_S:
            self._late_packets += 1
            self._late_longest_s = max(self._late_longest_s, late_s)
            self._cushion_s = min(CUSHION_MAX_S, self._cushion_s + max(0.0, late_s) + CUSHION_STEP_S)
        elif now - self._cushion_changed_at >= CUSHION_CALM_S:
            self._cushion_s = max(CUSHION_MIN_S, self._cushion_s - CUSHION_STEP_S)
        else:
            return
        self._cushion_changed_at = now

    def _wake_player(self) -> None:
        """Boş kuyrukta uzun bekleyen oynatmaya durumun değiştiğini haber ver."""
        if self._play_q is not None:
            self._play_q.put_nowait(b"")

    def set_volume(self, val: float) -> None:
        self.volume = max(0.0, min(2.0, float(val)))
        if self.volume <= 0.0:
            self._set_duck_active(False)

    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted)
        if self.muted:
            self._set_duck_active(False)

    def is_playing_audio(self, hold_s: float = DUCK_HOLD_S) -> bool:
        """Çeviri sesi şu an duyulabilir biçimde çalıyor mu (kuyruk + tutma payı)."""
        if self.is_paused or self.muted or self.volume <= 0.0 or self.output_speaker is None:
            return False
        until = getattr(self, "_playback_until", 0.0)
        return until > 0.0 and time.monotonic() < until + max(0.0, float(hold_s))

    def _set_duck_active(self, active: bool) -> None:
        active = bool(active)
        if getattr(self, "_duck_active", False) == active:
            return
        self._duck_active = active
        self._emit_safely(("playback_active", active))

    def swap_output(self, new_speaker) -> bool:
        """Çalışan oynatmayı yeni çıkış aygıtına geçirir (None=text-only).

        Aynı aygıt (None dahil) ise False döner.
        """
        with self._io_lock:
            cur = self.output_speaker
            if new_speaker is None and cur is None and not self._has_pending_output:
                return False
            if new_speaker is not None and self._same_device(new_speaker, cur) and not self._has_pending_output:
                return False
            self._pending_output = new_speaker
            self._has_pending_output = True
        self._wake_player()
        return True

    def _take_pending_output(self):
        with self._io_lock:
            if not self._has_pending_output:
                return None, False
            dev = self._pending_output
            self._pending_output = None
            self._has_pending_output = False
            return dev, True

    def _peek_pending_output(self) -> bool:
        with self._io_lock:
            return self._has_pending_output

    def _revert_output(self, err: BaseException) -> bool:
        if self._output_fallback is None:
            return False
        failed, (previous,) = self.output_speaker, self._output_fallback
        self._output_fallback = None
        self.output_speaker = previous
        self._output_generation += 1
        self._note_revert(failed, previous, err)
        self._emit(("output_reverted", previous, failed))
        return True

    def _play_replaced(self) -> bool:
        return self._play_owner not in (None, threading.current_thread())

    def _play_over(self) -> bool:
        return self._play_stop.is_set() or self._user_stop.is_set() or self._play_replaced()

    def _play_thread(self):
        """Tek thread'de oynatma; hot-swap ve hata toleranslı.

        Bekleyen çıkış aygıtı bloklar arasında devreye alınır, eski player
        yalnızca bu thread içinde kapatılır. İlk açılış hatası yükseltilir,
        sonraki kopmalar oturumu öldürmeden yeniden denenir.
        """
        delay = 0.25
        try:
            while not self._play_over():
                self._playback_until = 0.0
                self._set_duck_active(False)
                pending_dev, has_pending = self._take_pending_output()
                if has_pending:
                    old = self.output_speaker
                    if self._output_fallback is None:
                        self._output_fallback = (old,)
                    self.output_speaker = pending_dev
                    self._output_generation += 1
                    old_name, new_name = (
                        getattr(device, "name", None) or _t("none_output_short") for device in (old, pending_dev)
                    )
                    if old_name != new_name:
                        self._note(f"[bilgi] {_t('output_changed').format(old=old_name, new=new_name)}\n")
                speaker = self.output_speaker
                if speaker is None:
                    self._output_fallback = None
                    self._play_drain_until_speaker_or_stop()
                    if self._play_over():
                        break
                    # Bekleyen aygıt geldi (veya stop): döngü başı yeniden değerlendirir.
                    continue
                while self.is_paused and not self._peek_pending_output():
                    self._play_heartbeat = time.monotonic()
                    if self._play_stop.wait(0.05) or self._play_over():
                        return
                if self._peek_pending_output():
                    continue
                try:
                    done_reason = self._play_inner(speaker)
                except Exception as e:
                    if self._play_over():
                        break
                    self._playback_until = 0.0
                    self._set_duck_active(False)
                    if self._output_fallback is not None and (
                        self._peek_pending_output() or self._revert_output(e)
                    ):
                        continue
                    if isinstance(e, AssertionError):
                        raise AudioDeviceError(
                            describe_audio_error(e, getattr(self, "output_speaker", None))
                        ) from e
                    if not self._play_opened_once:
                        raise
                    self._note(f"[uyarı] {_t('output_trouble').format(error=describe_audio_error(e))}\n")
                    # Yeniden denemeden önce kısa bekle; beklerken swap/stop gözet.
                    deadline = time.monotonic() + min(delay, 5.0)
                    delay = min(delay * 2.0, 5.0)
                    while time.monotonic() < deadline:
                        if self._play_over():
                            break
                        if self._peek_pending_output():
                            break
                        time.sleep(0.05)
                    continue
                delay = 0.25
                if self._play_over():
                    break
                if self._peek_pending_output():
                    continue
                if done_reason in ("swap", "paused"):
                    continue
                # Temiz kapanış (kuyruktaki None): test ve teardown davranışını koru.
                break
        finally:
            if not self._play_replaced():
                self._playback_until = 0.0
                self._set_duck_active(False)

    def _play_drain_until_speaker_or_stop(self):
        """Text-only modu: gelen sesi çalmadan tüket, aygıt/stop bekle."""
        while not self._play_over():
            if self._peek_pending_output():
                return
            q = self._play_q
            if q is None:
                time.sleep(0.05)
                self._play_heartbeat = time.monotonic()
                continue
            try:
                item = q.get(timeout=IDLE_WAIT_S)
            except queue.Empty:
                self._play_heartbeat = time.monotonic()
                continue
            self._play_heartbeat = time.monotonic()
            if item is None:
                return

    def _play_inner(self, speaker) -> str:  # noqa: C901 - tek player ömrünün ortak durumu.
        """Tek player ömrü; duraklatma veya aygıt değişimi player'ı kapatır.

        Yastık Python'da tutulursa cihaz boşalır, paket arasında sessizlik
        basar ve sonraki örnek sıfırdan girince çıt çıkar. Preroll dolunca
        ses (son 8 ms hariç) hemen WASAPI tamponuna yazılır. Tampon ~120 ms:
        paket gecikmesi bu süreyi aşmadan cihaz susmaz. Cümle bitmek
        üzereyken elde kalan son örnekler kosinüsle iner.
        """
        fade_n = max(2, int(RECEIVE_SAMPLE_RATE * 0.008))  # ~8 ms tıkırtı rampa
        device_block = int(RECEIVE_SAMPLE_RATE * 0.12)  # WASAPI tamponu, ~120 ms
        gap_end_s = 0.2
        split_n = 2048  # hot-swap tepkisi için oynatma dilimi
        pending: list[np.ndarray] = []
        pending_n = 0
        started = False
        queued_until = 0.0
        empty_since: float | None = None
        leftover = bytearray()
        speed_up = SpeedUp()
        generation = self._play_generation

        def _paused() -> bool:
            # Hızlı bir duraklat/devam çifti de eski WASAPI tamponunu kapatır.
            return self.is_paused or self._play_generation != generation

        def _halt() -> bool:
            return _paused() or self._play_over() or self._peek_pending_output()

        def _halt_reason() -> str:
            return "paused" if _paused() else "swap"

        if _halt():
            return _halt_reason()
        with speaker.player(
            samplerate=RECEIVE_SAMPLE_RATE, channels=1, blocksize=device_block
        ) as sp:
            self._play_opened_once = True
            self._output_fallback = None
            self._play_heartbeat = time.monotonic()

            def _play_chunk(audio_raw: np.ndarray) -> bool:
                """Dilimli oynatma; swap/stop görülürse False döner."""
                nonlocal queued_until
                if self.muted or self.volume <= 0.0 or audio_raw.size == 0:
                    return True
                if abs(self.volume - 1.0) > 1e-3:
                    audio_raw = np.clip(audio_raw * self.volume, -1.0, 1.0)
                pos = 0
                total = int(audio_raw.size)
                while pos < total:
                    if _halt():
                        return False
                    piece = audio_raw[pos:pos + split_n]
                    n = int(piece.size)
                    queued_until = max(queued_until, time.monotonic()) + n / RECEIVE_SAMPLE_RATE
                    # Sessiz PCM de oynatılır (zamanlama korunur), fakat yankı
                    # kapısını açık tutmaz. RMS eşiği -80 dBFS: nicemleme tabanı.
                    loud = float(np.dot(piece, piece)) > n * 1e-8
                    if loud:
                        self._playback_until = queued_until
                        self._set_duck_active(True)
                    elif getattr(self, "_duck_active", False) and time.monotonic() >= self._playback_until + DUCK_HOLD_S:
                        self._set_duck_active(False)

                    written = write_playback(sp, piece, stop=_halt)
                    self._play_heartbeat = time.monotonic()
                    if written < n:
                        queued_until -= (n - written) / RECEIVE_SAMPLE_RATE
                        if loud:
                            self._playback_until = queued_until
                        return False
                    pos += split_n
                return True

            def _commit_pending() -> bool:
                """Cihaza, fade kuyruğu hariç birikmiş sesi yaz."""
                nonlocal pending_n
                if pending_n <= fade_n:
                    return True
                buf = np.concatenate(pending)
                pending.clear()
                if not _play_chunk(buf[:-fade_n]):
                    return False
                pending.append(buf[-fade_n:].copy())
                pending_n = fade_n
                return True

            def _end_phrase(fade_in: bool) -> bool:
                """Kuyruğu sessizliğe indir; sonraki cümle yeniden fade-in yapsın."""
                nonlocal pending_n, started
                buf = np.concatenate(pending) if pending else np.empty(0, dtype=np.float32)
                pending.clear()
                pending_n = 0
                started = False
                leftover.clear()
                if buf.size == 0:
                    return True
                if fade_in:
                    buf = cosine_fade(buf, fade_n, fade_in=True)
                buf = cosine_fade(buf, fade_n, fade_in=False)
                return _play_chunk(buf)

            def _queue_audio(audio: np.ndarray) -> bool:
                nonlocal pending_n, started
                if audio.size == 0:
                    return True
                if pending and pending[-1].size:
                    audio = soften_join(float(pending[-1][-1]), audio)
                pending.append(audio)
                pending_n += int(audio.size)
                if not started:
                    if pending_n < int(RECEIVE_SAMPLE_RATE * self._cushion_s):
                        return True
                    buf = cosine_fade(np.concatenate(pending), fade_n, fade_in=True)
                    pending.clear()
                    pending.append(buf)
                    pending_n = int(buf.size)
                    started = True  # Yastık cihaza yazılır; Python'da yalnız fade kuyruğu kalır.
                return _commit_pending()

            while not _halt():
                # Yalnız çalarken sık bak: cümle sonu rampası ve kısma süresi buna bağlı.
                # Boştayken duraklatma ve aygıt değişimi kuyruğu _wake_player ile uyandırır.
                active = started or pending_n or getattr(self, "_duck_active", False)
                try:
                    packet = self._play_q.get(timeout=0.01 if active else IDLE_WAIT_S)
                except queue.Empty:
                    if _halt():
                        return _halt_reason()
                    self._play_heartbeat = time.monotonic()
                    now = time.monotonic()
                    if getattr(self, "_duck_active", False) and now >= self._playback_until + DUCK_HOLD_S:
                        self._set_duck_active(False)
                    if empty_since is None:
                        empty_since = now
                    elapsed = now - empty_since
                    remaining = queued_until - now
                    # Cihaz susmadan son örnekleri indir. Tampon çoktan bittiyse
                    # kuyruğu geri çalma: araya giren sessizliğin üstüne sıçrar.
                    if started and pending_n and remaining <= UNDERRUN_LEAD_S:
                        if remaining < 0.0:
                            pending.clear()
                            pending_n = 0
                            started = False
                            leftover.clear()
                        elif not _end_phrase(fade_in=False):
                            return _halt_reason()
                    elif pending_n and not started and elapsed >= gap_end_s:
                        if not _end_phrase(fade_in=True):
                            return _halt_reason()
                    elif started and not pending_n and elapsed >= gap_end_s:
                        started = False
                        leftover.clear()
                    continue
                except AttributeError:
                    # _play_q henüz yok (teardown yarışı): bekle.
                    time.sleep(0.05)
                    continue
                empty_since = None
                self._play_heartbeat = time.monotonic()
                if packet is None:
                    break
                if _halt():
                    return _halt_reason()
                packet_generation, pcm = packet if isinstance(packet, tuple) else (0, packet)
                if packet_generation != generation:
                    continue
                if pcm and not started and not pending_n and queued_until:
                    self._adapt_cushion(time.monotonic() - queued_until, time.monotonic())
                speed = catch_up_speed(getattr(self._play_q, "seconds", 0.0))
                if not _queue_audio(speed_up.process(pcm16_to_float(pcm, leftover), speed)):
                    return _halt_reason()
            if _halt():
                return _halt_reason()
            if started and pending:
                _play_chunk(np.concatenate(pending))
            else:
                _end_phrase(fade_in=True)  # Yastığı dolmamış kısa parça çıt yapmasın.
            return "done"
        return "done"

    def _count_lost_playback(self, size: int) -> None:
        self._lost_audio["playback_lost"] += size / (RECEIVE_SAMPLE_RATE * 2)

    async def play(self):
        self._play_task = asyncio.current_task()
        self._play_q = BoundedByteQueue(on_drop=self._count_lost_playback)
        done = asyncio.Event()
        err: list[BaseException] = []

        def _wrapper():
            failure = None
            try:
                self._play_thread()
            except BaseException as e:
                failure = e
            if self._play_replaced():
                return
            if failure is not None:
                err.append(failure)
            with contextlib.suppress(RuntimeError):
                self._loop.call_soon_threadsafe(done.set)

        def _start():
            self._play_heartbeat = time.monotonic()
            self._play_owner = threading.Thread(target=_wrapper, daemon=True)
            self._play_owner.start()

        self._restart_play = _start
        _start()
        done_task = asyncio.create_task(done.wait())
        try:
            while True:
                if self.audio_in_queue is None:
                    # Henüz kuyruk yok (text-only başlangıç yarışı): bekle.
                    await asyncio.sleep(0.1)
                    if done_task.done():
                        break
                    continue
                get_task = asyncio.create_task(self.audio_in_queue.get())
                finished, _ = await asyncio.wait(
                    [get_task, done_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if done_task in finished:
                    get_task.cancel()
                    if err and not self._play_stop.is_set():
                        raise AudioDeviceError(_t("output_error").format(error=err[0])) from err[0]
                    if not self._play_stop.is_set():
                        raise AudioDeviceError(_t("output_stopped"))
                    break
                bytestream = get_task.result()
                if self.is_paused:
                    continue
                try:
                    self._play_q.put_nowait(bytestream)
                except queue.Full:
                    with contextlib.suppress(queue.Empty):
                        self._play_q.get_nowait()
                    self._play_q.put_nowait(bytestream)
        finally:
            self._restart_play = None
            self._play_stop.set()
            if not done_task.done():
                done_task.cancel()
            try:
                if self._play_q is not None:
                    self._play_q.put_nowait(None)
            except queue.Full:
                with contextlib.suppress(queue.Empty):
                    self._play_q.get_nowait()
                with contextlib.suppress(queue.Full):
                    self._play_q.put_nowait(None)
            except AttributeError:
                pass
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(done.wait(), timeout=0.8)
            if self._play_task is asyncio.current_task():
                self._play_task = None
            if err and not self._user_stop.is_set():
                raise AudioDeviceError(_t("output_error").format(error=err[0])) from err[0]
