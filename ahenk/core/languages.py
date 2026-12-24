"""UI dil adları → BCP-47 kodları. Yeni dil buraya eklenir.

Liste Google Gemini Live Translate'in resmi desteklenen 78 dilini kapsar.
Kaynakta AUTO_SRC: language_codes boş bırakılır, model dili algılar.
"""

AUTO_SRC = "Otomatik"

# Sık kullanılan diller üstte, geri kalan Google Live Translate dilleri alfabetik.
LANGS = {
    "İngilizce": "en",
    "Türkçe": "tr",
    "Almanca": "de",
    "Fransızca": "fr",
    "İspanyolca": "es",
    "İtalyanca": "it",
    "Portekizce (Brezilya)": "pt-BR",
    "Portekizce (Portekiz)": "pt-PT",
    "Rusça": "ru",
    "Arapça": "ar",
    "Felemenkçe": "nl",
    "Japonca": "ja",
    "Çince (Basitleştirilmiş)": "zh-CN",
    "Çince (Geleneksel)": "zh-TW",
    "Korece": "ko",
    "Hintçe": "hi",
    "Lehçe": "pl",
    "Ukraynaca": "uk",
    "Endonezce": "id",
    "Vietnamca": "vi",
    "İsveççe": "sv",
    "Afrikaanca": "af",
    "Akanca": "ak",
    "Amharca": "am",
    "Arnavutça": "sq",
    "Azerbaycanca": "az",
    "Baskça": "eu",
    "Belarusça": "be",
    "Bengalce": "bn",
    "Birmanca": "my",
    "Bulgarca": "bg",
    "Cavaca": "jv",
    "Çekçe": "cs",
    "Danca": "da",
    "Ermenice": "hy",
    "Estonca": "et",
    "Farsça": "fa",
    "Filipince": "fil",
    "Fince": "fi",
    "Galiçyaca": "gl",
    "Guceratça": "gu",
    "Gürcüce": "ka",
    "Hausaca": "ha",
    "Hırvatça": "hr",
    "İbranice": "he",
    "İzlandaca": "is",
    "Kannadaca": "kn",
    "Katalanca": "ca",
    "Kazakça": "kk",
    "Kinyarvandaca": "rw",
    "Kmerce": "km",
    "Laoca": "lo",
    "Letonca": "lv",
    "Litvanca": "lt",
    "Macarca": "hu",
    "Makedonca": "mk",
    "Malayalamca": "ml",
    "Malayca": "ms",
    "Marathice": "mr",
    "Moğolca": "mn",
    "Nepalce": "ne",
    "Norveççe": "no",
    "Özbekçe": "uz",
    "Pencapça": "pa",
    "Rumence": "ro",
    "Sırpça": "sr",
    "Sinhalaca": "si",
    "Sintçe": "sd",
    "Slovakça": "sk",
    "Slovence": "sl",
    "Sundaca": "su",
    "Svahilice": "sw",
    "Tamilce": "ta",
    "Tayca": "th",
    "Teluguca": "te",
    "Urduca": "ur",
    "Yunanca": "el",
    "Zuluca": "zu",
}

RTL_CODES = {"ar", "fa", "he", "sd", "ur"}

# Eski kayıtlar veya Google belgelerindeki alternatif BCP-47 kodları → kanonik kod
CODE_ALIASES: dict[str, str] = {
    "zh": "zh-CN",
    "zh-cn": "zh-CN",
    "zh-hans": "zh-CN",
    "zh-sg": "zh-CN",
    "zh-tw": "zh-TW",
    "zh-hant": "zh-TW",
    "zh-hk": "zh-TW",
    "pt": "pt-BR",
    "nb": "no",
    "nn": "no",
    "tl": "fil",
    "iw": "he",
    "jw": "jv",
    "in": "id",
}

_LEGACY_NAMES: dict[str, str] = {
    "Çince": "Çince (Basitleştirilmiş)",
    "Chinese": "Çince (Basitleştirilmiş)",
    "Portekizce": "Portekizce (Brezilya)",
    "Portuguese": "Portekizce (Brezilya)",
}

_CANONICAL_CODES: dict[str, str] = {v.lower(): v for v in LANGS.values()}
_CLI_CODE_MAP: dict[str, str] = {**_CANONICAL_CODES, **CODE_ALIASES}

CODE_TO_NAME: dict[str, str] = {}
for _name, _code in LANGS.items():
    CODE_TO_NAME[_code] = _name
    CODE_TO_NAME[_code.lower()] = _name
for _alias, _target in CODE_ALIASES.items():
    CODE_TO_NAME[_alias] = CODE_TO_NAME[_target.lower()]

# Arayüz diline göre görünen adlar. Kanonik anahtarlar (LANGS) Türkçe kalır.
_EN_NAMES = {
    AUTO_SRC: "Automatic",
    "İngilizce": "English",
    "Türkçe": "Turkish",
    "Almanca": "German",
    "Fransızca": "French",
    "İspanyolca": "Spanish",
    "İtalyanca": "Italian",
    "Portekizce (Brezilya)": "Portuguese (Brazil)",
    "Portekizce (Portekiz)": "Portuguese (Portugal)",
    "Rusça": "Russian",
    "Arapça": "Arabic",
    "Felemenkçe": "Dutch",
    "Japonca": "Japanese",
    "Çince (Basitleştirilmiş)": "Chinese (Simplified)",
    "Çince (Geleneksel)": "Chinese (Traditional)",
    "Korece": "Korean",
    "Hintçe": "Hindi",
    "Lehçe": "Polish",
    "Ukraynaca": "Ukrainian",
    "Endonezce": "Indonesian",
    "Vietnamca": "Vietnamese",
    "İsveççe": "Swedish",
    "Afrikaanca": "Afrikaans",
    "Akanca": "Akan",
    "Amharca": "Amharic",
    "Arnavutça": "Albanian",
    "Azerbaycanca": "Azerbaijani",
    "Baskça": "Basque",
    "Belarusça": "Belarusian",
    "Bengalce": "Bengali",
    "Birmanca": "Burmese (Myanmar)",
    "Bulgarca": "Bulgarian",
    "Cavaca": "Javanese",
    "Çekçe": "Czech",
    "Danca": "Danish",
    "Ermenice": "Armenian",
    "Estonca": "Estonian",
    "Farsça": "Persian",
    "Filipince": "Filipino",
    "Fince": "Finnish",
    "Galiçyaca": "Galician",
    "Guceratça": "Gujarati",
    "Gürcüce": "Georgian",
    "Hausaca": "Hausa",
    "Hırvatça": "Croatian",
    "İbranice": "Hebrew",
    "İzlandaca": "Icelandic",
    "Kannadaca": "Kannada",
    "Katalanca": "Catalan",
    "Kazakça": "Kazakh",
    "Kinyarvandaca": "Kinyarwanda",
    "Kmerce": "Khmer",
    "Laoca": "Lao",
    "Letonca": "Latvian",
    "Litvanca": "Lithuanian",
    "Macarca": "Hungarian",
    "Makedonca": "Macedonian",
    "Malayalamca": "Malayalam",
    "Malayca": "Malay",
    "Marathice": "Marathi",
    "Moğolca": "Mongolian",
    "Nepalce": "Nepali",
    "Norveççe": "Norwegian",
    "Özbekçe": "Uzbek",
    "Pencapça": "Punjabi",
    "Rumence": "Romanian",
    "Sırpça": "Serbian",
    "Sinhalaca": "Sinhala",
    "Sintçe": "Sindhi",
    "Slovakça": "Slovak",
    "Slovence": "Slovenian",
    "Sundaca": "Sundanese",
    "Svahilice": "Swahili",
    "Tamilce": "Tamil",
    "Tayca": "Thai",
    "Teluguca": "Telugu",
    "Urduca": "Urdu",
    "Yunanca": "Greek",
    "Zuluca": "Zulu",
}
_EN_TO_CANONICAL = {english: canonical for canonical, english in _EN_NAMES.items()}


def canonical_name(name: str | None) -> str | None:
    """Görünen (TR/EN/eski) dil adını kanonik Türkçe ada çevirir."""
    if not name:
        return name
    if name in _EN_NAMES:
        return name
    if name in _LEGACY_NAMES:
        return _LEGACY_NAMES[name]
    return _EN_TO_CANONICAL.get(name, name)


def resolve_lang_code(code: str | None) -> str | None:
    """BCP-47 kodunu veya takma adını kanonik koda çözer; geçersizse None."""
    if not code:
        return None
    return _CLI_CODE_MAP.get(code.strip().lower())


def is_rtl(code_or_name: str | None) -> bool:
    if not code_or_name:
        return False
    canonical = canonical_name(code_or_name)
    code = LANGS.get(canonical, code_or_name).lower()
    return any(code == rtl or code.startswith(f"{rtl}-") for rtl in RTL_CODES)


def source_code(name: str | None) -> str | None:
    if not name or name in (AUTO_SRC, "Automatic", "auto", ""):
        return None
    canonical = canonical_name(name)
    if canonical == AUTO_SRC:
        return None
    return LANGS.get(canonical, name)


def dest_code(name: str | None, default: str = "tr") -> str:
    if not name:
        return default
    canonical = canonical_name(name)
    return LANGS.get(canonical, name)


def source_names() -> list[str]:
    return [AUTO_SRC, *LANGS]


def display_name(name: str | None) -> str | None:
    """Kanonik dil adını geçerli arayüz dilinde gösterir."""
    if not name:
        return name
    canonical = canonical_name(name)
    from ahenk.core.i18n import get_ui_lang

    if get_ui_lang() == "en":
        return _EN_NAMES.get(canonical, canonical)
    return canonical


def display_source_names() -> list[str]:
    return [display_name(name) for name in source_names()]


def display_language_names() -> list[str]:
    return [display_name(name) for name in LANGS]


def _lookup_lang_name(code: str) -> str | None:
    norm = code.lower()
    found = CODE_TO_NAME.get(norm)
    if found is not None:
        return found
    if "-" in norm:
        return CODE_TO_NAME.get(norm.split("-", 1)[0])
    return None


def lang_code_to_name(code: str, default: str = "Türkçe") -> str:
    if not code:
        return default
    if code in LANGS:
        return code
    if code in _LEGACY_NAMES:
        return _LEGACY_NAMES[code]
    canonical = _EN_TO_CANONICAL.get(code)
    if canonical in LANGS:
        return canonical
    return _lookup_lang_name(code) or default


def src_code_to_name(code: str, default: str = AUTO_SRC) -> str:
    if not code or code.lower() in ("auto", "none"):
        return AUTO_SRC
    if code == AUTO_SRC or code in LANGS:
        return code
    if code in _LEGACY_NAMES:
        return _LEGACY_NAMES[code]
    canonical = _EN_TO_CANONICAL.get(code)
    if canonical == AUTO_SRC or canonical in LANGS:
        return canonical
    return _lookup_lang_name(code) or default
