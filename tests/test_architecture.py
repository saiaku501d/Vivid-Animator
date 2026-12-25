"""Залежності між пакетами йдуть лише в один бік: ui → services → storage → core."""

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).parent.parent / "vivid_animator"
FORBIDDEN = {
    "core": {"PyQt6", "storage", "services", "ui"},
    "storage": {"PyQt6", "services", "ui"},
    "services": {"PyQt6.QtWidgets", "ui"},
}


def imported_modules(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield node.module or ""


@pytest.mark.parametrize("layer", FORBIDDEN)
def test_layer_does_not_import_upper_layers(layer):
    for path in (PACKAGE / layer).rglob("*.py"):
        for module in imported_modules(path):
            for forbidden in FORBIDDEN[layer]:
                assert not f"{module}.".startswith(f"{forbidden}."), f"{path.name}: {module}"
