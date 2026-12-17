"""Tiny markdown subset parser shared by the DOCX and PDF renderers.

Supports: ### headings, '- ' bullets, '> ' notices, pipe tables, **bold**, _italic_ (whole-line), paragraphs.
"""
import re
from dataclasses import dataclass, field


@dataclass
class Block:
    kind: str  # h | p | ul | table | note
    text: str = ""
    items: list[str] = field(default_factory=list)
    header: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse(md: str) -> list[Block]:
    blocks: list[Block] = []
    lines = md.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        ln = lines[i].rstrip()
        if not ln.strip():
            i += 1
        elif ln.startswith("###"):
            blocks.append(Block("h", ln.lstrip("#").strip()))
            i += 1
        elif ln.lstrip().startswith("|"):
            tbl = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                tbl.append(lines[i])
                i += 1
            rows = [_cells(t) for t in tbl if not re.fullmatch(r"\|?[\s:\-|]+\|?", t.strip())]
            if rows:
                blocks.append(Block("table", header=rows[0], rows=rows[1:]))
        elif ln.lstrip().startswith("- "):
            items = []
            while i < len(lines) and lines[i].lstrip().startswith("- "):
                items.append(lines[i].lstrip()[2:].strip())
                i += 1
            blocks.append(Block("ul", items=items))
        elif ln.startswith(">"):
            blocks.append(Block("note", ln.lstrip("> ").strip()))
            i += 1
        else:
            para = [ln.strip()]
            i += 1
            while i < len(lines) and lines[i].strip() and not re.match(r"^(\s*[-|>]|###)", lines[i]):
                para.append(lines[i].strip())
                i += 1
            blocks.append(Block("p", " ".join(para)))
    return blocks


def inline_runs(text: str) -> list[tuple[str, bool, bool]]:
    """Split into (text, bold, italic) runs for **bold**, _italic_ and `code` (rendered plain)."""
    runs: list[tuple[str, bool, bool]] = []
    for part in re.split(r"(\*\*[^*]+\*\*|(?<!\w)_[^_]+_(?!\w))", text):
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            runs.append((part[2:-2], True, False))
        elif part.startswith("_") and part.endswith("_") and len(part) > 2:
            runs.append((part[1:-1], False, True))
        elif part:
            runs.append((part.replace("`", ""), False, False))
    return runs
