"""Konsol girişi: python -m ahenk.cli …"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import math
import sys
import time

if sys.version_info < (3, 14):  # noqa: UP036 - pip dışında, kaynaktan çalıştırana açık ileti.
    sys.exit("Ahenk Python 3.14 veya üzerini gerektirir.")

from pathlib import Path

from ahenk.audio.devices import default_microphone, default_speaker, list_devices, pick_loopback, pick_speaker
from ahenk.core.config import load as load_config
from ahenk.core.config import parse_glossary, read_blocked, resolve_api_key
from ahenk.core.languages import LANGS, dest_code, resolve_lang_code, source_code
from ahenk.core.meta import APP_TITLE, __version__
from ahenk.translation.loop import SystemAudioLoop
from ahenk.translation.reconnect import clone_loop_for_retry, format_user_error, run_with_retries


def _configure_stdio() -> None:
    """Windows cp1252 konsolda ı/ş/ğ UnicodeEncodeError olmasın."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        with contextlib.suppress(OSError, ValueError, AttributeError):
            reconfigure(encoding="utf-8", errors="replace")


def _number(low: float, high: float):
    def parse(text: str) -> float:
        try:
            value = float(text)
        except ValueError:
            value = math.nan
        if not low <= value <= high:  # NaN da buraya düşer.
            raise argparse.ArgumentTypeError(f"{low:g} ile {high:g} arasında bir sayı olmalı: {text!r}")
        return value

    return parse


class _TextLog:
    """Konuşmayı parça parça değil, cümle cümle günlüğe yazar."""

    _LINE_CHARS = 160

    def __init__(self, stream):
        self._stream = stream
        self._pending = {"heard": "", "trans": ""}

    def write(self, msg) -> None:
        if isinstance(msg, str):
            self._stream.write(msg)
        elif msg[0] in self._pending:
            text = self._pending[msg[0]] = self._pending[msg[0]] + msg[1]
            if text.rstrip().endswith((".", "!", "?", "…", "。", "！", "？")) or len(text) >= self._LINE_CHARS:
                self._finish(msg[0])
        elif msg[0].endswith("_end"):
            self._finish(msg[0].removesuffix("_end"))
        elif msg[0] == "log":
            self._stream.write(msg[1])
        elif len(msg) > 1:
            self._stream.write(f"[{msg[0]}] {msg[1]}\n")
        self._stream.flush()

    def _finish(self, kind: str) -> None:
        text, self._pending[kind] = self._pending[kind].strip(), ""
        if text:
            self._stream.write(f"[{kind}] {text}\n")

    def close(self) -> None:
        for kind in self._pending:
            self._finish(kind)
        self._stream.close()


def _open_log(path: str):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        return open(path, "a", encoding="utf-8")  # noqa: SIM115 - main() sonunda kapanır.
    except OSError as e:
        print(f"Hata: Günlük dosyası açılamadı ({path}): {e}", file=sys.stderr)
        sys.exit(1)


def _json_payload(msg) -> dict | None:
    """--json satırı; dışarı verilmeyen iç iletilerde None."""
    match msg:
        case str():
            payload = {"type": "log", "message": msg}
        case ("heard" | "trans" as kind, text, *_):
            payload = {"type": kind, "text": text}
        case ("heard_end" | "trans_end" as kind, *_):
            payload = {"type": kind}
        case ("latency", ms):
            payload = {"type": "latency", "ms": ms}
        case ("detected_src", lang):
            payload = {"type": "detected_src", "lang": lang}
        case _:
            return None
    return {**payload, "time": round(time.time(), 3)}


def _pick_source(args, info):
    if args.mic:
        source = default_microphone()
        if source is None:
            print("Hata: Mikrofon bulunamadı.", file=sys.stderr)
            sys.exit(2)
        info(f"Mikrofon yakalanıyor: {source.name}")
        return source
    try:
        source = pick_loopback(args.device)
    except RuntimeError as e:
        print(f"Hata: {e}", file=sys.stderr)
        sys.exit(2)
    if source is None:
        print("Hata: Loopback ses aygıtı bulunamadı.", file=sys.stderr)
        sys.exit(2)
    info(f"Sistem sesi yakalanıyor (loopback): {source.name}")
    return source


def _pick_output(args, info):
    if args.text_only:
        info("Çıkış: Yok (metin-only)")
        return None
    try:
        speaker = pick_speaker(args.output) if args.output else default_speaker()
    except RuntimeError as e:
        print(f"Hata: {e}", file=sys.stderr)
        sys.exit(2)
    info("Hoparlör bulunamadı; metin-only moda geçiliyor." if speaker is None else f"Çıkış: {speaker.name}")
    return speaker


def _pick_languages(args) -> tuple[str | None, str]:
    src = None
    if args.src.strip().lower() not in ("auto", ""):
        src = resolve_lang_code(args.src.strip())
        if src is None:
            print(f"Hata: Geçersiz kaynak dil '{args.src}'. Desteklenen kodlar için --list-langs kullanın.", file=sys.stderr)
            sys.exit(1)
    dst = resolve_lang_code(args.dst.strip())
    if dst is None:
        print(f"Hata: Geçersiz hedef dil '{args.dst}'. Desteklenen kodlar için --list-langs kullanın.", file=sys.stderr)
        sys.exit(1)
    return src, dst


def _read_glossary(argument: str | None, saved: str) -> str:
    if argument is None:
        return saved
    argument = argument.strip()
    if not argument.startswith("@"):
        return argument.replace(";", "\n")
    path = Path(argument[1:])
    try:
        return path.read_text(encoding="utf-8")
    except OSError as e:
        print(f"Hata: Sözlük dosyası okunamadı ({path}): {e}", file=sys.stderr)
        sys.exit(1)


def _parse_args(argv: list[str] | None) -> tuple[argparse.Namespace, str]:
    """Argümanlar ve kayıtlı sözlük."""
    try:
        cfg = load_config()
        default_src = source_code(cfg.src_lang) or "auto"
        default_dst = dest_code(cfg.dst_lang, default="tr")
        default_glossary = getattr(cfg, "glossary", "")
    except Exception:
        default_src = "auto"
        default_dst = "tr"
        default_glossary = ""

    parser = argparse.ArgumentParser(description=f"{APP_TITLE} - PC sistem sesini veya mikrofonu canlı çevir")
    parser.add_argument("--version", action="version", version=f"{APP_TITLE} {__version__}")
    parser.add_argument("--src", default=default_src, help=f"kaynak dil kodu veya auto (varsayılan: {default_src})")
    parser.add_argument("--dst", default=default_dst, help=f"hedef dil kodu (varsayılan: {default_dst})")
    parser.add_argument("--device", default=None, help="loopback cihaz adı filtresi")
    parser.add_argument("--output", default=None, help="çıkış hoparlör cihaz adı filtresi")
    parser.add_argument("--mic", action="store_true", help="sistem sesi yerine mikrofon")
    parser.add_argument("--text-only", action="store_true", help="hoparlör çıkışı olmadan yalnızca metin çevirisi")
    parser.add_argument("--no-interactive", action="store_true", help="konsoldan metin girişi almadan yalnızca Ctrl+C ile çalış")
    parser.add_argument("--list-devices", action="store_true", help="ses aygıtlarını listele ve çık")
    parser.add_argument("--list-langs", action="store_true", help="desteklenen dilleri ve kodlarını listele ve çık")
    parser.add_argument("--json", action="store_true", help="satır satır JSON akışı üret (betikleme için)")
    parser.add_argument("--log", default=None, metavar="FILE", help="tüm çıktıyı belirtilen log dosyasına kaydet")
    parser.add_argument("--vad", type=_number(0.0, 1.0), default=0.0, help="sessizlik kapısı RMS eşiği (0.0 - 1.0, örn: 0.01)")
    parser.add_argument("--volume", type=_number(0.0, 2.0), default=1.0, help="çeviri ses seviyesi (0.0 - 2.0)")
    parser.add_argument("--glossary", default=None, help="özel sözlük terimleri (satır/noktalı virgül ayrılmış veya @dosya.txt)")
    parser.add_argument("--prompt", default=None, help="ek çeviri talimatı (system instruction)")
    parser.add_argument(
        "--api-key", default=None,
        help="Gemini API anahtarı; süreç listesinde ve kabuk geçmişinde görünür, "
             "bunun yerine GEMINI_API_KEY ortam değişkenini kullanın",
    )
    parser.add_argument("--model", default=None, help="Gemini Live model adı")
    return parser.parse_args(argv), default_glossary


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args, saved_glossary = _parse_args(argv)
    if args.list_devices:
        list_devices()
        return 0

    if args.list_langs:
        print("Desteklenen diller:")
        print("  auto : Otomatik kaynak dil algılama (yalnızca --src)")
        for name, code in LANGS.items():
            print(f"  {code:<5}: {name}")
        return 0

    def info(msg: str) -> None:
        print(msg, file=sys.stderr if args.json else sys.stdout, flush=True)

    if read_blocked():
        print("Uyarı: ayar dosyası okunamadı; varsayılanlar kullanılıyor.", file=sys.stderr)
    api_key = resolve_api_key(args.api_key)
    if not api_key:
        out_dest = sys.stderr if args.json else sys.stdout
        print("GEMINI_API_KEY bulunamadı. Ortama, .env dosyasına ekleyin veya arayüzden kaydedin.", file=out_dest)
        print("Alın: https://aistudio.google.com/apikey", file=out_dest)
        sys.exit(1)
    source = _pick_source(args, info)
    src, dst_clean = _pick_languages(args)
    speaker = _pick_output(args, info)

    stop_hint = "Ctrl+C" if args.no_interactive else "q + Enter veya Ctrl+C"
    info(f"{args.src} -> {args.dst} çeviri başlıyor. Durdurmak: {stop_hint}")

    glossary_items = parse_glossary(_read_glossary(args.glossary, saved_glossary))
    log_file = _open_log(args.log) if args.log else None
    text_log = _TextLog(log_file) if log_file and not args.json else None

    loop_holder: list[SystemAudioLoop | None] = [None]

    def cli_emit(msg) -> None:
        if not args.json:
            if loop_holder[0] is not None:
                loop_holder[0]._console_emit(msg)
            if text_log:
                text_log.write(msg)
            return
        payload = _json_payload(msg)
        if payload is not None:
            raw = json.dumps(payload, ensure_ascii=False)
            print(raw, flush=True)
            if log_file:
                log_file.write(raw + "\n")
                log_file.flush()

    extra_kwargs: dict = {}
    if glossary_items:
        extra_kwargs["glossary"] = glossary_items
    if args.prompt and args.prompt.strip():
        extra_kwargs["system_instruction"] = args.prompt.strip()

    loop_kwargs = {
        "output_speaker": speaker,
        "model": args.model,
        "console_input": not args.no_interactive,
        "on_text": cli_emit,
        "vad_threshold": args.vad,
        "volume": args.volume,
        **extra_kwargs,
    }
    loop = SystemAudioLoop(
        src,
        dst_clean,
        source,
        api_key,
        **loop_kwargs,
    )
    loop_holder[0] = loop
    retry_base_kwargs = {
        "src": src,
        "dst": dst_clean,
        "source_mic": source,
        "api_key": api_key,
        **loop_kwargs,
    }

    def _rebuild_cli_loop() -> None:
        loop_holder[0] = clone_loop_for_retry(
            loop_holder[0], retry_base_kwargs, lambda **kw: SystemAudioLoop(**kw)
        )

    try:
        outcome = run_with_retries(
            lambda: loop_holder[0],
            rebuild_loop=_rebuild_cli_loop,
            on_reconnecting=lambda n, total, delay: info(
                f"[bilgi] Yeniden bağlanılıyor ({n}/{total}), {delay:g} sn sonra..."
            ),
        )
        if isinstance(outcome, (KeyboardInterrupt, asyncio.CancelledError)):
            info("\nDurduruldu.")
        elif outcome is not None:
            print(f"\nHata: {format_user_error(outcome)}", file=sys.stderr)
            return 1
    finally:
        if text_log:
            text_log.close()
        elif log_file:
            log_file.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
