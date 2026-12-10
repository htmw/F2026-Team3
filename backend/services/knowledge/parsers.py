"""Turn an uploaded file into pages of blocks (spec 39 §4.3). The type comes from the file name and the bytes, never
from the client's Content-Type. pypdf and python-docx are imported only when a PDF or Word file arrives, so the rest
of the knowledge base works without them."""
import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser

KINDS = ("pdf", "docx", "markdown", "html", "text")
MAX_PAGES = 2000

UNSUPPORTED = "This file type isn't supported. Upload a PDF, Word (.docx), Markdown, HTML or text file."
ENCRYPTED = "This PDF is password-protected."
NO_TEXT = "We couldn't find any text. Scanned PDFs need a text layer (OCR) first."
TOO_LONG = "This document is too long (over 2,000 pages)."
MISSING_LIBRARY = "{kind} support isn't installed on this server. Ask the developers to install the requirements."


class ParseError(Exception):
    """A file we can't read; the message is shown to the admin."""


@dataclass
class Block:
    text: str
    heading_level: int = 0  # 0 = paragraph, 1-3 = heading


@dataclass
class Page:
    number: int | None
    blocks: list[Block] = field(default_factory=list)


def detect_type(filename: str, data: bytes) -> str:
    """pdf / docx / markdown / html / text, from the extension checked against the bytes. Raises ParseError."""
    name = (filename or "").lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"PK"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "word/document.xml" in archive.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass
        raise ParseError(UNSUPPORTED)
    if ext in ("pdf", "docx"):  # the name says binary, the bytes say otherwise
        raise ParseError(UNSUPPORTED)
    if b"\x00" in data[:4096]:
        raise ParseError(UNSUPPORTED)
    if ext in ("md", "markdown"):
        return "markdown"
    if ext in ("html", "htm"):
        return "html"
    if ext in ("txt", "text", ""):
        return "text"
    raise ParseError(UNSUPPORTED)


def decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _clean(text: str) -> str:
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # regis-\ntration
    text = re.sub(r"[ \t\f\v]+", " ", text)
    return text.strip()


NUMBERED = re.compile(r"^(\d+(\.\d+)*)\.?\s+[A-Z]")


def _guess_heading(line: str) -> int:
    """1-3 for lines that look like headings in plain text and PDFs, else 0."""
    words = line.split()
    if not words or len(line) > 90 or line.endswith((".", ",", ";", ":")):
        return 0
    match = NUMBERED.match(line)
    if match:
        return min(match.group(1).count(".") + 1, 3) if len(words) <= 12 else 0
    letters = [c for c in line if c.isalpha()]
    if len(letters) >= 4 and all(c.isupper() for c in letters) and len(words) <= 10:
        return 1
    return 0


def _paragraphs(text: str, guess: bool = True) -> list[Block]:
    """Blank-line separated paragraphs; a short heading-like first line becomes its own heading block."""
    blocks = []
    for chunk in re.split(r"\n\s*\n", text):
        lines = [line.strip() for line in chunk.splitlines() if line.strip()]
        while lines and guess and _guess_heading(lines[0]):
            blocks.append(Block(lines[0], _guess_heading(lines[0])))
            lines = lines[1:]
        if lines:
            blocks.append(Block(_clean("\n".join(lines)).replace("\n", " ")))
    return blocks


def _markdown(text: str) -> list[Page]:
    blocks, paragraph = [], []

    def flush():
        if paragraph:
            blocks.append(Block(" ".join(paragraph)))
            paragraph.clear()

    for raw in text.splitlines():
        line = raw.strip()
        heading = re.match(r"^(#{1,6})\s+(.*?)\s*#*$", line)
        if heading:
            flush()
            blocks.append(Block(heading.group(2), min(len(heading.group(1)), 3)))
        elif not line:
            flush()
        else:
            paragraph.append(re.sub(r"^[-*+]\s+", "• ", line))
    flush()
    return [Page(None, blocks)]


class _Html(HTMLParser):
    SKIP = {"script", "style", "nav", "head", "noscript"}
    HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 3, "h5": 3, "h6": 3}
    BREAKS = {"p", "div", "li", "tr", "br", "section", "article", "table", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self.buffer: list[str] = []
        self.skip = 0
        self.level = 0

    def _flush(self):
        text = _clean(" ".join(self.buffer))
        if text:
            self.blocks.append(Block(text, self.level))
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.HEADINGS:
            self._flush()
            self.level = self.HEADINGS[tag]
        elif tag in self.BREAKS:
            self._flush()

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.HEADINGS:
            self._flush()
            self.level = 0
        elif tag in self.BREAKS:
            self._flush()

    def handle_data(self, data):
        if not self.skip:
            self.buffer.append(data)


def _html(text: str) -> list[Page]:
    parser = _Html()
    parser.feed(text)
    parser.close()
    parser._flush()
    return [Page(None, parser.blocks)]


def _pdf(data: bytes) -> list[Page]:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError:
        raise ParseError(MISSING_LIBRARY.format(kind="PDF")) from None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:  # some PDFs are "encrypted" with an empty password and still readable
                if not reader.decrypt(""):
                    raise ParseError(ENCRYPTED)
            except ParseError:
                raise
            except Exception:
                raise ParseError(ENCRYPTED) from None
        if len(reader.pages) > MAX_PAGES:
            raise ParseError(TOO_LONG)
        texts = [(page.extract_text() or "") for page in reader.pages]
    except ParseError:
        raise
    except (PdfReadError, ValueError, KeyError) as exc:
        raise ParseError(f"We couldn't read this PDF ({exc}).") from None

    # Running headers/footers: a line on at least 60 % of the pages (only when there are 3+ pages).
    counts = Counter()
    for text in texts:
        counts.update({line.strip() for line in text.splitlines() if line.strip()})
    repeated = {line for line, n in counts.items() if len(texts) >= 3 and n >= 0.6 * len(texts)}
    pages = []
    for number, text in enumerate(texts, start=1):
        lines = [line for line in text.splitlines() if line.strip() not in repeated]
        pages.append(Page(number, _paragraphs("\n".join(lines))))
    return pages


def _docx(data: bytes) -> list[Page]:
    try:
        import docx
    except ImportError:
        raise ParseError(MISSING_LIBRARY.format(kind="Word")) from None
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ParseError(f"We couldn't read this Word file ({exc}).") from None
    blocks = []
    for paragraph in document.paragraphs:
        text = _clean(paragraph.text)
        if not text:
            continue
        style = (paragraph.style.name if paragraph.style is not None else "") or ""
        match = re.match(r"Heading (\d)", style)
        level = min(int(match.group(1)), 3) if match else (1 if style == "Title" else 0)
        blocks.append(Block(text, level))
    for table in document.tables:
        for row in table.rows:
            cells = [_clean(cell.text) for cell in row.cells if _clean(cell.text)]
            if cells:
                blocks.append(Block(" · ".join(dict.fromkeys(cells))))  # merged cells repeat their text
    return [Page(None, blocks)]


def extract(data: bytes, kind: str) -> list[Page]:
    """Pages with blocks; raises ParseError when there is no readable text."""
    if kind == "pdf":
        pages = _pdf(data)
    elif kind == "docx":
        pages = _docx(data)
    elif kind == "markdown":
        pages = _markdown(decode(data))
    elif kind == "html":
        pages = _html(decode(data))
    elif kind == "text":
        pages = [Page(None, _paragraphs(decode(data)))]
    else:
        raise ParseError(UNSUPPORTED)
    if not any(block.text.strip() for page in pages for block in page.blocks if not block.heading_level):
        raise ParseError(NO_TEXT)
    return pages
