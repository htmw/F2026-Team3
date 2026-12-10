"""Split parsed pages into searchable passages (spec 39 §4.4). A passage never crosses a level 1-2 heading, keeps its
heading path and the page of its first block, and repeats the end of the previous passage only within a section."""
import re
from dataclasses import dataclass

from services.knowledge.parsers import Page

SIZE = 800
OVERLAP = 120
LONG_PARAGRAPH = 1200
MIN_CHARS = 40
MAX_CHUNKS = 5000
HEADING_MAX = 300


class TooManyChunks(Exception):
    pass


@dataclass
class ChunkDraft:
    content: str
    heading: str | None
    page_number: int | None


SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(•])")


def sentences(text: str) -> list[str]:
    return [part.strip() for part in SENTENCE.split(text) if part.strip()]


def _split_long(text: str, size: int) -> list[str]:
    """A paragraph over LONG_PARAGRAPH chars, packed by sentences (a single huge sentence is cut by words)."""
    pieces, current = [], ""
    for sentence in sentences(text):
        while len(sentence) > size:
            cut = sentence.rfind(" ", 0, size)
            cut = cut if cut > size // 2 else size
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if current and len(current) + 1 + len(sentence) > size:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def _tail(text: str, overlap: int) -> str:
    """The last whole sentences of a passage, at most `overlap` chars (empty when one sentence is already longer)."""
    tail = ""
    for sentence in reversed(sentences(text)):
        candidate = f"{sentence} {tail}".strip()
        if len(candidate) > overlap:
            break
        tail = candidate
    return tail


def chunk(pages: list[Page], size: int = SIZE, overlap: int = OVERLAP) -> list[ChunkDraft]:
    path: list[str] = []  # heading texts by level (index 0 = level 1)
    chunks: list[ChunkDraft] = []
    current: list[str] = []
    current_page: int | None = None
    current_heading: str | None = None
    section_tail = ""  # overlap text carried to the next passage of the same section

    def heading_text() -> str | None:
        joined = " › ".join(part for part in path if part)
        return joined[:HEADING_MAX] or None

    def flush(new_section: bool):
        nonlocal current, section_tail, current_page
        body = " ".join(current).strip()
        if body:
            if chunks and len(body) < MIN_CHARS and chunks[-1].heading == current_heading:
                chunks[-1].content = f"{chunks[-1].content} {body}"
            elif len(body) >= MIN_CHARS or not chunks or chunks[-1].heading != current_heading:
                chunks.append(ChunkDraft(body, current_heading, current_page))
            if len(chunks) > MAX_CHUNKS:
                raise TooManyChunks()
            section_tail = "" if new_section else _tail(body, overlap)
        elif new_section:
            section_tail = ""
        current = []
        current_page = None

    for page in pages:
        for block in page.blocks:
            text = block.text.strip()
            if not text:
                continue
            if block.heading_level:
                level = block.heading_level
                flush(new_section=level <= 2)
                del path[level - 1:]
                path.extend([""] * (level - 1 - len(path)))
                path.append(text)
                current_heading = heading_text()
                continue
            parts = _split_long(text, size) if len(text) > LONG_PARAGRAPH else [text]
            for part in parts:
                length = sum(len(p) + 1 for p in current)
                if current and length + len(part) > size:
                    flush(new_section=False)
                if not current:
                    current_page = page.number
                    current_heading = heading_text()
                    if section_tail and not part.startswith(section_tail):
                        current.append(section_tail)
                current.append(part)
    flush(new_section=True)
    return chunks
