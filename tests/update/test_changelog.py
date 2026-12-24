"""Sürüm notları: dosya, GitHub yanıtı ve arayüz dili."""

import json
import re

import pytest

from ahenk.core.meta import __version__
from ahenk.update import changelog, updater

SAMPLE = """# Sürüm Notları / Changelog

## v1.2.0 — 2027-02-01

### Türkçe

- **Yeni** özellik.

### English

- **New** feature.

## v1.1.0 — 2027-01-01

Dil başlığı olmayan eski not.
"""


def release(version, body, **extra):
    return {"tag_name": f"v{version}", "published_at": "2027-02-01T10:00:00Z", "body": body, **extra}


def fake_releases(monkeypatch, reply):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            return json.dumps(reply).encode()

    def request(url):
        assert url == updater.RELEASES_API
        if isinstance(reply, Exception):
            raise reply
        return Response()

    monkeypatch.setattr(updater, "_request", request)


def test_parse_splits_versions_and_localized_picks_the_interface_language():
    new, old = changelog.parse(SAMPLE.replace("\n", "\r\n"))
    assert (new.version, new.date) == ("1.2.0", "2027-02-01")
    assert changelog.localized(new.text, "tr") == "- **Yeni** özellik."
    assert changelog.localized(new.text, "en") == "- **New** feature."
    assert changelog.localized(old.text, "en") == "Dil başlığı olmayan eski not."


def test_shipped_changelog_describes_this_version_in_both_languages():
    """Yayın iş akışı bu metni sürüm sayfasına koyar; eksikse yayın durur."""
    assert changelog.bundled_notes()[0].version == __version__
    text = changelog.notes_for(__version__)
    assert changelog.localized(text, "tr") != changelog.localized(text, "en")
    with pytest.raises(ValueError):
        changelog.notes_for("99.0.0")


def test_update_notes_cover_every_skipped_stable_version(monkeypatch):
    latest = release("1.3.0", "üç")
    fake_releases(monkeypatch, [
        latest,
        release("1.4.0", "bildirilenden yeni"),
        release("1.2.5", "taslak", draft=True),
        release("1.2.4", "deneme", prerelease=True),
        release("1.2.0", "iki\r\n\r\n**Full Changelog**: https://github.com/x/compare/a...b"),
        release("1.1.0", ""),
        release("1.0.0", "kurulu"),
        {"tag_name": "nightly", "body": "sürüm değil"},
        None,
    ])
    notes = updater._release_notes(latest, "1.0.0")
    assert [(n.version, n.date, n.text) for n in notes] == [
        ("1.3.0", "2027-02-01", "üç"), ("1.2.0", "2027-02-01", "iki"),
    ]


@pytest.mark.parametrize("reply", [updater.UpdateError("çevrimdışı"), {"message": "rate limit"}])
def test_unavailable_release_list_still_shows_the_latest_notes(monkeypatch, reply):
    fake_releases(monkeypatch, reply)
    assert [n.text for n in updater._release_notes(release("1.3.0", "üç"), "1.0.0")] == ["üç"]


def test_version_is_the_same_everywhere():
    import tomllib
    from pathlib import Path

    root = Path(__file__).parents[2]
    assert tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"] == __version__
    info = (root / "packaging/version_info.txt").read_text("utf-8")
    assert set(re.findall(r"\d+\.\d+\.\d+\.\d+", info)) == {f"{__version__}.0"}
    for readme in ("README.md", "docs/README.en.md"):
        assert f"version-{__version__}-blue" in (root / readme).read_text("utf-8")
