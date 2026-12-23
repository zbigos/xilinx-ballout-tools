"""Rules for the code itself, as AGENTS.md states them."""
import pytest

from ballout.blocks.base import Block
from helpers import ROOT

MAX_LINES = 350
NOT_OURS = {"build", "venv"}            # and hidden directories such as .venv


def test_no_python_file_is_too_long():
    files = [p for p in ROOT.rglob("*.py")
             if not any(part in NOT_OURS or part.startswith(".") for part in p.relative_to(ROOT).parts)]
    assert ROOT / "ballout/cli.py" in files
    lengths = {str(p.relative_to(ROOT)): len(p.read_text(encoding="utf-8").splitlines()) for p in files}
    assert {name: n for name, n in lengths.items() if n > MAX_LINES} == {}


def test_a_block_without_a_check_is_refused():
    class Unchecked(Block):
        def signals(self): return []

        def place(self, board): pass

    with pytest.raises(TypeError, match="abstract method '?check"):
        Unchecked({"name": "x"}, None)
