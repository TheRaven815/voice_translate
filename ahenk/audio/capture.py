"""Giriş aygıtından ses yakalama."""

from __future__ import annotations

import asyncio
import contextlib
import math
import re
import threading
import time
import warnings

import numpy as np

from ahenk.audio.dsp import CAPTURE_BLOCK, CAPTURE_RATE, SEND_SAMPLE_RATE, AudioConverter
from ahenk.audio.process_audio import process_audio_supported
from ahenk.core.errors import AudioDeviceError
from ahenk.core.i18n import t as _t
from ahenk.core.logger import get_logger, log_ignored

# Kayıt tamponu: okuma yine 20 ms bloklarla yapılır, ancak WASAPI tarafında
# ~100 ms'lik tampon tutulur; zamanlama dalgalanmalarında "data
# discontinuity" kesintileri azalır.
CAPTURE_BUFFER_BLOCKS = CAPTURE_BLOCK * 5
FALLBACK_CAPTURE_RATES = (CAPTURE_RATE, 44100, 32000, 24000, SEND_SAMPLE_RATE)
SEND_MIME_TYPE = f"audio/pcm;rate={SEND_SAMPLE_RATE}"
_DISC_RE = re.compile(r"data discontinuity", re.IGNORECASE)


def _is_discontinuity_warning(message) -> bool:
    """WASAPI 'data discontinuity' uyarısı mı? Öteki soundcard uyarıları gizlenmez."""
    return bool(_DISC_RE.search(str(message)))


def ensure_discontinuity_suppressed() -> None:
    """Konsol selini tek seferde keser (soundcard importundan SONRA çağrılmalı).

    soundcard, import sırasında `simplefilter('always',
    SoundcardRuntimeWarning)` koyar; bu ignore filtresi onun önüne geçip
    "data discontinuity" uyarılarının stderr'e düşmesini engeller. Blok başına
    değil, oturum başında bir kez kurulur (thread-safe, ucuz).
    """
    warnings.filterwarnings("ignore", message=".*data discontinuity.*")


class ExcludeCaptureError(RuntimeError):
    """Kendi sesimizi dışlayan yakalama açılamadı; aygıt döngüsüne dönülebilir."""


@contextlib.contextmanager
def open_capture_recorder(dev, *, exclude: bool = False):
    """Aygıtı tercih edilen 48 kHz biçiminde açar; sürücü mix uyumsuzluğunda
    (AssertionError/ValueError) yedek örnekleme hızlarını ve mono kanalı dener.
    (mic, samplerate, block_frames, channels, used_fallback) üretir.
    """
    if exclude:
        from ahenk.audio.process_audio import exclude_self_recorder
        try:
            cm = exclude_self_recorder(
                samplerate=CAPTURE_RATE, channels=2, blocksize=CAPTURE_BUFFER_BLOCKS,
            )
            mic = cm.__enter__()
        except Exception as exc:
            raise ExcludeCaptureError(str(exc) or type(exc).__name__) from exc
        with contextlib.ExitStack() as stack:
            stack.push(cm)
            yield mic, CAPTURE_RATE, CAPTURE_BLOCK, 2, False
        return

    pref_ch = 1 if getattr(dev, "channels", 2) == 1 else 2
    if getattr(dev, "is_application", False):
        cm = dev.recorder(
            samplerate=CAPTURE_RATE, channels=pref_ch, blocksize=CAPTURE_BUFFER_BLOCKS,
        )
        with cm as mic:
            yield mic, CAPTURE_RATE, CAPTURE_BLOCK, pref_ch, False
        return

    candidates: list[tuple[int, int]] = []
    for rate in FALLBACK_CAPTURE_RATES:
        if (rate, pref_ch) not in candidates:
            candidates.append((rate, pref_ch))
        if pref_ch != 1 and (rate, 1) not in candidates:
            candidates.append((rate, 1))

    first_err: BaseException | None = None
    chosen_cm = None
    chosen_mic = None
    chosen_rate = CAPTURE_RATE
    chosen_block = CAPTURE_BLOCK
    chosen_ch = pref_ch

    for rate, ch in candidates:
        block_frames = CAPTURE_BLOCK if rate == CAPTURE_RATE else max(1, int(round(rate * 0.02)))
        buf_blocks = block_frames * 5
        cm = None
        try:
            cm = dev.recorder(samplerate=rate, channels=ch, blocksize=buf_blocks)
            chosen_mic = cm.__enter__()
            chosen_cm = cm
            chosen_rate = rate
            chosen_block = block_frames
            chosen_ch = ch
            break
        except (AssertionError, ValueError) as exc:
            if cm is not None:
                try:
                    cm.__exit__(type(exc), exc, exc.__traceback__)
                except Exception as close_exc:
                    log_ignored(close_exc, "close capture device")
            if first_err is None:
                first_err = exc
            continue

    if chosen_cm is None:
        assert first_err is not None
        raise first_err

    try:
        yield (
            chosen_mic,
            chosen_rate,
            chosen_block,
            chosen_ch,
            (chosen_rate != CAPTURE_RATE or chosen_ch != pref_ch),
        )
    except BaseException as exc:
        if not chosen_cm.__exit__(type(exc), exc, exc.__traceback__):
            raise
    else:
        chosen_cm.__exit__(None, None, None)


def describe_audio_error(err: BaseException, dev=None) -> str:
    """Ses aygıtı hatasını tipi boş olsa bile açıklayıcı Türkçe mesaja çevirir.

    soundcard, bazı fiziksel mikrofonların sürücü mix biçimini
    (WAVE_FORMAT_EXTENSIBLE değil) `assert` ile reddeder; `str(e)` boş
    (`AssertionError: `) kalır ve kullanıcı `()` görür. Bu deterministik
    uyumsuzluk yeniden denemeyle düzelmez; paylaşımlı sürücü biçimini
    48000 Hz yapmak gerekir.
    """
    name = type(err).__name__
    msg = str(err).strip()
    base = f"{name}: {msg}" if msg else name
    if isinstance(err, AssertionError):
        devname = getattr(dev, "name", "?") if dev is not None else "?"
        return _t("audio_open_failed").format(error=base, name=devname)
    return base


def _is_same_endpoint(source, target) -> bool:
    """Giriş (loopback) ile çıkış aygıtının aynı fiziksel ses ucuna ait olup olmadığını doğrular."""
    if source is None or target is None:
        return False
    src_id = getattr(source, "id", None)
    dst_id = getattr(target, "id", None)
    if src_id is not None and dst_id is not None:
        return str(src_id) == str(dst_id)
    src_name = getattr(source, "name", None)
    dst_name = getattr(target, "name", None)
    if src_name is not None and dst_name is not None:
        s_name = str(src_name).strip().lower()
        d_name = str(dst_name).strip().lower()
        return s_name == d_name or d_name in s_name or s_name in d_name
    return src_id is None and dst_id is None and src_name is None and dst_name is None


class CaptureMixin:
    """SystemAudioLoop'un yakalama yarısı; aygıtın tek sahibi yakalama thread'idir."""

    # Takılan ses thread'inin yerine yenisi geçer; eskisi sahibi değişti diye çıkar.
    _capture_owner: threading.Thread | None = None

    def set_dub_exclude(self, enabled: bool) -> None:
        """Aynı hoparlörde dublaj açıkken yakalamayı kendi sürecimiz dışında tut.

        Uç susturması çeviriyi de keser; diğer oturumlar susunca sıradan
        döngü kaynağı da susar. Exclude döngüsü o susturmadan önce akar.
        """
        enabled = bool(enabled)
        with self._io_lock:
            if self._dub_exclude == enabled:
                return
            self._dub_exclude = enabled
            self._dub_generation += 1

    def set_capture_gain(self, gain: float) -> None:
        """Dublaj kısmasını telafi et: yakalanan PCM'i kaynağın eski düzeyine çek.

        Yalnızca güçlendirme uygulanır (1.0 = dokunma); WASAPI oturum sesi
        yakalamadan önce uygulandığı için kısılan kaynak aksi halde sessiz kalır.
        """
        try:
            value = float(gain)
        except (TypeError, ValueError):
            value = 1.0
        if value != value or value < 1.0:
            value = 1.0
        with self._io_lock:
            self._capture_gain = min(value, 1.0 / 0.0001)

    def _dub_state(self) -> tuple[bool, int]:
        with self._io_lock:
            return self._dub_exclude, self._dub_generation

    def swap_input(self, new_mic) -> bool:
        """Çalışan yakalamayı yeni giriş aygıtına geçirir (oturum sağ kalır).

        Eski recorder yalnızca yakalama thread'i içinde kapatılır; burada
        yalnızca bekleyen aygıt kuyruğa yazılır. Aynı aygıt ise False döner.
        """
        if new_mic is None:
            return False
        with self._io_lock:
            if self._same_device(new_mic, self.source_mic) and not self._has_pending_input:
                return False
            self._pending_input = new_mic
            self._has_pending_input = True
            return True

    def _take_pending_input(self):
        with self._io_lock:
            if not self._has_pending_input:
                return None, False
            dev = self._pending_input
            self._pending_input = None
            self._has_pending_input = False
            return dev, True

    def _peek_pending_input(self) -> bool:
        with self._io_lock:
            return self._has_pending_input

    @staticmethod
    def _rms_to_level(rms: float) -> float:
        if rms <= 1e-4:
            return 0.0
        db = 20.0 * math.log10(max(rms, 1e-9))
        return max(0.0, min(1.0, (db + 50.0) / 50.0))

    def _note_discontinuity(self) -> None:
        """Tek kesinti kaydı: sayaç + 10 sn pencerede 20 olunca tek satır uyarı."""
        with self._disc_lock:
            now = time.monotonic()
            if self._disc_count == 0 or now - self._disc_window_start > 10.0:
                self._disc_window_start = now
                self._disc_count = 0
            self._disc_count += 1
            if self._disc_count == 20 and not self._disc_notice_given:
                self._disc_notice_given = True
            else:
                return
        self._note(f"[uyarı] {_t('capture_glitches')}\n")

    def _revert_input(self, err: BaseException) -> bool:
        """Yeni seçilen giriş açılamadıysa önceki aygıta dön; oturum sürsün."""
        if self._input_fallback is None:
            return False
        failed, (previous,) = self.source_mic, self._input_fallback
        self._input_fallback = None
        self.source_mic = previous
        self._input_generation += 1
        self._note_revert(failed, previous, err)
        self._emit(("input_reverted", previous, failed))
        return True

    def _capture_replaced(self) -> bool:
        return self._capture_owner not in (None, threading.current_thread())

    def _capture_over(self) -> bool:
        return self._cap_stop.is_set() or self._capture_replaced()

    def _capture_thread(self):
        """Ömrü boyunca TEK thread'de bloklayan yakalama.

        soundcard COM nesneleri thread'ler arası paylaşılamaz; her
        chunk'ta ayrı to_thread kullanmak erişim ihlaline yol açar.
        Bu thread aynı zamanda hot-swap ve hata toleransı sahibidir:
        bekleyen giriş aygıtı bloklar arasında devreye alınır, aygıt
        hataları oturumu öldürmeden aynı/bekleyen aygıtta yeniden dener.
        İlk açılış hatası hızlı başarısızlık için yükseltilir.
        """
        delay = 0.25
        while not self._capture_over():
            # Hot-swap: bekleyen giriş varsa onu devral.
            pending_dev, has_pending = self._take_pending_input()
            if has_pending and pending_dev is not None:
                old_name = getattr(self.source_mic, "name", "?")
                if self._input_fallback is None:
                    self._input_fallback = (self.source_mic,)
                self.source_mic = pending_dev
                self._input_generation += 1
                self._disc_count = 0
                self._disc_window_start = time.monotonic()
                self._disc_notice_given = False
                message = _t("input_changed").format(old=old_name, new=getattr(pending_dev, "name", "?"))
                self._note(f"[bilgi] {message}\n")
            try:
                reopen = self._capture_inner()
            except Exception as e:
                if self._capture_over() or self._user_stop.is_set():
                    break
                if self._input_fallback is not None and (
                    self._peek_pending_input() or self._revert_input(e)
                ):
                    continue
                if isinstance(e, ProcessLookupError):
                    # Kapanan uygulamanın PID'si yeniden kullanılabilir; yeniden
                    # bağlanma veya sistem sesine geri dönüş güvenli değildir.
                    if self._peek_pending_input():
                        continue
                    raise
                if isinstance(e, AssertionError):
                    # Deterministik uyumsuzluk (örn. mikrofonun sürücü mix biçimi
                    # soundcard ile açılamıyor): yeniden denemek hiç işe yaramaz,
                    # sonsuz "yeniden deneniyor" seline girmeden net bildir.
                    raise AudioDeviceError(
                        describe_audio_error(e, getattr(self, "source_mic", None))
                    ) from e
                if not self._capture_opened_once:
                    # İlk açılış hatası: yanlış aygıt hızlı ve net bildirilmeli.
                    raise
                # Çalışırken kopma: oturumu öldürmeden bekle + yeniden dene.
                self.last_level = 0.0
                self._note(f"[uyarı] {_t('input_trouble').format(error=describe_audio_error(e))}\n")
                if self._cap_stop.wait(min(delay, 5.0)):
                    break
                delay = min(delay * 2.0, 5.0)
                continue
            # Normal çıkış: durdurma mı yoksa hot-swap mı?
            if self._capture_over():
                break
            if reopen or self._peek_pending_input():
                delay = 0.25
                continue
            # Beklenmedik iç çıkış (kayıt nesnesi kapandıysa): kısa bekleyip aç.
            if self._cap_stop.wait(0.25):
                break
            delay = 0.25

    def _want_exclude(self) -> bool:
        """Yakalama kendi çaldığımız çeviriyi dışlamalı mı?

        Çeviri dinlenen hoparlörde çalıyorsa aygıt döngüsü onu da duyar ve
        yankıyı kesmek için o sıradaki konuşmanın da atılması gerekir. Kendi
        sürecimiz dışındaki sesi yakalamak ikisini ayırır.
        """
        if self._dub_state()[0]:
            return True
        return (
            bool(getattr(self.source_mic, "isloopback", False))
            and _is_same_endpoint(self.source_mic, self.output_speaker)
            and process_audio_supported()
        )

    def _note_echo_silence(self) -> None:
        if not self._echo_notice_given:
            self._echo_notice_given = True
            self._note(f"[uyarı] {_t('echo_silence_log')}\n")

    def _capture_inner(self) -> bool:
        """Akış bitene dek yakala. True: yakalama türü değişti, hemen yeniden aç."""
        if self._want_exclude():
            try:
                return self._capture_stream(exclude=True)
            except ExcludeCaptureError as exc:
                get_logger().warning("Kendi sesini dışlayan yakalama açılamadı: %s", exc)
        return self._capture_stream(exclude=False)

    def _capture_stream(self, *, exclude: bool) -> bool:
        wanted = self._want_exclude()
        seen_dub = self._dub_state()[1]
        # Exclude akışında çeviri zaten yakalamaya girmez; yankı susturması
        # kaynak konuşmayı da kesmesin.
        is_loopback = False if exclude else getattr(self.source_mic, "isloopback", False)
        same_endpoint = is_loopback and _is_same_endpoint(self.source_mic, self.output_speaker)
        seen_output_gen = self._output_generation
        if same_endpoint:
            self._note_echo_silence()
        with open_capture_recorder(self.source_mic, exclude=exclude) as (
            mic,
            active_rate,
            block_frames,
            active_ch,
            used_fallback,
        ):
            conv = AudioConverter(in_rate=active_rate, out_rate=SEND_SAMPLE_RATE)
            self._capture_opened_once = True
            self._capture_heartbeat = time.monotonic()
            if used_fallback and getattr(self, "_fallback_rate_logged_gen", -1) != self._input_generation:
                self._fallback_rate_logged_gen = self._input_generation
                dev_name = getattr(self.source_mic, "name", "?")
                self._note(
                    f"[bilgi] {_t('fallback_rate_log').format(name=dev_name, rate=active_rate, channels=active_ch)}\n"
                )
            # Oturum-seviyesi uyarı hook'u: recorder ömrü boyunca BİR kez kurulur.
            # Blok başına catch_warnings global filtreyi saniyede ~50 kez
            # değiştirip diğer thread'lerin uyarılarını yutuyor/sızdırıyordu.
            with warnings.catch_warnings():
                # Yalnızca kesinti mesajı 'always' yapılır; diğer uyarılar dış
                # filtrelere (örn. testteki 'error') aynen düşer.
                warnings.filterwarnings("always", message=".*data discontinuity.*")
                orig_show = warnings.showwarning

                def _showwarning(message, category, filename, lineno, file=None, line=None):
                    if _is_discontinuity_warning(message):
                        self._note_discontinuity()
                    else:
                        orig_show(message, category, filename, lineno, file, line)

                warnings.showwarning = _showwarning
                try:
                    while not self._capture_over():
                        if self._peek_pending_input():
                            # Eski akış `with` çıkışında düzgün kapatılır.
                            return True
                        dub_gen = self._dub_state()[1]
                        if dub_gen != seen_dub or seen_output_gen != self._output_generation:
                            # Dublaj ya da çıkış değişti: gerekirse öteki yakalamayla
                            # yeniden aç, yoksa yankı bastırma hedefini tazele.
                            seen_dub = dub_gen
                            seen_output_gen = self._output_generation
                            if self._want_exclude() != wanted:
                                return True
                            same_endpoint = is_loopback and _is_same_endpoint(
                                self.source_mic, self.output_speaker
                            )
                            if same_endpoint:
                                self._note_echo_silence()
                        # Kayıt hatası iç bağlamı kapatır; dış döngü yeniden açar.
                        frame = mic.record(numframes=block_frames)
                        if self._capture_replaced():
                            return False
                        self._capture_heartbeat = time.monotonic()
                        self._input_fallback = None
                        if frame is None or len(frame) == 0:
                            self.last_level = 0.0
                            continue
                        arr = np.asarray(frame, dtype=np.float32)
                        mono = arr.mean(axis=1, dtype=np.float32) if arr.ndim > 1 else arr
                        gain = getattr(self, "_capture_gain", 1.0)
                        if gain and gain > 1.0:
                            mono = np.clip(mono * gain, -1.0, 1.0)
                        rms = (
                            float(np.sqrt(np.dot(mono, mono) / len(mono)))
                            if len(mono) > 0
                            else 0.0
                        )
                        # VU ham giriş seviyesini gösterir; yankı yalnızca Gemini'ye
                        # gönderilen PCM'de susturulur.
                        self.last_level = self._rms_to_level(rms)
                        if self._paused.is_set():
                            continue
                        suppress_echo = same_endpoint and time.monotonic() < self._playback_until + 0.15
                        if suppress_echo:
                            # Live Translate sürekli ses akışı bekler. Yankı süresince
                            # FIR filtreyi sıfırlayıp doğrudan eş süreli sessizlik üret.
                            conv.reset()
                            silent_samples = max(1, int(round(len(mono) * SEND_SAMPLE_RATE / active_rate)))
                            pcm = bytes(silent_samples * 2)
                        else:
                            pcm = conv.process(mono)
                            if not pcm:
                                continue
                            if self.vad_threshold > 0.0 and rms < self.vad_threshold:
                                pcm = bytes(len(pcm))
                            elif rms >= max(0.005, self.vad_threshold):
                                self._latency.speech(time.monotonic())

                        try:
                            if self._loop is not None and not self._loop.is_closed():
                                self._loop.call_soon_threadsafe(
                                    self._post, {"data": pcm, "mime_type": SEND_MIME_TYPE}
                                )
                            else:
                                self._post({"data": pcm, "mime_type": SEND_MIME_TYPE})
                        except RuntimeError:
                            break
                finally:
                    warnings.showwarning = orig_show
        return False

    async def listen_system(self):
        # to_thread'in executor thread'i non-daemon: bloklanan record()
        # çağrısı proses çıkışını asabilir. Daemon thread + done olayı
        # ile kapanış garanti altında.
        done = asyncio.Event()
        err: list[BaseException] = []

        def _wrapper():
            failure = None
            try:
                self._capture_thread()
            except BaseException as e:
                failure = e
            if self._capture_replaced():
                return
            if failure is not None:
                err.append(failure)
            with contextlib.suppress(RuntimeError):
                self._loop.call_soon_threadsafe(done.set)

        def _start():
            self._capture_heartbeat = time.monotonic()
            self._capture_owner = threading.Thread(target=_wrapper, daemon=True)
            self._capture_owner.start()

        self._restart_capture = _start
        _start()
        try:
            await done.wait()
            if err and not self._cap_stop.is_set():
                raise AudioDeviceError(_t("input_error").format(error=err[0])) from err[0]
            if not self._cap_stop.is_set():
                raise AudioDeviceError(_t("input_stopped"))
        finally:
            self._restart_capture = None
            self._cap_stop.set()
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(done.wait(), timeout=0.8)
