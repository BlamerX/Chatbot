"""Document upload/extraction tool (PDF, DOCX, TXT, Markdown) with unified Markdown output.

Every loaded document is normalized into unified Markdown (`format="markdown"`):
- When USE_DOCLING=true AND `docling` is installed, documents convert via Docling's
  `DocumentConverter.convert(...).document.export_to_markdown()`.
- Otherwise (default on Render Free ~512 MB RAM), lightweight zero-PyTorch extractors
  (`pypdf`, stdlib DOCX XML, TXT/MD) emit unified Markdown with `## Page N` markers.
"""

from io import BytesIO
import logging
import os
from pathlib import Path
from threading import Lock
from xml.etree import ElementTree
from zipfile import ZipFile

from pypdf import PdfReader

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
SAMPLE_DOCS_DIR = ROOT_DIR / "Sample Docs"
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_SAMPLE_CHARS = 950_000

_SAMPLE_CACHE = {}
_SAMPLE_CACHE_LOCK = Lock()
_DOCLING_CONVERTER = None
_DOCLING_LOCK = Lock()


def _use_docling() -> bool:
    return (os.getenv("USE_DOCLING") or "").strip().lower() in {"1", "true", "yes", "on"}


def _get_docling_converter():
    """Lazily import and cache Docling's DocumentConverter (keeps RAM untouched when disabled)."""
    global _DOCLING_CONVERTER
    with _DOCLING_LOCK:
        if _DOCLING_CONVERTER is not None:
            return _DOCLING_CONVERTER
        from docling.document_converter import DocumentConverter

        _DOCLING_CONVERTER = DocumentConverter()
        return _DOCLING_CONVERTER


def _convert_with_docling(name: str, *, raw: bytes | None = None, file_path: Path | None = None) -> str:
    """Convert a PDF/DOCX/MD/TXT document to unified Markdown using local Docling."""
    converter = _get_docling_converter()
    if file_path is not None:
        result = converter.convert(str(file_path))
    else:
        from docling.datamodel.base_models import DocumentStream

        assert raw is not None
        result = converter.convert(DocumentStream(name=Path(name).name, stream=BytesIO(raw)))
    return (result.document.export_to_markdown() or "").strip()


def _extract_docx_markdown(raw: bytes, max_xml_bytes: int = 10_000_000) -> str:
    """Extract DOCX paragraphs into clean unified Markdown preserving Word heading styles."""
    with ZipFile(BytesIO(raw)) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > max_xml_bytes:
            raise ValueError("DOCX text is too large.")
        root = ElementTree.fromstring(archive.read(info))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines = []
    for paragraph in root.findall(".//w:p", ns):
        text = "".join(n.text or "" for n in paragraph.findall(".//w:t", ns)).strip()
        if not text:
            continue
        pstyle = paragraph.find("./w:pPr/w:pStyle", ns)
        style_val = (pstyle.attrib.get(f"{{{ns['w']}}}val") if pstyle is not None else "") or ""
        if style_val.lower().startswith("heading"):
            digits = "".join(ch for ch in style_val if ch.isdigit())
            level = max(1, min(int(digits) if digits else 2, 4))
            lines.append(f"{'#' * level} {text}")
        elif style_val.lower() == "title":
            lines.append(f"# {text}")
        else:
            lines.append(text)
    return "\n\n".join(lines).strip()


def _format_pdf_pages_markdown(pages: list[str], title: str) -> str:
    parts = [f"# {Path(title).stem}"]
    for idx, page_text in enumerate(pages, start=1):
        cleaned = (page_text or "").strip()
        if cleaned:
            parts.append(f"## Page {idx}\n\n{cleaned}")
    return "\n\n".join(parts).strip()


def _ensure_markdown_header(name: str, text: str) -> str:
    stripped = (text or "").strip()
    if not stripped:
        return ""
    if stripped.startswith("#"):
        return stripped
    return f"# {Path(name).stem}\n\n{stripped}"


def extract_document(name, raw):
    """Extract unified Markdown from uploaded PDF, DOCX, TXT, or Markdown bytes."""
    suffix = Path(name).suffix.lower()
    if len(raw) > 5_000_000:
        raise ValueError("Each document must be under 5 MB.")
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError("Supported formats: PDF, DOCX, TXT and Markdown.")

    parser = "lightweight_markdown"
    text = ""
    if _use_docling() and suffix in {".pdf", ".docx"}:
        try:
            text = _convert_with_docling(name, raw=raw)
            parser = "docling_markdown"
        except ImportError:
            logger.warning("USE_DOCLING=true but `docling` is not installed; using lightweight parser")
        except Exception:
            logger.exception("Docling conversion failed for %s; falling back to lightweight parser", name)

    if not text:
        if suffix == ".docx":
            text = _ensure_markdown_header(name, _extract_docx_markdown(raw))
            parser = "docx_markdown"
        elif suffix == ".pdf":
            reader = PdfReader(BytesIO(raw))
            if len(reader.pages) > 100:
                raise ValueError("PDFs must have 100 pages or fewer.")
            pages = [page.extract_text() or "" for page in reader.pages]
            text = _format_pdf_pages_markdown(pages, name)
            parser = "pypdf_markdown"
        else:
            text = _ensure_markdown_header(name, raw.decode("utf-8-sig"))
            parser = "text_markdown"

    if not text.strip() or len(text) > 1_000_000:
        raise ValueError("Document must contain readable text under 1 million characters.")
    return {"name": Path(name).name, "text": text, "format": "markdown", "parser": parser}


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
    """Load and normalize one file from Sample Docs/ into unified Markdown with caching."""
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

    use_docling = _use_docling()
    stat = target.stat()
    cache_key = (target.name, stat.st_mtime_ns, stat.st_size, max_chars, use_docling)
    with _SAMPLE_CACHE_LOCK:
        cached = _SAMPLE_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached)

    truncated = False
    pages_loaded = None
    total_pages = None
    parser = "lightweight_markdown"
    text = ""

    if use_docling and suffix in {".pdf", ".docx"}:
        try:
            text = _convert_with_docling(target.name, file_path=target)
            if len(text) > max_chars:
                text = text[:max_chars]
                truncated = True
            parser = "docling_markdown"
        except ImportError:
            logger.warning("USE_DOCLING=true but `docling` is not installed; using lightweight parser")
        except Exception:
            logger.exception("Docling conversion failed for sample %s; falling back", target.name)

    if not text:
        if suffix == ".pdf":
            reader = PdfReader(str(target))
            total_pages = len(reader.pages)
            chunks = [f"# {target.stem}"]
            char_total = len(chunks[0])
            pages_loaded = 0
            for idx, page in enumerate(reader.pages, start=1):
                page_text = (page.extract_text() or "").strip()
                block = f"## Page {idx}\n\n{page_text}" if page_text else ""
                addition = len(block) + 2 if block else 0
                if pages_loaded and char_total + addition > max_chars:
                    truncated = True
                    break
                if not pages_loaded and block and char_total + addition > max_chars:
                    chunks.append(block[: max(0, max_chars - char_total - 2)])
                    char_total = max_chars
                    pages_loaded = 1
                    truncated = True
                    break
                if block:
                    chunks.append(block)
                    char_total += addition
                pages_loaded += 1
            text = "\n\n".join(chunks).strip()
            parser = "pypdf_markdown"
        elif suffix == ".docx":
            text = _ensure_markdown_header(
                target.name, _extract_docx_markdown(target.read_bytes(), max_xml_bytes=25_000_000)
            )
            if len(text) > max_chars:
                text = text[:max_chars]
                truncated = True
            parser = "docx_markdown"
        else:
            text = _ensure_markdown_header(target.name, target.read_text(encoding="utf-8-sig"))
            if len(text) > max_chars:
                text = text[:max_chars]
                truncated = True
            parser = "text_markdown"

    if not text.strip():
        raise ValueError("Sample document contains no readable text.")

    payload = {
        "name": target.name,
        "text": text,
        "format": "markdown",
        "parser": parser,
        "truncated": truncated,
        "pages_loaded": pages_loaded,
        "total_pages": total_pages,
    }
    with _SAMPLE_CACHE_LOCK:
        for key in [k for k in _SAMPLE_CACHE if k[0] == target.name and k != cache_key]:
            _SAMPLE_CACHE.pop(key, None)
        _SAMPLE_CACHE[cache_key] = payload
    return dict(payload)


def iter_file_pages(file_path: Path, *, max_block_chars: int = 8000):
    """Lazily yield `{"name", "text", "page", "format"}` dicts from disk without loading the whole file string.

    - PDF  : yields one page at a time via pypdf.
    - DOCX : streams `word/document.xml` paragraphs in bounded blocks via ElementTree.iterparse.
    - TXT/MD: streams UTF-8 lines in bounded blocks without calling `read_text()`.
    """
    target = Path(file_path)
    if not target.is_file():
        raise FileNotFoundError(f"File not found: {target.name}")
    suffix = target.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError("Supported formats: PDF, DOCX, TXT and Markdown.")

    if suffix == ".pdf":
        reader = PdfReader(str(target))
        for idx, page in enumerate(reader.pages, start=1):
            cleaned = (page.extract_text() or "").strip()
            if cleaned:
                yield {"name": target.name, "text": f"## Page {idx}\n\n{cleaned}", "page": idx, "format": "markdown"}
        return

    if suffix == ".docx":
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        buf: list[str] = []
        buf_len = 0
        block_idx = 1
        with ZipFile(target) as archive:
            with archive.open("word/document.xml") as stream:
                for _, elem in ElementTree.iterparse(stream, events=("end",)):
                    if elem.tag != f"{ns}p":
                        continue
                    text = "".join(n.text or "" for n in elem.findall(f".//{ns}t")).strip()
                    pstyle = elem.find(f"./{ns}pPr/{ns}pStyle")
                    style_val = (pstyle.attrib.get(f"{ns}val") if pstyle is not None else "") or ""
                    elem.clear()
                    if not text:
                        continue
                    if style_val.lower().startswith("heading"):
                        digits = "".join(ch for ch in style_val if ch.isdigit())
                        level = max(1, min(int(digits) if digits else 2, 4))
                        line = f"{'#' * level} {text}"
                    elif style_val.lower() == "title":
                        line = f"# {text}"
                    else:
                        line = text
                    buf.append(line)
                    buf_len += len(line) + 2
                    if buf_len >= max_block_chars:
                        yield {"name": target.name, "text": "\n\n".join(buf), "page": block_idx, "format": "markdown"}
                        buf.clear()
                        buf_len = 0
                        block_idx += 1
        if buf:
            yield {"name": target.name, "text": "\n\n".join(buf), "page": block_idx, "format": "markdown"}
        return

    buf = []
    buf_len = 0
    block_idx = 1
    with target.open("r", encoding="utf-8-sig", errors="replace") as fh:
        for line in fh:
            buf.append(line.rstrip("\r\n"))
            buf_len += len(line)
            if buf_len >= max_block_chars:
                chunk = "\n".join(buf).strip()
                if chunk:
                    yield {"name": target.name, "text": chunk, "page": block_idx, "format": "markdown"}
                    block_idx += 1
                buf.clear()
                buf_len = 0
    if buf:
        chunk = "\n".join(buf).strip()
        if chunk:
            yield {"name": target.name, "text": chunk, "page": block_idx, "format": "markdown"}


def load_example_documents(folder=SAMPLE_DOCS_DIR):
    """Deprecated alias kept empty so startup never auto-attaches files to chats."""
    return []
