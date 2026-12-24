"""Every text file the code opens, and every program output it decodes, names its encoding."""
from __future__ import annotations

import ast
from pathlib import Path

import config

ROOT = Path(config.__file__).resolve().parent
NOT_TEXT_FILES = {"wave.open", "tarfile.open", "Image.open"}


def _files() -> list[Path]:
    found = [*ROOT.glob("*.py"), *(ROOT / "scripts").rglob("*.py"),
             *(ROOT / "webapp").rglob("*.py")]
    return [p for p in found if "tests" not in p.parts and p.name != "conftest.py"]


def _unnamed(source: str) -> list[int]:
    """Line numbers of the calls that leave the encoding to the computer's locale."""
    out = []
    for n in ast.walk(ast.parse(source)):
        if not isinstance(n, ast.Call) or ast.unparse(n.func) in NOT_TEXT_FILES:
            continue
        name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
        given = {k.arg: k.value for k in n.keywords}
        if "encoding" in given:
            continue
        if name == "open":
            args = [*n.args, *([given["mode"]] if "mode" in given else [])]
            modes = [a.value for a in args
                     if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if not any(len(m) <= 3 and "b" in m for m in modes):
                out.append(n.lineno)
        elif name in ("read_text", "write_text", "FileHandler") or "text" in given:
            out.append(n.lineno)
    return sorted(out)


def test_the_check_finds_an_unnamed_encoding():
    assert _unnamed("p.open()\np.open('rb')\np.read_text(encoding='utf-8')\np.write_text(x)\n"
                    "run(c, text=True)\nwave.open(p)\n") == [1, 4, 5]


def test_every_text_open_names_its_encoding():
    files = _files()
    assert len(files) > 30
    assert [f"{p.relative_to(ROOT)}:{line}" for p in files
            for line in _unnamed(p.read_text(encoding="utf-8"))] == []
