"""Dublaj: çeviri çalarken kaynaktaki sesi kıs ya da sustur, bitince eski haline döndür.

Kaynak ya tamamen susar ya da dublajdaki gibi hafif bir yatak olarak kalır.
İkisi de yalnızca kullanıcının duyduğu çıkışı etkiler. Süreç döngüsü ve uç
noktası döngüsü bu kısmanın öncesinden akar, çeviri kaynağı dolu kalır.

* Uygulama girişi: o sürecin oturumları.
* Sistem döngüsü, çeviri başka aygıta gidiyorsa: kaynak hoparlör.
* Sistem döngüsü, çeviri aynı hoparlördeyse: diğer oturumlar. Ucun kendisi
  kısılırsa çeviri de kısılır; yakalama kendi sürecimizi hariç tutar.

Windows oturum ve hoparlör düzeyini kalıcı saklar. Kısma sürerken Ahenk çöker ya
da kısılan uygulama kapanırsa ses kısık kalırdı. Bu yüzden önceki düzeyler
değişiklikten önce bir kurtarma dosyasına yazılır (LevelJournal).
"""

from __future__ import annotations

import atexit
import ctypes as ct
import json
import os
import sys
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from ahenk.audio.applications import process_tree_pids
from ahenk.audio.process_audio import process_audio_supported
from ahenk.core.config import config_path, write_json_atomic
from ahenk.core.logger import log_exception, log_ignored
from ahenk.system.win_com import CLSCTX_ALL as _CLSCTX_ALL
from ahenk.system.win_com import CLSID_DEVICE_ENUMERATOR as _CLSID_ENUMERATOR
from ahenk.system.win_com import GUID as _GUID
from ahenk.system.win_com import IID_DEVICE_ENUMERATOR as _IID_ENUMERATOR
from ahenk.system.win_com import check as _check
from ahenk.system.win_com import guid as _guid
from ahenk.system.win_com import method as _method
from ahenk.system.win_com import release as _release

# Doğrusal 1/6 ≈ −15.6 dB: duyulan orijinalin bu katı. Mutlak tavan değil;
# hoparlör zaten bu düzeyin altındaysa tavan hiç fark ettirmez.
DUB_BACKGROUND = 1 / 6

SESSION_WATCH_INTERVAL = 0.5
ENDPOINT_WATCH_INTERVAL = 5.0
PROCESS_TREE_TTL = 1.5
# Kısık kalmış kapalı bir uygulamanın yeniden açılıp açılmadığına bakma aralığı.
RECOVER_INTERVAL = 5.0
JOURNAL_MAX_AGE = 30 * 24 * 3600.0

# WASAPI oturum düzeyi döngü yakalamasından ÖNCE uygulanır. Kaynağı tam 0'a
# indirmek yakalanan sesi de sıfırlar ve çeviri duyduğu sesi kaybeder. Bu
# yüzden oturum susturmasında duyulmayacak kadar küçük bir taban bırakılır;
# yakalama tarafı aynı katsayıyla geri yükseltir (source_capture_gain).
SESSION_MUTE_FLOOR = 1.0 / 256.0


@dataclass(frozen=True, slots=True)
class DubPlan:
    """Ne susturulacağı. action: idle | mute_process | mute_endpoint | mute_other_sessions.

    gain None ise kaynak tamamen susar. Sayı ise önceki düzeyin katıdır
    (0 susar, 1 değiştirmez). Mutlak tavan değildir.
    """

    action: str = "idle"
    root_pid: int = 0
    endpoint_id: str = ""
    note: str = ""
    gain: float | None = None


def same_render_endpoint(source, output) -> bool:
    """Döngü girişi ile hoparlör aynı fiziksel çıkış ucu mu.

    soundcard döngü mikrofonuna, karşılık gelen hoparlörün WASAPI kimliğini verir.
    Ad parçası eşlemesi kulaklığı da 'hoparlör' sanıp yanlış ucu susturabilir.
    """
    if source is None or output is None:
        return False
    src_id = getattr(source, "id", None)
    dst_id = getattr(output, "id", None)
    if src_id not in (None, "") and dst_id not in (None, ""):
        return str(src_id).casefold() == str(dst_id).casefold()
    src_name = getattr(source, "name", None)
    dst_name = getattr(output, "name", None)
    if src_name and dst_name:
        return str(src_name).strip().casefold() == str(dst_name).strip().casefold()
    return False


def bed_target(prior_volume: float, gain: float) -> float:
    """Önceki doğrusal düzeyin gain katı.

    0 kaynağı susturur, 1 düzeyi değiştirmez. Mutlak tavan olsaydı kısık
    hoparlörde (ör. %12) varsayılan 1/6 hiç kısmaz, açık ile kapalı aynı kalırdı.
    """
    prior = max(0.0, min(1.0, float(prior_volume)))
    factor = max(0.0, min(1.0, float(gain)))
    return prior * factor


def source_capture_gain(plan: DubPlan) -> float:
    """Oturum düzeyi dublaj kısmasını yakalama tarafında geri yükselt.

    Uygulama ve "diğer oturumlar" kısması WASAPI döngüsünden önce uygulanır;
    kısılmış sesi olduğu gibi göndermek çeviriyi sessizliğe boğar. Uç noktası
    kısması döngü yakalamasının önünde kaldığı için onu telafi etmeyiz.
    """
    if plan.action not in ("mute_process", "mute_other_sessions"):
        return 1.0
    if int(plan.root_pid) <= 0:
        return 1.0
    if plan.gain is None:
        return 1.0 / SESSION_MUTE_FLOOR
    factor = max(0.0, min(1.0, float(plan.gain)))
    return 1.0 / max(factor, SESSION_MUTE_FLOOR)


def plan_dub(
    source, output, *, enabled: bool, own_pid: int, exclude_supported: bool, gain: float | None = None,
) -> DubPlan:
    """Saf karar. COM'a dokunmaz. gain verilirse kısma, yoksa tam susturma."""
    bed = None if gain is None else max(0.0, min(1.0, float(gain)))
    if not enabled or output is None or source is None:
        return DubPlan("idle")
    if getattr(source, "is_application", False):
        pid = int(getattr(source, "pid", 0) or 0)
        if pid <= 0:
            return DubPlan("idle", note="microphone")
        return DubPlan("mute_process", root_pid=pid, gain=bed)
    if getattr(source, "isloopback", False):
        if same_render_endpoint(source, output):
            if not exclude_supported:
                return DubPlan("idle", note="same_speakers")
            return DubPlan("mute_other_sessions", root_pid=int(own_pid), gain=bed)
        endpoint = str(getattr(source, "id", "") or "")
        if not endpoint:
            return DubPlan("idle", note="same_speakers")
        return DubPlan("mute_endpoint", endpoint_id=endpoint, gain=bed)
    return DubPlan("idle", note="microphone")


def _plan_key(plan: DubPlan) -> tuple:
    return (plan.action, plan.root_pid, plan.endpoint_id, plan.gain)


@dataclass(frozen=True, slots=True)
class PriorLevel:
    """Dokunmadan önceki susturma biti ve ana ses (0–1)."""

    muted: bool
    volume: float


@dataclass
class MuteHold:
    """Bizim değiştirdiğimiz uç ve oturumların önceki düzeyi."""

    plan: DubPlan
    endpoints: dict[str, PriorLevel] = field(default_factory=dict)
    sessions: dict[tuple[str, str], PriorLevel] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LevelRecord:
    """Kısılan bir uç ya da oturumun önceki düzeyi ve uygulanan kısma."""

    kind: str  # endpoint | session
    endpoint: str
    muted: bool
    volume: float
    gain: float | None = None
    instance: str = ""
    # Uygulama yeniden açılınca instance değişir, session aynı kalır.
    session: str = ""
    saved_at: float = 0.0

    @property
    def key(self) -> tuple[str, str]:
        return (self.endpoint, self.instance)

    @property
    def prior(self) -> PriorLevel:
        return PriorLevel(self.muted, self.volume)

    def same_change(self, other: LevelRecord | None) -> bool:
        return other is not None and replace(other, saved_at=self.saved_at) == self

    def left_by_us(self, current: PriorLevel) -> bool:
        """Düzey hâlâ bizim bıraktığımız değerde mi? Değilse kullanıcı değiştirmiştir."""
        shaped = shaped_level(self.kind, self.prior, self.gain)
        if current.muted != shaped.muted:
            return False
        return shaped.muted or abs(current.volume - shaped.volume) <= 0.002


class LevelJournal:
    """Geri alınması gereken düzeyler. path verilirse çökmeye karşı diske de yazılır."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.records: dict[tuple[str, str], LevelRecord] = {}
        if path is not None:
            self._load(path)

    def _load(self, path: Path) -> None:
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))["levels"]
        except (OSError, ValueError, KeyError, TypeError):
            return
        now = time.time()
        for entry in entries if isinstance(entries, list) else ():
            try:
                record = LevelRecord(**entry)
                valid = (
                    record.kind in ("endpoint", "session")
                    and isinstance(record.muted, bool)
                    and 0.0 <= record.volume <= 1.0
                    and (record.gain is None or 0.0 <= record.gain <= 1.0)
                    and abs(now - record.saved_at) < JOURNAL_MAX_AGE
                )
                if valid:
                    self.records[record.key] = record
            except TypeError:
                continue

    def add(self, records) -> None:
        """Düzey değiştirilmeden önce çağrılır."""
        for record in records:
            self.records[record.key] = record
        self._save()

    def keep_only(self, keys) -> None:
        kept = {key: record for key, record in self.records.items() if key in keys}
        if len(kept) != len(self.records):
            self.records = kept
            self._save()

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            if self.records:
                write_json_atomic(self.path, {"levels": [asdict(item) for item in self.records.values()]})
            else:
                self.path.unlink(missing_ok=True)
        except OSError:
            pass  # Dublaj yine çalışır; yalnız çökme koruması eksik kalır.


def journal_path() -> Path:
    return config_path().parent / "dub_restore.json"


class SourceDub:
    """Planı uygular, yeni oturumları izler, bırakınca yalnızca kendi değişikliğini geri alır."""

    def __init__(
        self,
        backend=None,
        *,
        own_pid: int | None = None,
        tree=None,
        exclude_supported=None,
        watch_interval: float = SESSION_WATCH_INTERVAL,
        endpoint_refresh_interval: float = ENDPOINT_WATCH_INTERVAL,
    ):
        self._backend = backend
        self._own_pid = os.getpid() if own_pid is None else int(own_pid)
        self._tree = process_tree_pids if tree is None else tree
        self._exclude_supported = process_audio_supported if exclude_supported is None else exclude_supported
        self._watch_interval = max(0.01, float(watch_interval))
        self._endpoint_refresh_interval = max(0.0, float(endpoint_refresh_interval))
        self._last_endpoint_refresh = 0.0
        self._lock = threading.Lock()
        self._active = DubPlan()
        self._token: MuteHold | None = None
        self._watch_stop = threading.Event()
        self._watch_thread: threading.Thread | None = None
        self._next_recover = 0.0
        self._closed = False
        self._atexit = False

    def preview(self, source, output, *, enabled: bool, gain: float | None = None) -> DubPlan:
        supported = self._exclude_supported() if callable(self._exclude_supported) else bool(self._exclude_supported)
        return plan_dub(
            source, output,
            enabled=enabled, own_pid=self._own_pid, exclude_supported=supported,
            gain=gain if enabled else None,
        )

    def engage(self, plan: DubPlan) -> None:
        with self._lock:
            if _plan_key(plan) == _plan_key(self._active):
                self._active = plan
                if plan.action != "idle" and self._token is not None and self._backend is not None:
                    self._backend.refresh(self._token)
                    if plan.action == "mute_endpoint":
                        self._last_endpoint_refresh = time.monotonic()
                return
            # Aynı hedef, yalnız düzey: eski sesi geri basıp patlatma.
            if (
                self._token is not None
                and self._backend is not None
                and plan.action != "idle"
                and (plan.action, plan.root_pid, plan.endpoint_id)
                == (self._active.action, self._active.root_pid, self._active.endpoint_id)
            ):
                self._token.plan = plan
                self._active = plan
                self._backend.refresh(self._token)
                if plan.action == "mute_endpoint":
                    self._last_endpoint_refresh = time.monotonic()
                return
            self._restore_locked()
            self._active = DubPlan()
            if plan.action == "idle":
                self._active = plan
                return
            backend = self._backend_get()
            self._token = backend.apply(plan)
            self._active = plan
            if plan.action == "mute_endpoint":
                self._last_endpoint_refresh = time.monotonic()
            self._ensure_watch_locked()
            self._ensure_atexit()

    def recover(self) -> None:
        """Önceki çalışmadan kısık kalan sesleri arka planda geri yükle."""
        if self._backend is None and journal_path().is_file():
            with self._lock:
                self._backend_get()
                self._next_recover = 0.0
                self._ensure_watch_locked()
                self._ensure_atexit()

    def release(self) -> None:
        with self._lock:
            try:
                self._restore_locked()
            finally:
                self._active = DubPlan()
                settle = getattr(self._backend, "settle", None)
                if settle is not None:
                    settle()
                # Kapalı uygulamaların sesi geri alınana dek izleyici açık kalır.
                keep = self._pending_locked() and not self._closed
                thread = None if keep else self._watch_thread
                if not keep:
                    self._watch_stop.set()
                    self._watch_thread = None
        if thread is not None and thread is not threading.current_thread() and thread.is_alive():
            thread.join(timeout=1.5)

    def close(self) -> None:
        self._closed = True
        self.release()

    def _pending_locked(self) -> bool:
        return bool(getattr(self._backend, "pending", False))

    def _backend_get(self):
        if self._backend is None:
            self._backend = WindowsRenderMute(tree=self._tree, journal=LevelJournal(journal_path()))
        return self._backend

    def _restore_locked(self) -> None:
        token, self._token = self._token, None
        if token is not None and self._backend is not None:
            self._backend.restore(token)

    def _ensure_watch_locked(self) -> None:
        if self._watch_thread is not None and self._watch_thread.is_alive():
            return
        self._watch_stop = threading.Event()
        self._watch_thread = threading.Thread(
            target=self._watch, args=(self._watch_stop,), name="ahenk-dub", daemon=True,
        )
        self._watch_thread.start()

    def _ensure_atexit(self) -> None:
        if self._atexit:
            return
        self._atexit = True
        atexit.register(self.close)

    def _watch(self, stop: threading.Event) -> None:
        while not stop.wait(self._watch_interval):
            now = time.monotonic()
            with self._lock:
                if stop.is_set():
                    return
                try:
                    if self._token is None or self._active.action == "idle":
                        if not self._pending_locked():
                            self._watch_thread = None  # engage() gerekince yenisini açar.
                            return
                        if now >= self._next_recover:
                            self._next_recover = now + RECOVER_INTERVAL
                            self._backend.recover()
                    elif (
                        self._active.action != "mute_endpoint"
                        or now - self._last_endpoint_refresh >= self._endpoint_refresh_interval
                    ):
                        self._backend.refresh(self._token)
                        if self._active.action == "mute_endpoint":
                            self._last_endpoint_refresh = time.monotonic()
                except Exception as exc:
                    log_ignored(exc, "dub level watch")


class DubWorker:
    """Ses düzeyi işlerini arayüzü bekletmeden sırayla yapar.

    Yavaş sürücüde işler birikmesin diye bekleyenlerden yalnız sonuncusu
    çalışır; her iş istenen son durumu bütünüyle kurar.
    """

    def __init__(self):
        self._cond = threading.Condition()
        self._job = None
        self._busy = False
        self._closed = False
        self._thread: threading.Thread | None = None

    def submit(self, job) -> None:
        with self._cond:
            if self._closed:
                return
            self._job = job
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="ahenk-dub-apply", daemon=True)
                self._thread.start()
            self._cond.notify_all()

    def wait(self, timeout: float = 2.0) -> bool:
        """Bekleyen iş kalmayınca True."""
        with self._cond:
            return self._cond.wait_for(lambda: self._job is None and not self._busy, timeout)

    def close(self, timeout: float = 2.0) -> None:
        self.wait(timeout)
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    def _run(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._job is not None or self._closed)
                job, self._job = self._job, None
                if job is None:
                    return
                self._busy = True
            try:
                job()
            except Exception as exc:
                log_exception(exc, "source dub")
            finally:
                with self._cond:
                    self._busy = False
                    self._cond.notify_all()


# --- WASAPI oturum / uç susturma --------------------------------------------

_RPC_E_CHANGED_MODE = -2147417850  # 0x80010106
_DEVICE_STATE_ACTIVE = 0x1
_E_RENDER = 0

_IID_SESSION_MANAGER = "77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"
_IID_SESSION_CONTROL2 = "BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"
_IID_SIMPLE_VOLUME = "87CE5498-68D6-44E5-9215-6DA47EF883D8"
_IID_ENDPOINT_VOLUME = "5CDF2C82-841E-4546-9722-0CF74078229A"


class _Com:
    def __enter__(self):
        if sys.platform != "win32":
            raise OSError("Source mute requires Windows")
        self.ole = ct.WinDLL("ole32")
        self.ole.CoInitializeEx.argtypes = [ct.c_void_p, ct.c_uint32]
        self.ole.CoInitializeEx.restype = ct.c_int32
        self.ole.CoUninitialize.argtypes = []
        self.ole.CoUninitialize.restype = None
        self.ole.CoCreateInstance.argtypes = [
            ct.POINTER(_GUID), ct.c_void_p, ct.c_uint32, ct.POINTER(_GUID), ct.POINTER(ct.c_void_p),
        ]
        self.ole.CoCreateInstance.restype = ct.c_int32
        self.ole.CoTaskMemFree.argtypes = [ct.c_void_p]
        self.ole.CoTaskMemFree.restype = None
        hr = self.ole.CoInitializeEx(None, 2)  # STA; Tk ile aynı apartman
        self._uninit = hr != _RPC_E_CHANGED_MODE
        if hr < 0 and hr != _RPC_E_CHANGED_MODE:
            _check(hr, "CoInitializeEx")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._uninit:
            self.ole.CoUninitialize()

    def enumerator(self):
        pointer = ct.c_void_p()
        _check(self.ole.CoCreateInstance(
            ct.byref(_guid(_CLSID_ENUMERATOR)), None, _CLSCTX_ALL,
            ct.byref(_guid(_IID_ENUMERATOR)), ct.byref(pointer),
        ), "CoCreateInstance(MMDeviceEnumerator)")
        return pointer

    def task_string(self, raw: ct.c_void_p) -> str:
        if not raw or not raw.value:
            return ""
        try:
            return ct.wstring_at(raw.value) or ""
        finally:
            self.ole.CoTaskMemFree(raw)


def _activate(device, iid: str):
    out = ct.c_void_p()
    _check(_method(device, 3, ct.c_int32, ct.POINTER(_GUID), ct.c_uint32, ct.c_void_p, ct.POINTER(ct.c_void_p))(
        device, ct.byref(_guid(iid)), _CLSCTX_ALL, None, ct.byref(out),
    ), "IMMDevice.Activate")
    if not out:
        raise OSError("IMMDevice.Activate returned no interface")
    return out


def _device_id(com: _Com, device) -> str:
    raw = ct.c_void_p()
    _check(_method(device, 5, ct.c_int32, ct.POINTER(ct.c_void_p))(device, ct.byref(raw)), "IMMDevice.GetId")
    return com.task_string(raw)


# IAudioEndpointVolume: SetMasterVolumeLevelScalar=7, Get=9, SetMute=14, GetMute=15.
# ISimpleAudioVolume: SetMasterVolume=3, Get=4, SetMute=5, GetMute=6.
_ENDPOINT_SET_VOLUME = 7
_ENDPOINT_GET_VOLUME = 9
_ENDPOINT_SET_MUTE = 14
_ENDPOINT_GET_MUTE = 15
_SESSION_SET_VOLUME = 3
_SESSION_GET_VOLUME = 4
_SESSION_SET_MUTE = 5
_SESSION_GET_MUTE = 6


def _volume_indices(kind: str) -> tuple[int, int, int, int]:
    if kind == "endpoint":
        return (_ENDPOINT_GET_MUTE, _ENDPOINT_SET_MUTE, _ENDPOINT_GET_VOLUME, _ENDPOINT_SET_VOLUME)
    return (_SESSION_GET_MUTE, _SESSION_SET_MUTE, _SESSION_GET_VOLUME, _SESSION_SET_VOLUME)


def _get_mute(volume, index: int) -> bool:
    flag = ct.c_int32()
    _check(_method(volume, index, ct.c_int32, ct.POINTER(ct.c_int32))(volume, ct.byref(flag)), "GetMute")
    return bool(flag.value)


def _set_mute(volume, index: int, muted: bool) -> None:
    _check(_method(volume, index, ct.c_int32, ct.c_int32, ct.c_void_p)(
        volume, 1 if muted else 0, None,
    ), "SetMute")


def _get_scalar(volume, index: int) -> float:
    level = ct.c_float()
    _check(_method(volume, index, ct.c_int32, ct.POINTER(ct.c_float))(volume, ct.byref(level)), "GetVolume")
    return max(0.0, min(1.0, float(level.value)))


def _set_scalar(volume, index: int, level: float) -> None:
    _check(_method(volume, index, ct.c_int32, ct.c_float, ct.c_void_p)(
        volume, ct.c_float(max(0.0, min(1.0, level))), None,
    ), "SetVolume")


def _read_level(volume, kind: str) -> PriorLevel:
    get_mute, _set_mute_i, get_volume, _set_volume_i = _volume_indices(kind)
    return PriorLevel(_get_mute(volume, get_mute), _get_scalar(volume, get_volume))


def shaped_level(kind: str, prior: PriorLevel, gain: float | None) -> PriorLevel:
    """Dublaj sırasında uygulanan düzey (_shape_level bunu yazar)."""
    if gain is None:
        return PriorLevel(True, prior.volume) if kind == "endpoint" else PriorLevel(False, SESSION_MUTE_FLOOR)
    target = bed_target(prior.volume, gain)
    return PriorLevel(False, target if kind == "endpoint" else max(target, SESSION_MUTE_FLOOR))


def _shape_level(volume, kind: str, prior: PriorLevel, gain: float | None) -> None:
    """gain yoksa sustur. Sayıysa önceki düzeyin o katına indir.

    Oturum düzeyinde tam susturma yerine SESSION_MUTE_FLOOR bırakılır; aksi
    halde WASAPI döngü yakalaması da sıfırlanır ve çeviri kaynağı kesilir.
    """
    get_mute, set_mute, get_volume, set_volume = _volume_indices(kind)
    level = shaped_level(kind, prior, gain)
    if _get_mute(volume, get_mute) != level.muted:
        _set_mute(volume, set_mute, level.muted)
    # 0.02 ölü bant kaydırıcı adımını yutuyordu (kısık kaynakta %1 duyulmuyordu).
    if not level.muted and abs(_get_scalar(volume, get_volume) - level.volume) > 0.001:
        _set_scalar(volume, set_volume, level.volume)


def _restore_level(volume, kind: str, prior: PriorLevel) -> None:
    _get_mute_i, set_mute, _get_volume_i, set_volume = _volume_indices(kind)
    if prior.muted:
        _set_mute(volume, set_mute, True)
        _set_scalar(volume, set_volume, prior.volume)
        return
    _set_scalar(volume, set_volume, prior.volume)
    if _get_mute(volume, _get_mute_i):
        _set_mute(volume, set_mute, False)


def _qi(pointer, iid: str):
    out = ct.c_void_p()
    result = _method(pointer, 0, ct.c_int32, ct.POINTER(_GUID), ct.POINTER(ct.c_void_p))(
        pointer, ct.byref(_guid(iid)), ct.byref(out),
    )
    if result < 0 or not out:
        _release(out)
        return None
    return out


class WindowsRenderMute:
    """Render uçlarını ve oturumlarını önceki bitlerine dönecek şekilde susturur."""

    def __init__(self, tree=None, *, tree_ttl: float = PROCESS_TREE_TTL, journal: LevelJournal | None = None):
        self._tree = process_tree_pids if tree is None else tree
        self._tree_ttl = max(0.0, float(tree_ttl))
        self._tree_cache: dict[int, tuple[float, frozenset[int]]] = {}
        self._journal = LevelJournal() if journal is None else journal
        # Geri yüklenememiş kayıtlar: kapanmış uygulama ya da çıkarılmış hoparlör.
        self._pending: set[tuple[str, str]] = set(self._journal.records)

    @property
    def pending(self) -> bool:
        return bool(self._pending)

    def settle(self) -> None:
        """Dublaj bitti: yalnız henüz geri yüklenemeyen kayıtları tut."""
        self._journal.keep_only(self._pending)

    def recover(self) -> None:
        """Bekleyen kayıtlardan yeniden görünenleri eski düzeyine döndür."""
        if not self._pending:
            return
        with _Com() as com:
            enumerator = com.enumerator()
            try:
                records = [self._journal.records[key] for key in self._pending]
                for record in records:
                    if record.kind == "endpoint" and self._recover_endpoint(enumerator, record):
                        self._pending.discard(record.key)
                if any(record.kind == "session" for record in records):
                    self._recover_sessions(com, enumerator)
            finally:
                _release(enumerator)
        self.settle()

    def _recover_endpoint(self, enumerator, record: LevelRecord) -> bool:
        device = volume = None
        try:
            device = self._device(enumerator, record.endpoint)
            volume = _activate(device, _IID_ENDPOINT_VOLUME)
            if record.left_by_us(_read_level(volume, "endpoint")):
                _restore_level(volume, "endpoint", record.prior)
            return True
        except OSError:
            return False
        finally:
            _release(volume)
            _release(device)

    def _recover_sessions(self, com: _Com, enumerator) -> None:
        done: set[tuple[str, str]] = set()

        def _visit(endpoint_id, _pid, instance, session, simple):
            record = self._pending_session(endpoint_id, instance, session)
            if record is None:
                return
            if record.left_by_us(_read_level(simple, "session")):
                _restore_level(simple, "session", record.prior)
            done.add(record.key)

        self._visit_sessions(com, enumerator, _visit)
        self._pending -= done

    def _pending_session(self, endpoint_id: str, instance: str, session: str) -> LevelRecord | None:
        key = (endpoint_id, instance)
        if key in self._pending:
            return self._journal.records[key]
        for key in self._pending:
            record = self._journal.records[key]
            if session and record.session == session and record.endpoint == endpoint_id:
                return record
        return None

    def _visit_sessions(self, com: _Com, enumerator, visitor) -> OSError | None:
        """Her çıkıştaki her oturum. Bozuk aygıt ve oturum atlanır, ilk hata döner."""
        first: OSError | None = None

        def _visit(*session) -> None:
            nonlocal first
            try:
                visitor(endpoint_id, *session)
            except OSError as exc:
                first = first or exc

        for device in self._render_devices(com, enumerator):
            try:
                endpoint_id = _device_id(com, device).casefold()
                self._each_session(com, device, _visit)
            except OSError as exc:
                first = first or exc
            finally:
                _release(device)
        return first

    def endpoint_level(self, endpoint_id: str) -> PriorLevel:
        with _Com() as com:
            enumerator = com.enumerator()
            try:
                device = self._device(enumerator, endpoint_id)
                try:
                    volume = _activate(device, _IID_ENDPOINT_VOLUME)
                    try:
                        return _read_level(volume, "endpoint")
                    finally:
                        _release(volume)
                finally:
                    _release(device)
            finally:
                _release(enumerator)

    def apply(self, plan: DubPlan) -> MuteHold:
        hold = MuteHold(plan)
        try:
            with _Com() as com:
                enumerator = com.enumerator()
                try:
                    if plan.action == "mute_endpoint":
                        self._touch_endpoint(com, enumerator, plan.endpoint_id, hold)
                    elif plan.action in ("mute_process", "mute_other_sessions"):
                        self._touch_sessions(com, enumerator, plan, hold)
                    else:
                        return hold
                finally:
                    _release(enumerator)
            return hold
        except Exception:
            self.restore(hold)
            raise

    def refresh(self, hold: MuteHold) -> None:
        if hold is None or hold.plan.action == "idle":
            return
        with _Com() as com:
            enumerator = com.enumerator()
            try:
                if hold.plan.action == "mute_endpoint":
                    self._touch_endpoint(com, enumerator, hold.plan.endpoint_id, hold)
                elif hold.plan.action in ("mute_process", "mute_other_sessions"):
                    self._touch_sessions(com, enumerator, hold.plan, hold)
            finally:
                _release(enumerator)

    def restore(self, hold: MuteHold | None) -> None:
        if hold is None or (not hold.endpoints and not hold.sessions):
            self._tree_cache.clear()
            return
        # Geri yüklenene dek hepsi bekliyor sayılır; yarıda kalan iş unutulmaz.
        endpoints = {(endpoint_id, ""): prior for endpoint_id, prior in hold.endpoints.items()}
        self._pending.update(key for key in (*endpoints, *hold.sessions) if key in self._journal.records)
        try:
            with _Com() as com:
                enumerator = com.enumerator()
                try:
                    for key, previous in endpoints.items():
                        device = volume = None
                        try:
                            device = self._device(enumerator, key[0])
                            volume = _activate(device, _IID_ENDPOINT_VOLUME)
                            _restore_level(volume, "endpoint", previous)
                            self._pending.discard(key)
                        except OSError:
                            pass
                        finally:
                            _release(volume)
                            _release(device)
                    if hold.sessions:
                        def _restore_one(endpoint_id, _pid, instance, _session, simple):
                            key = (endpoint_id, instance)
                            if key in hold.sessions:
                                _restore_level(simple, "session", hold.sessions[key])
                                self._pending.discard(key)

                        self._visit_sessions(com, enumerator, _restore_one)
                finally:
                    _release(enumerator)
        finally:
            hold.endpoints.clear()
            hold.sessions.clear()
            self._tree_cache.clear()

    def _tree_of(self, plan: DubPlan) -> set[int]:
        root = int(plan.root_pid)
        now = time.monotonic()
        if self._tree_ttl > 0.0:
            cached = self._tree_cache.get(root)
            if cached is not None and (now - cached[0]) < self._tree_ttl:
                return set(cached[1])
        try:
            tree = {int(pid) for pid in self._tree(root)}
        except Exception:
            tree = set()
        tree.add(root)
        if self._tree_ttl > 0.0:
            self._tree_cache[root] = (now, frozenset(tree))
        return tree

    def _device(self, enumerator, endpoint_id: str):
        device = ct.c_void_p()
        _check(_method(enumerator, 5, ct.c_int32, ct.c_wchar_p, ct.POINTER(ct.c_void_p))(
            enumerator, endpoint_id, ct.byref(device),
        ), "IMMDeviceEnumerator.GetDevice")
        if not device:
            raise OSError(f"Audio endpoint not found: {endpoint_id}")
        return device

    def _render_devices(self, com: _Com, enumerator):
        collection = ct.c_void_p()
        _check(_method(enumerator, 3, ct.c_int32, ct.c_int32, ct.c_uint32, ct.POINTER(ct.c_void_p))(
            enumerator, _E_RENDER, _DEVICE_STATE_ACTIVE, ct.byref(collection),
        ), "EnumAudioEndpoints")
        try:
            count = ct.c_uint32()
            _check(_method(collection, 3, ct.c_int32, ct.POINTER(ct.c_uint32))(
                collection, ct.byref(count),
            ), "IMMDeviceCollection.GetCount")
            for index in range(count.value):
                device = ct.c_void_p()
                _check(_method(collection, 4, ct.c_int32, ct.c_uint32, ct.POINTER(ct.c_void_p))(
                    collection, index, ct.byref(device),
                ), "IMMDeviceCollection.Item")
                if device:
                    yield device
        finally:
            _release(collection)

    def _each_session(self, com: _Com, device, visitor) -> None:
        manager = _activate(device, _IID_SESSION_MANAGER)
        enumerator = ct.c_void_p()
        try:
            _check(_method(manager, 5, ct.c_int32, ct.POINTER(ct.c_void_p))(
                manager, ct.byref(enumerator),
            ), "IAudioSessionManager2.GetSessionEnumerator")
            count = ct.c_int()
            _check(_method(enumerator, 3, ct.c_int32, ct.POINTER(ct.c_int))(
                enumerator, ct.byref(count),
            ), "IAudioSessionEnumerator.GetCount")
            for index in range(max(0, count.value)):
                control = ct.c_void_p()
                result = _method(enumerator, 4, ct.c_int32, ct.c_int, ct.POINTER(ct.c_void_p))(
                    enumerator, index, ct.byref(control),
                )
                if result < 0 or not control:
                    _release(control)
                    continue
                control2 = simple = None
                try:
                    control2 = _qi(control, _IID_SESSION_CONTROL2)
                    simple = _qi(control, _IID_SIMPLE_VOLUME)
                    if control2 is None or simple is None:
                        continue
                    pid = ct.c_uint32()
                    if _method(control2, 14, ct.c_int32, ct.POINTER(ct.c_uint32))(
                        control2, ct.byref(pid),
                    ) < 0:
                        continue
                    raw = ct.c_void_p()
                    if _method(control2, 13, ct.c_int32, ct.POINTER(ct.c_void_p))(
                        control2, ct.byref(raw),
                    ) < 0:
                        instance = f"pid:{int(pid.value)}:{index}"
                    else:
                        instance = com.task_string(raw) or f"pid:{int(pid.value)}:{index}"
                    raw = ct.c_void_p()
                    if _method(control2, 12, ct.c_int32, ct.POINTER(ct.c_void_p))(
                        control2, ct.byref(raw),
                    ) < 0:
                        session = ""
                    else:
                        session = com.task_string(raw)
                    visitor(int(pid.value), instance, session, simple)
                finally:
                    _release(simple)
                    _release(control2)
                    _release(control)
        finally:
            _release(enumerator)
            _release(manager)

    def _touch_endpoint(self, com: _Com, enumerator, endpoint_id: str, hold: MuteHold) -> None:
        device = self._device(enumerator, endpoint_id)
        try:
            volume = _activate(device, _IID_ENDPOINT_VOLUME)
            try:
                existing = next(
                    (key for key in hold.endpoints if key.casefold() == endpoint_id.casefold()),
                    endpoint_id,
                )
                prior = hold.endpoints.get(existing)
                if prior is None:
                    prior = _read_level(volume, "endpoint")
                    left = self._journal.records.get((existing, ""))
                    if left is not None and left.left_by_us(prior):
                        prior = left.prior
                    hold.endpoints[existing] = prior
                record = LevelRecord(
                    "endpoint", existing, prior.muted, prior.volume, hold.plan.gain, saved_at=time.time(),
                )
                if not record.same_change(self._journal.records.get(record.key)):
                    self._journal.add([record])
                self._pending.discard(record.key)
                _shape_level(volume, "endpoint", prior, hold.plan.gain)
            finally:
                _release(volume)
        finally:
            _release(device)

    def _touch_sessions(self, com: _Com, enumerator, plan: DubPlan, hold: MuteHold) -> None:
        # Ağaç her turda yeniden okunur; tarayıcı çeviri sırasında yeni süreç açar.
        tree = self._tree_of(plan)

        def _wanted(pid: int) -> bool:
            if plan.action == "mute_process":
                return pid in tree
            if plan.action == "mute_other_sessions":
                return pid not in tree
            return False

        records: dict[tuple[str, str], LevelRecord] = {}
        shaped = 0

        def _touch(endpoint_id, pid, instance, session, simple):
            nonlocal shaped
            if not _wanted(pid):
                return
            key = (endpoint_id, instance)
            prior = hold.sessions.get(key)
            if prior is None:
                prior = self._original_level(endpoint_id, instance, session, _read_level(simple, "session"))
                hold.sessions[key] = prior
            record = LevelRecord(
                "session", endpoint_id, prior.muted, prior.volume, plan.gain, instance, session, time.time(),
            )
            if record.same_change(self._journal.records.get(key)):
                self._pending.discard(key)
                _shape_level(simple, "session", prior, plan.gain)
                shaped += 1
            else:
                records[key] = record

        error = self._visit_sessions(com, enumerator, _touch)
        if records:
            # Önce hepsini diske yaz, sonra kıs: arada çökerse eski düzey bilinir.
            self._journal.add(records.values())
            error = self._visit_sessions(com, enumerator, _touch)
        if error is not None and not shaped:
            raise error  # Hiçbir oturum kısılamadı; kullanıcı bilsin.

    def _original_level(self, endpoint_id: str, instance: str, session: str, current: PriorLevel) -> PriorLevel:
        """Kısıkken kapanıp yeniden açılan uygulamada gerçek önceki düzeyi bul.

        Windows kısık düzeyi uygulama için saklar ve yeni oturumu onunla açar.
        Bunu "önceki düzey" saymak sesi kalıcı kısık bırakırdı.
        """
        own = self._journal.records.get((endpoint_id, instance))
        if own is not None:
            return own.prior if own.left_by_us(current) else current
        for record in self._journal.records.values():
            if session and record.session == session and record.endpoint == endpoint_id and record.left_by_us(current):
                return record.prior
        return current
