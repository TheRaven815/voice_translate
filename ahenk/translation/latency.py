"""Konuşmadan çeviriye geçen süre: duyulan her cümlenin başı, çevirisinin başıyla eşleşir.

Ölçüm sessizliğe bağlı değildir; fonda müzik olan veya hiç susmayan kaynaklarda da yenilenir.
"""

from __future__ import annotations

import math
from collections import deque
from statistics import median

SPEECH_GAP_S = 0.6  # Bu kadar sessizlikten sonra gelen ses yeni konuşma bölümüdür.
ONSET_MATCH_S = 2.0  # Yazısı bundan geç gelen ses, o cümlenin başı sayılmaz (müzik, gürültü).
MAX_LATENCY_S = 15.0  # Daha eski cümle çevrilmemiştir.
CAUGHT_UP_S = 3.0  # Olağan gecikmeyi bu kadar aşan sessizlikte bekleyen cümle kalmaz.

_WIDE_ENDS = "。！？"  # Ardından boşluk gelmez.
_ENDS = ".!?…؟।" + _WIDE_ENDS
_CLOSERS = "\"'”’»)]」』"


class _SentenceStarts:
    """Parça parça gelen metinde kaç cümlenin başladığını sayar."""

    def __init__(self) -> None:
        self._ended = self._spaced = True

    def feed(self, text: str) -> int:
        starts = 0
        for ch in text:
            if ch.isspace():
                self._spaced = True
            elif ch in _ENDS:
                self._ended, self._spaced = True, ch in _WIDE_ENDS
            elif not (self._ended and ch in _CLOSERS):
                starts += self._ended and self._spaced  # "3.5" ve "site.com" cümleyi bölmez.
                self._ended = self._spaced = False
        return starts

    def finish(self) -> None:
        self._spaced = True


class LatencyMeter:
    def __init__(self) -> None:
        self._last_loud = -math.inf
        self._text_lags: deque[float] = deque(maxlen=5)  # Sesten yazısına kadar geçen süre.
        self._latencies: deque[float] = deque(maxlen=5)
        self.history: deque[float] = deque(maxlen=2000)  # Oturum özeti için bütün ölçümler.
        self.reset()

    def reset(self) -> None:
        """Bekleyen cümleleri unut; önceki ölçümler kalır."""
        self._onset: float | None = None
        self._pending: deque[float] = deque(maxlen=50)
        self._starts = {"heard": _SentenceStarts(), "trans": _SentenceStarts()}

    def speech(self, now: float) -> None:
        """Sesli blok yakalandı."""
        silence = now - self._last_loud
        if silence > SPEECH_GAP_S:
            self._onset = now
        if self._latencies and silence > median(self._latencies) + CAUGHT_UP_S:
            # Çeviri konuşmaya yetişti: eşleştirme temiz başlasın.
            self._pending.clear()
            self._latencies.clear()
        self._last_loud = now

    def heard(self, text: str, now: float) -> None:
        for _ in range(self._starts["heard"].feed(text)):
            onset, self._onset = self._onset, None
            if onset is not None and 0 <= now - onset <= ONSET_MATCH_S:
                self._text_lags.append(now - onset)
                self._pending.append(onset)
            elif self._last_loud > -math.inf:
                # Sessizlik yoksa sesin başını yazının olağan gecikmesinden bul.
                self._pending.append(now - (median(self._text_lags) if self._text_lags else 0.0))

    def translated(self, text: str, now: float) -> float | None:
        """Yeni bir cümlenin çevirisi başladıysa son ölçümlerin ortancası (sn), yoksa None."""
        measured = False
        for _ in range(self._starts["trans"].feed(text)):
            while self._pending and now - self._pending[0] > MAX_LATENCY_S:
                self._pending.popleft()
            if not self._pending:
                continue
            start = self._pending[0]
            if self._latencies:
                # Çeviri cümleleri birleştirmiş olabilir: olağan süreye en yakın olanı al.
                usual = median(self._latencies)
                start = min(self._pending, key=lambda at: abs(now - at - usual))
                if len(self._latencies) >= 3 and now - start < usual / 2:
                    continue  # Çeviri bir cümleyi bölmüş; bu, sonraki cümlenin çevirisi değil.
            while self._pending and self._pending[0] <= start:
                self._pending.popleft()
            self._latencies.append(now - start)
            self.history.append(now - start)
            measured = True
        return median(self._latencies) if measured else None

    def finish(self, stream: str) -> None:
        self._starts[stream].finish()
