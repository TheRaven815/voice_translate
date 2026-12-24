"""Katman sırası: alt katman üsttekini içe aktarmaz."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]
ALLOWED = {
    "core": set(),
    "system": {"core"},
    "update": {"core"},
    "audio": {"core", "system"},
    "translation": {"core", "audio"},
    "gui": {"core", "system", "update", "audio", "translation"},
}


def test_packages_only_import_the_layers_below_them():
    broken = []
    for layer, allowed in ALLOWED.items():
        for path in (ROOT / "ahenk" / layer).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text("utf-8"))):
                names = [node.module or ""] if isinstance(node, ast.ImportFrom) else (
                    [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
                )
                broken += [
                    f"{path.relative_to(ROOT)}:{node.lineno}: {name}" for name in names
                    if name.startswith("ahenk.") and name.split(".")[1] not in allowed | {layer}
                ]
    assert broken == []
    assert {p.name for p in (ROOT / "ahenk").iterdir() if (p / "__init__.py").exists()} == set(ALLOWED)


def test_root_folder_has_no_loose_modules():
    assert not list(ROOT.glob("*.py"))
