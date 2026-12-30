"""Document upload/extraction tool (PDF, DOCX, TXT, Markdown) and dynamic Sample Docs loader."""

from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.etree import ElementTree
from zipfile import ZipFile

from pypdf import PdfReader

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
SAMPLE_DOCS_DIR = ROOT_DIR / "Sample Docs"
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_SAMPLE_CHARS = 950_000

_SAMPLE_CACHE = {}
_SAMPLE_CACHE_LOCK = Lock()


def _extract_docx(raw, max_xml_bytes=10_000_000):
    with ZipFile(BytesIO(raw)) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > max_xml_bytes:
            raise ValueError("DOCX text is too large.")
        root = ElementTree.fromstring(archive.read(info))
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    return "\n".join(
        "".join(n.text or "" for n in paragraph.findall(".//w:t", namespace))
        for paragraph in root.findall(".//w:p", namespace)
    )


def extract_document(name, raw):
    """Extract normalized plain text from uploaded PDF, DOCX, TXT, or Markdown bytes."""
    suffix = Path(name).suffix.lower()
    if len(raw) > 5_000_000:
        raise ValueError("Each document must be under 5 MB.")
    if suffix == ".docx":
        text = _extract_docx(raw)
    elif suffix == ".pdf":
        reader = PdfReader(BytesIO(raw))
        if len(reader.pages) > 100:
            raise ValueError("PDFs must have 100 pages or fewer.")
        text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
    elif suffix in {".txt", ".md"}:
        text = raw.decode("utf-8-sig")
    else:
        raise ValueError("Supported formats: PDF, DOCX, TXT and Markdown.")
    if not text.strip() or len(text) > 1_000_000:
        raise ValueError("Document must contain readable text under 1 million characters.")
    return {"name": Path(name).name, "text": text}


def list_sample_documents(folder=SAMPLE_DOCS_DIR):
    """Dynamically scan Sample Docs/ for all supported files (no hardcoded filenames)."""
    if not folder.is_dir():
        return []
    items = []
    for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file() or path.name.startswith("."):
            continue
        suffix = path.suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            continue
        stat = path.stat()
        items.append(
            {
                "name": path.name,
                "ext": suffix.lstrip("."),
                "size_bytes": stat.st_size,
            }
        )
    return items


def load_sample_document(name, folder=SAMPLE_DOCS_DIR, max_chars=MAX_SAMPLE_CHARS):
    """Load and extract one file from Sample Docs/ safely on demand with caching."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Sample document name is required.")
    if "/" in name or "\\" in name or Path(name).name != name:
        raise ValueError("Invalid sample document name.")
    resolved_dir = folder.resolve()
    target = (resolved_dir / name).resolve()
    if target.parent != resolved_dir or not target.is_file():
        raise FileNotFoundError("Sample document not found.")
    suffix = target.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError("Supported formats: PDF, DOCX, TXT and Markdown.")

    stat = target.stat()
    cache_key = (target.name, stat.st_mtime_ns, stat.st_size, max_chars)
    with _SAMPLE_CACHE_LOCK:
        cached = _SAMPLE_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached)

    truncated = False
    pages_loaded = None
    total_pages = None
    if suffix == ".pdf":
        reader = PdfReader(str(target))
        total_pages = len(reader.pages)
        chunks = []
        char_total = 0
        pages_loaded = 0
        for page in reader.pages:
            page_text = page.extract_text() or ""
            addition = len(page_text) + (2 if chunks else 0)
            if chunks and char_total + addition > max_chars:
                truncated = True
                break
            if not chunks and len(page_text) > max_chars:
                chunks.append(page_text[:max_chars])
                char_total = max_chars
                pages_loaded = 1
                truncated = True
                break
            chunks.append(page_text)
            char_total += addition
            pages_loaded += 1
        text = "\n\n".join(chunks)
    elif suffix == ".docx":
        text = _extract_docx(target.read_bytes(), max_xml_bytes=25_000_000)
        if len(text) > max_chars:
            text = text[:max_chars]
            truncated = True
    else:
        text = target.read_text(encoding="utf-8-sig")
        if len(text) > max_chars:
            text = text[:max_chars]
            truncated = True

    if not text.strip():
        raise ValueError("Sample document contains no readable text.")

    payload = {
        "name": target.name,
        "text": text,
        "truncated": truncated,
        "pages_loaded": pages_loaded,
        "total_pages": total_pages,
    }
    with _SAMPLE_CACHE_LOCK:
        # Clear stale versions of the same filename if it was updated on disk.
        for key in [k for k in _SAMPLE_CACHE if k[0] == target.name and k != cache_key]:
            _SAMPLE_CACHE.pop(key, None)
        _SAMPLE_CACHE[cache_key] = payload
    return dict(payload)


def load_example_documents(folder=SAMPLE_DOCS_DIR):
    """Deprecated alias kept empty so startup never auto-attaches files to chats."""
    return []
