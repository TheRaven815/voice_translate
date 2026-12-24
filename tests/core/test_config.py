"""Ayar dosyası: anahtar kaydı ve çözüm sırası."""

import json

import pytest

from ahenk.core import config


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "load_dotenv", lambda: None)
    monkeypatch.setenv("AHENK_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

def test_save_load_roundtrip(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    config.save_api_key("  sk-live-1  ")
    assert config.load().api_key == "sk-live-1"
    assert config.resolve_api_key() == "sk-live-1"


def test_empty_save_clears_key(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    config.save_api_key("sk-live-1")
    config.save_api_key("  ")
    assert config.resolve_api_key() == ""


def test_resolve_prefers_cli_then_env_then_file(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    config.save_api_key("from-file")
    assert config.resolve_api_key() == "from-file"
    monkeypatch.setenv("GEMINI_API_KEY", "from-env")
    assert config.resolve_api_key() == "from-env"
    assert config.resolve_api_key("from-cli") == "from-cli"


def test_resolve_reuses_loaded_settings_but_respects_environment(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    settings = config.Settings(api_key=" from-file ")
    monkeypatch.setattr(config, "load", lambda: pytest.fail("Ayarlar tekrar okundu"))
    assert config.resolve_api_key(settings=settings) == "from-file"
    monkeypatch.setenv("GEMINI_API_KEY", "from-env")
    assert config.resolve_api_key(settings=settings) == "from-env"


def test_corrupt_file_is_empty_settings(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    assert config.load().api_key == ""
    assert config.resolve_api_key() == ""


def test_save_preserves_unknown_fields(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_key": "old", "theme": "dark"}), encoding="utf-8")
    config.save_api_key("new")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["api_key"] != "new"  # sifreli saklanmali
    assert config.load().api_key == "new"
    assert data["theme"] == "dark"


def test_api_key_encrypted_on_disk(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    plain = "AIzaSyTestSecret123"
    config.save_api_key(plain)
    path = tmp_path / "config.json"
    raw_content = path.read_text(encoding="utf-8")
    assert plain not in raw_content
    assert config.load().api_key == plain
    assert config.resolve_api_key() == plain


def test_legacy_unencrypted_key_load(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_key": "AIzaSyLegacyKey"}), encoding="utf-8")
    assert config.load().api_key == "AIzaSyLegacyKey"


def test_legacy_xor_key_load(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    import base64
    plain = "AIzaSyLegacySecretKey"
    data = plain.encode("utf-8")
    sec = config._SECRET_KEY
    xor_b64 = base64.b64encode(bytes(b ^ sec[i % len(sec)] for i, b in enumerate(data))).decode("ascii")
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_key": xor_b64}), encoding="utf-8")
    assert config.load().api_key == plain

def test_save_preferences(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    config.save_preferences(
        input_device="Mic 1",
        input_application=r"C:\Program Files\Browser\browser.exe",
        output_device="Speaker 1",
        src_lang="en",
        dst_lang="tr",
        window_geom="900x500+100+100",
        overlay_geom="500x50+200+200",
        mute_shortcut="Ctrl+Alt+M",
        start_stop_shortcut="F9",
        dub_mute_source=True,
    )
    loaded = config.load()
    assert loaded.input_device == "Mic 1"
    assert loaded.input_application == r"C:\Program Files\Browser\browser.exe"
    assert loaded.output_device == "Speaker 1"
    assert loaded.src_lang == "en"
    assert loaded.dst_lang == "tr"
    assert loaded.window_geom == "900x500+100+100"
    assert loaded.overlay_geom == "500x50+200+200"
    assert loaded.mute_shortcut == "Ctrl+Alt+M"
    assert loaded.start_stop_shortcut == "F9"
    assert loaded.dub_mute_source is True
    config.save_preferences(dub_mute_source=False, dub_background=True)
    bed = config.load()
    assert bed.dub_background is True
    assert bed.dub_mute_source is False
    assert bed.dub_background_gain == pytest.approx(1.0 / 6.0)
    config.save_preferences(dub_background_gain=0.4)
    assert config.load().dub_background_gain == pytest.approx(0.4)
    config.save_preferences(dub_background_gain=1.8)
    assert config.load().dub_background_gain == pytest.approx(1.0)

def test_dpapi_failure_raises_oserror_and_does_not_save_plaintext(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(config.os, "name", "nt")

    def failing_dpapi_protect(_data):
        raise RuntimeError("Simulated DPAPI failure")

    monkeypatch.setattr(config, "_dpapi_protect", failing_dpapi_protect, raising=False)

    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(json.dumps({"api_key": "safe_existing"}), encoding="utf-8")

    import pytest
    with pytest.raises(OSError, match="DPAPI"):
        config.save_api_key("AIzaSyDangerousPlainKey")

    # File content must still be safe_existing, not overwritten with plaintext key
    data = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert data["api_key"] == "safe_existing"
    assert "AIzaSyDangerousPlainKey" not in cfg_file.read_text(encoding="utf-8")

def test_h15_malformed_config_values_fall_back_safely(tmp_path, monkeypatch):
    """H15: JSON geçerli ama alan değerleri bozukken ValueError atmamalı, varsayılanlara düşmeli."""
    _isolate(tmp_path, monkeypatch)
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps({
            "overlay_font_size": "bad_font_size",
            "overlay_alpha": "not_a_float",
            "theme": "unsupported_neon_theme",
            "ui_lang": "invalid_lang",
            "always_on_top": "not_a_bool",
        }),
        encoding="utf-8",
    )
    loaded = config.load()
    assert loaded.overlay_font_size == 13
    assert loaded.overlay_alpha == 0.92
    assert loaded.theme == "dark"
    assert loaded.ui_lang == "tr"
    assert loaded.always_on_top is False


def test_h16_corrupt_config_is_backed_up_and_salvages_keys(tmp_path, monkeypatch):
    """H16: Bozuk config dosyası save_preferences sırasında yok edilmemeli, yedeklenmeli ve kurtarılmalı."""
    _isolate(tmp_path, monkeypatch)
    cfg_file = tmp_path / "config.json"
    # api_key içeren ancak sonradan sözdizimi bozulan bir dosya
    cfg_file.write_text('{\n  "api_key": "safe_encrypted_key",\n  "broken_syntax": [,\n', encoding="utf-8")

    # save_preferences çağrıldığında
    config.save_preferences(theme="light")

    # 1. Orijinal bozuk dosya .bak olarak korunmuş olmalı
    bak_file = tmp_path / "config.json.bak"
    assert bak_file.is_file()
    assert "broken_syntax" in bak_file.read_text(encoding="utf-8")

    # 2. Kurtarılabilen api_key yeni dosyada korunmuş olmalı (kaybolmamalı)
    new_data = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert new_data.get("api_key") == "safe_encrypted_key"
    assert new_data.get("theme") == "light"

def test_g02_ahenk_config_priority_and_isolation(tmp_path, monkeypatch):
    """G02: AHENK_CONFIG ortam değişkeni varsa VOICE_TRANSLATE_CONFIG yerine öncelikli olmalı ve izole edilmeli."""
    ahenk_cfg = tmp_path / "ahenk_custom.json"
    vt_cfg = tmp_path / "vt_custom.json"
    monkeypatch.setenv("AHENK_CONFIG", str(ahenk_cfg))
    monkeypatch.setenv("VOICE_TRANSLATE_CONFIG", str(vt_cfg))

    assert config.config_path() == ahenk_cfg

    # AHENK_CONFIG kaldırıldığında VOICE_TRANSLATE_CONFIG'e düşmeli
    monkeypatch.delenv("AHENK_CONFIG", raising=False)
    assert config.config_path() == vt_cfg


def test_reset_keeps_api_key_and_restores_defaults(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    config.save_api_key("sk-reset")
    config.save_preferences(
        theme="light",
        ui_lang="en",
        mute_shortcut="Ctrl+Alt+M",
        start_stop_shortcut="F9",
        dub_mute_source=True,
    )

    config.reset()

    loaded = config.load()
    assert loaded.api_key == "sk-reset"
    assert loaded.theme == "dark"
    assert loaded.ui_lang == "tr"
    assert loaded.mute_shortcut == "Ctrl+Shift+M"
    assert loaded.start_stop_shortcut == "Ctrl+Shift+Space"
    assert loaded.dub_mute_source is False
    path = tmp_path / "config.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == {"api_key"}


def test_glossary_and_ducking_persistence_ignores_legacy_volume(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    raw_glossary = (
        "# yorum satırı\n"
        "- Kubernetes\n"
        "* LLM: Büyük Dil Modeli\n"
        "• RAG = Erişim Destekli Üretim\n"
        "Zero-shot -> Sıfır Örnekli\n"
    )
    parsed = config.parse_glossary(raw_glossary)
    assert parsed == [
        "Kubernetes",
        "LLM: Büyük Dil Modeli",
        "RAG = Erişim Destekli Üretim",
        "Zero-shot -> Sıfır Örnekli",
    ]
    assert config.parse_glossary("   \n# sadece yorum\n") is None

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"translation_volume": 0.5}), encoding="utf-8")
    defaults = config.load()
    assert not hasattr(defaults, "translation_volume")
    assert defaults.save_history is False
    config.save_preferences(
        glossary="Ahenk: Ahenk\nWASAPI: WASAPI",
        dub_ducking=False,
        save_history=True,
    )
    loaded = config.load()
    assert "translation_volume" not in json.loads(path.read_text(encoding="utf-8"))
    assert loaded.glossary == "Ahenk: Ahenk\nWASAPI: WASAPI"
    assert loaded.dub_ducking is False
    assert loaded.save_history is True

    config.save_api_key("sk-keep")
    config.save_preferences(glossary="Test", dub_ducking=False)
    config.reset()
    after_reset = config.load()
    assert after_reset.api_key == "sk-keep"
    assert after_reset.glossary == ""
    assert after_reset.dub_ducking is True
    assert after_reset.save_history is False


def test_r01_pause_shortcut_and_push_to_talk_persistence(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    defaults = config.load()
    assert defaults.pause_shortcut == "Ctrl+Shift+F8"
    assert defaults.push_to_talk is False

    config.save_preferences(pause_shortcut="Ctrl+Shift+P", push_to_talk=True)
    loaded = config.load()
    assert loaded.pause_shortcut == "Ctrl+Shift+P"
    assert loaded.push_to_talk is True

    config.save_preferences(pause_shortcut="")
    assert config.load().pause_shortcut == ""

    # Malformed values fall back safely
    (tmp_path / "config.json").write_text(
        json.dumps({"pause_shortcut": 12345, "push_to_talk": "not_bool"}),
        encoding="utf-8",
    )
    fallback = config.load()
    assert fallback.pause_shortcut == "Ctrl+Shift+F8"
    assert fallback.push_to_talk is False

    config.save_api_key("sk-ptt")
    config.save_preferences(pause_shortcut="F8", push_to_talk=True)
    config.reset()
    reset_cfg = config.load()
    assert reset_cfg.api_key == "sk-ptt"
    assert reset_cfg.pause_shortcut == "Ctrl+Shift+F8"
    assert reset_cfg.push_to_talk is False


def _locked(monkeypatch, failures):
    """Ayar dosyasının ilk `failures` okumasını kilitli gösterir."""
    real = config.Path.read_bytes
    left = [failures]

    def read_bytes(self):
        if self == config.config_path() and left[0] > 0:
            left[0] -= 1
            raise PermissionError(13, "kilitli")
        return real(self)

    monkeypatch.setattr(config.Path, "read_bytes", read_bytes)
    monkeypatch.setattr(config, "_IO_RETRY_DELAYS", (0, 0, 0))
    return left


def _full_config():
    config.save_api_key("AIzaKayitli")
    config.save_preferences(glossary="Ahenk: Ahenk", mute_shortcut="Ctrl+Alt+M", overlay_font_size=20, theme="light")
    return config.config_path().read_bytes()


def test_short_file_lock_does_not_lose_settings(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _full_config()
    _locked(monkeypatch, 2)
    config.save_preferences(theme="dark")
    loaded = config.load()
    assert (loaded.api_key, loaded.glossary, loaded.mute_shortcut) == ("AIzaKayitli", "Ahenk: Ahenk", "Ctrl+Alt+M")
    assert loaded.theme == "dark"
    assert not list(tmp_path.glob("*.bak")) and not list(tmp_path.glob("*.tmp"))


def test_unreadable_file_is_never_overwritten(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    before = _full_config()
    left = _locked(monkeypatch, 10**6)
    for write in (
        lambda: config.save_preferences(theme="dark"), lambda: config.save_api_key("x"), config.reset,
    ):
        with pytest.raises(config.ConfigUnreadableError):
            write()
    assert config.load().api_key == ""
    assert config.read_blocked()

    # Dosya sonradan açılsa da varsayılanlarla çalışan oturum üzerine yazmamalı.
    left[0] = 0
    with pytest.raises(config.ConfigUnreadableError):
        config.save_preferences(glossary="")
    assert config.config_path().read_bytes() == before
    assert config.load().glossary == "Ahenk: Ahenk"
    assert not config.read_blocked()
    config.save_preferences(theme="dark")


def test_failed_write_keeps_the_old_file_and_leaves_no_temp(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    before = _full_config()
    monkeypatch.setattr(config, "_IO_RETRY_DELAYS", ())

    def replace(self, target):
        raise PermissionError(13, "kilitli")

    monkeypatch.setattr(config.Path, "replace", replace)
    with pytest.raises(PermissionError):
        config.save_preferences(theme="dark")
    assert config.config_path().read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))


def test_each_corruption_is_backed_up_and_every_readable_field_survives(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    path = tmp_path / "config.json"
    damaged = _full_config().decode("utf-8").replace("{", "{ bozuk,", 1).encode("utf-8")
    path.write_bytes(damaged)
    config.load()
    config.save_preferences(theme="dark")
    loaded = config.load()
    assert (loaded.api_key, loaded.glossary, loaded.overlay_font_size) == ("AIzaKayitli", "Ahenk: Ahenk", 20)

    path.write_bytes(b"{ikinci")
    config.load()
    assert {item.read_bytes() for item in tmp_path.glob("*.bak")} == {damaged, b"{ikinci"}
    assert len(list(tmp_path.glob("*.bak"))) == 2


def test_plaintext_key_is_protected_on_the_next_save(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_key": "AIzaSyLegacyKey"}), encoding="utf-8")
    config.save_preferences(theme="light")
    assert config.load().api_key == "AIzaSyLegacyKey"
    if config.os.name == "nt":
        assert "AIzaSyLegacyKey" not in path.read_text(encoding="utf-8")


def test_misspelled_preference_is_rejected_instead_of_being_lost():
    with pytest.raises(TypeError):
        config.save_preferences(overlay_alhpa=0.5)
