"""Text extraction and chunking. No OCR: image-only PDFs report 'no extractable text'."""
import io
import re
from dataclasses import dataclass
from pathlib import PurePath

SUPPORTED = {".txt": "text/plain", ".md": "text/markdown", ".markdown": "text/markdown",
             ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             ".pdf": "application/pdf"}


class ExtractionError(Exception):
    pass


@dataclass
class Segment:
    text: str
    label: str = ""  # e.g. "page 2"


def safe_filename(name: str) -> str:
    base = PurePath(name.replace("\\", "/")).name
    base = re.sub(r"[^A-Za-z0-9._\- ]", "_", base).strip(" .")
    return (base or "upload")[:150]


def extension(name: str) -> str:
    return PurePath(name).suffix.lower()


def extract_segments(data: bytes, ext: str) -> list[Segment]:
    try:
        if ext in (".txt", ".md", ".markdown"):
            return [Segment(data.decode("utf-8", errors="replace"))]
        if ext == ".docx":
            from docx import Document

            doc = Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for t in doc.tables:
                for row in t.rows:
                    parts.append(" | ".join(c.text.strip() for c in row.cells))
            return [Segment("\n".join(parts))]
        if ext == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ExtractionError("The PDF is password-protected and cannot be read.")
            return [Segment((pg.extract_text() or ""), f"page {i}") for i, pg in enumerate(reader.pages, 1)]
    except ExtractionError:
        raise
    except Exception as e:  # noqa: BLE001 - parser errors vary by library
        raise ExtractionError(f"The file could not be parsed ({type(e).__name__}). It may be corrupt.") from e
    raise ExtractionError(f"Unsupported file type {ext!r}")


@dataclass
class ChunkSpec:
    text: str
    start: int
    end: int
    location: str


def _split_segment(text: str, label: str, base: int, max_chars: int) -> list[ChunkSpec]:
    """Greedy line-aligned chunks; offsets are relative to the joined document via `base`."""
    out: list[ChunkSpec] = []
    lines = text.split("\n")
    i, pos = 0, 0
    while i < len(lines):
        if not lines[i].strip():  # skip leading blank lines
            pos += len(lines[i]) + 1
            i += 1
            continue
        start_pos, first = pos, i
        size = 0
        while i < len(lines) and (size == 0 or size + len(lines[i]) + 1 <= max_chars):
            size += len(lines[i]) + 1
            pos += len(lines[i]) + 1
            i += 1
        body = "\n".join(lines[first:i]).rstrip()
        last = first + len(body.split("\n"))  # 1-based number of the last non-blank line
        loc = label or (f"line {first + 1}" if last == first + 1 else f"lines {first + 1}-{last}")
        out.append(ChunkSpec(body, base + start_pos, base + start_pos + len(body), loc))
    return out


def build_text_and_chunks(segments: list[Segment], max_chars: int = 900) -> tuple[str, list[ChunkSpec]]:
    """Join segments and split into line-aligned chunks with offsets and locations."""
    parts: list[str] = []
    chunks: list[ChunkSpec] = []
    offset = 0
    for seg in segments:
        text = seg.text.replace("\r\n", "\n").strip()
        if not text:
            continue
        chunks += _split_segment(text, seg.label, offset, max_chars)
        parts.append(text)
        offset += len(text) + 2  # length of the "\n\n" joiner
    return "\n\n".join(parts), chunks
