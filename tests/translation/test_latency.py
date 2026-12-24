"""Gecikme ölçümü: duyulan cümle ile çevirisinin eşleşmesi."""

import pytest

from ahenk.translation.latency import LatencyMeter


def _run(meter, events):
    """(an, akış, metin) olaylarını zaman sırasıyla işler; ses hiç kesilmez."""
    shown, clock = [], 0.0
    for at, stream, text in sorted(events, key=lambda e: e[0]):
        while clock <= at:
            meter.speech(clock)
            clock += 0.02
        if stream == "heard":
            meter.heard(text, at)
        elif (value := meter.translated(text, at)) is not None:
            shown.append(round(value, 2))
    return shown


def test_latency_keeps_updating_while_the_sound_never_stops():
    """Fonda müzik olan video: eskiden yalnız ilk ölçüm alınıyordu."""
    events = []
    for i in range(12):
        start, delay = i * 4.0, 5.7 if i == 0 else 3.0
        events += [(start + 0.5, "heard", " When it comes"), (start + 2, "heard", " to cooling.")]
        events += [(start + delay, "trans", " Söz konusu"), (start + delay + 2, "trans", " soğutma.")]
    shown = _run(LatencyMeter(), events)
    assert len(shown) == 12
    assert shown[0] == 5.7 and shown[-1] == pytest.approx(3.0, abs=0.05)


def test_translation_of_earlier_speech_is_not_taken_as_the_answer():
    # İkinci cümle başlarken ilkinin çevirisi hâlâ geliyor.
    shown = _run(LatencyMeter(), [
        (0.4, "heard", "One two."), (4.0, "trans", "Bir"), (4.4, "heard", " Three four."),
        (4.6, "trans", " iki."), (8.0, "trans", " Üç dört."),
    ])
    assert shown == [4.0, 4.0]


@pytest.mark.parametrize("extra", ["heard", "trans"])
def test_a_merged_or_split_sentence_does_not_shift_later_measurements(extra):
    events = []
    for i in range(15):
        events += [(i * 3 + 0.4, "heard", " Hello there."), (i * 3 + 4.0, "trans", " Merhaba.")]
    events.append((13.5, "heard", " Yes.") if extra == "heard" else (17.5, "trans", " Evet."))
    shown = _run(LatencyMeter(), events)
    assert shown[-1] == pytest.approx(4.0, abs=0.05)


def test_untranslated_and_paused_sentences_are_forgotten():
    meter = LatencyMeter()
    meter.speech(0.0)
    meter.heard("Noise.", 0.3)
    assert meter.translated("Gürültü.", 40.0) is None  # Çok geç: bu cümlenin çevirisi değil.
    meter.heard(" Hello.", 41.0)
    meter.reset()
    assert meter.translated("Merhaba.", 43.0) is None


def test_sentences_are_split_across_pieces_and_writing_systems():
    from ahenk.translation.latency import _SentenceStarts

    def count(*pieces):
        starts = _SentenceStarts()
        return sum(starts.feed(piece) for piece in pieces)

    assert count("It costs 3.", "5 dollars on site.com") == 1
    assert count("Wait", "...", " what?", " “No!”", " Yes") == 4
    assert count("你好。", "再见！好") == 3
    starts = _SentenceStarts()
    assert starts.feed("Bir cümlenin") == 1
    starts.finish()
    assert starts.feed("devamı.") == 0
