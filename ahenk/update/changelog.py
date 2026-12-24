"""Sürüm notları: ``docs/CHANGELOG.md`` ve GitHub sürüm metinleri için ortak okuyucu.

Her sürüm ``## v1.2.3 — 2026-12-24`` başlığıyla başlar; altındaki ``### Türkçe`` ve
``### English`` bölümlerinden arayüz dilindeki gösterilir.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parents[1]
# Exe'de paketin içinde, kaynak kodda docs/ altında durur.
_CANDIDATES = (_PACKAGE / "CHANGELOG.md", _PACKAGE.parent / "docs" / "CHANGELOG.md")
_RELEASE_RE = re.compile(r"^## v?(\d+\.\d+\.\d+)(?:\s*[—–-]\s*(\S+))?\s*$", re.MULTILINE)
_LANGUAGES = {"tr": "Türkçe", "en": "English"}
_LANGUAGE_RE = re.compile(rf"^### ({'|'.join(_LANGUAGES.values())})\s*$", re.MULTILINE)
_NOISE_RE = re.compile(r"<!--.*?-->|^\*\*Full Changelog\*\*.*$", re.DOTALL | re.MULTILINE)
_MAX_NOTES = 20_000  # Bozuk veya aşırı uzun bir metin pencereyi kilitlemesin.


@dataclass(frozen=True)
class ReleaseNotes:
    version: str
    date: str
    text: str  # Bütün dilleri içeren Markdown


def clean(text: str) -> str:
    """Satır sonlarını düzeltir, GitHub'ın eklediği yorum ve bağlantı satırlarını atar."""
    return _NOISE_RE.sub("", text.replace("\r\n", "\n")[:_MAX_NOTES]).strip()


def parse(text: str) -> tuple[ReleaseNotes, ...]:
    """Sürüm notları dosyasını sürümlere ayırır; dosyadaki sırayı korur."""
    text = text.replace("\r\n", "\n")
    heads = list(_RELEASE_RE.finditer(text))
    ends = [head.start() for head in heads[1:]] + [len(text)]
    return tuple(
        ReleaseNotes(head[1], head[2] or "", clean(text[head.end():end]))
        for head, end in zip(heads, ends, strict=True)
    )


def localized(text: str, lang: str) -> str:
    """Notun ``lang`` bölümü; dil başlığı yoksa metnin tamamı."""
    heads = list(_LANGUAGE_RE.finditer(text))
    for index, head in enumerate(heads):
        if head[1] == _LANGUAGES.get(lang, "English"):
            end = heads[index + 1].start() if index + 1 < len(heads) else len(text)
            return text[head.end():end].strip()
    return text.strip()


def bundled_notes() -> tuple[ReleaseNotes, ...]:
    """Kurulu sürümle gelen notlar; dosya yoksa (pip kurulumu) boş."""
    for path in _CANDIDATES:
        try:
            return parse(path.read_text(encoding="utf-8"))
        except OSError:
            continue
    return ()


def notes_for(version: str) -> str:
    """Yayın iş akışı: GitHub sürüm sayfasına konacak metin. Not yoksa yayın durur."""
    text = next((notes.text for notes in bundled_notes() if notes.version == version), "")
    if not all(localized(text, lang) for lang in _LANGUAGES) or len(_LANGUAGE_RE.findall(text)) != len(_LANGUAGES):
        raise ValueError(f"docs/CHANGELOG.md needs both {' and '.join(_LANGUAGES.values())} notes for v{version}")
    return text
