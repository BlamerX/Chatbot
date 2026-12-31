"""QueryLab FastAPI entrypoint — serves frontend/ and wires backend/ API routes."""

from dataclasses import asdict
import json
import io
import zipfile
import logging
import os
import secrets
import re
from uuid import uuid4
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import UploadFile

from backend import jobs
from backend.checkpointer import (
    CHECKPOINTER_BACKEND,
    inspect_thread_history,
    inspect_thread_state,
)
from backend.embeddings import get_embedding_config
from backend.hybrid_search import (
    clear_vector_collection,
    get_component_health,
    get_hybrid_status,
    index_documents_to_vector_store,
    run_hybrid_query,
)
from backend.llm_apis import MODEL_REGISTRY, get_available_providers, get_cooldown_status, get_last_used_models
from backend.llm_apis.image_gen import image_provider_configured
from backend.rag_graph import rag_graph_app
from backend.reranking import get_reranker_config
from backend.retrieval import run_search
from backend.vector_store import get_vector_store_config
from backend.sidebar.blog_writer import app as blog_graph_app, stream_blog_writer
from backend.sidebar.blog_writer.graph import build_initial_state
from backend.sidebar.blog_writer.reducer import OUTPUT_DIR as BLOG_OUTPUT_DIR
from backend.sidebar.slide_deck import app as slide_deck_graph_app, stream_slide_deck
from backend.sidebar.slide_deck.graph import build_initial_state as build_slide_initial_state
from backend.sidebar.slide_deck.reducer import OUTPUT_DIR as DECK_OUTPUT_DIR
from backend.sidebar.quiz_studio import app as quiz_graph_app, stream_quiz_studio
from backend.sidebar.quiz_studio.graph import build_initial_state as build_quiz_initial_state
from backend.speech.voice import synthesize_speech_with_type, transcribe_audio
from backend.summarizer import generate_chat_title, summarize_chat_history
from backend.tools.documents import (
    extract_document,
    list_sample_documents,
    load_example_documents,
    load_sample_document,
)

ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(ROOT_DIR / ".env")
FRONTEND_DIR = ROOT_DIR / "frontend"
MAX_CONTENT_LENGTH = 55_000_000
logger = logging.getLogger("querylab")

app = FastAPI(title="QueryLab", description="Hybrid Search RAG API")
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.post("/api/mermaid/repair")
async def repair_mermaid_endpoint(request: Request):
    from backend.tools.visuals import MermaidRepairRequest, repair_mermaid
    from pydantic import ValidationError

    try:
        payload = MermaidRepairRequest.model_validate(await request.json())
    except (ValidationError, ValueError):
        return JSONResponse({"error": "Invalid Mermaid repair input."}, status_code=400)
    job_id = "mermaid-" + uuid4().hex
    session = request.state.session
    if not jobs.start(session, job_id, job_id):
        return JSONResponse({"error": "Workers busy. Diagram repair unavailable."}, status_code=429)
    try:
        repaired = await run_in_threadpool(repair_mermaid, payload)
        return {"diagram_code": repaired.diagram_code}
    except Exception:
        logger.warning("Mermaid repair failed", exc_info=True)
        return JSONResponse({"error": "Diagram correction failed."}, status_code=422)
    finally:
        jobs.finish(session, job_id)


@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_CONTENT_LENGTH:
                return JSONResponse({"error": "Request payload is too large."}, status_code=413)
        except ValueError:
            pass
    session = request.cookies.get('querylab_session', '')
    fresh = request.url.path == '/' or not re.fullmatch(r'[a-f0-9]{64}', session)
    request.state.session = secrets.token_hex(32) if fresh else session
    response = await call_next(request)
    if fresh:
        response.set_cookie('querylab_session', request.state.session, httponly=True, samesite='lax', secure=request.url.scheme == 'https')
    if request.url.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


async def _read_json(request: Request):
    """Parse JSON body silently, returning None on empty or invalid JSON (matches Flask)."""
    try:
        return await request.json()
    except Exception:
        return None


@app.get("/")
async def home():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/api/models")
async def list_models():
    """Return the centralized model/provider registry with non-secret live status."""
    has_image_provider = image_provider_configured()
    has_tavily = bool(os.getenv("TAVILY_API_KEY", "").strip())
    emb_cfg = get_embedding_config()
    qd_cfg = get_vector_store_config()
    rr_cfg = get_reranker_config()

    last_used_map = get_last_used_models()
    comp_health = get_component_health()
    cooldowns = get_cooldown_status()
    latest_llm = max(
        (
            {**info, "role": role_name}
            for role_name, info in last_used_map.items()
            if isinstance(info, dict) and info.get("model")
        ),
        key=lambda item: float(item.get("timestamp") or 0.0),
        default=None,
    )

    def _status(key: str) -> tuple[bool, str, list[dict[str, object]] | None]:
        if key in ("text_gen", "blog_writer", "router", "research"):
            chain = get_available_providers(key)
            if not chain:
                return False, "Needs key", []
            extra = len(chain) - 1
            active_item = (latest_llm if key == "text_gen" and latest_llm else last_used_map.get(key)) or chain[0]
            label = f"{active_item['provider']}" + (f" (+{extra} fallback)" if extra else "")
            return True, label, chain
        if key == "image_gen":
            return has_image_provider, ("Cloudflare configured" if has_image_provider else "Optional"), None
        if key == "web_search":
            return True, ("Tavily + Keenable" if has_tavily else "Keenable (keyless)"), None
        if key == "vector_store":
            cnt = qd_cfg.get("chunk_count", 0)
            return qd_cfg["configured"], f"{qd_cfg['collection']} ({cnt} chunks)", None
        if key == "reranking":
            label = " -> ".join(rr_cfg["chain"])
            return rr_cfg["configured"], label, None
        if key == "embeddings":
            return emb_cfg["configured"], (f"{emb_cfg['provider']} active" if emb_cfg["configured"] else f"Needs {emb_cfg['provider'].upper()} key"), None
        if key in ("stt", "tts"):
            return True, "Local", None
        return False, "Planned", None

    out = {}
    for key, cfg in MODEL_REGISTRY.items():
        row = asdict(cfg)
        configured, status_label, chain = _status(key)
        row["configured"] = configured
        row["status_label"] = status_label
        if chain is not None:
            last_used = latest_llm if (key == "text_gen" and latest_llm) else last_used_map.get(key)
            if last_used:
                row["provider"] = last_used["provider"]
                row["name"] = last_used["model"]
                row["last_used"] = last_used
            elif chain:
                row["provider"] = chain[0]["provider"]
                row["name"] = chain[0]["model"]
            row["fallback_chain"] = chain
        elif key == "embeddings":
            row["provider"] = emb_cfg["provider"]
            row["name"] = emb_cfg["model"]
        elif key == "reranking":
            top = rr_cfg["chain"][0] if rr_cfg.get("chain") else "rrf_passthrough"
            row["name"] = (
                rr_cfg["cohere_model"]
                if top == "cohere"
                else (rr_cfg["jina_model"] if top == "jina" else "rrf_passthrough")
            )
        # Honest 4-state health indicator: ok | degraded | error | configured | unconfigured
        if not configured:
            row["health"] = "unconfigured"
            row["health_detail"] = "API key or local setup missing."
        elif key in ("text_gen", "blog_writer", "router", "research"):
            active_prov = row.get("provider")
            if active_prov and cooldowns.get(active_prov):
                row["health"] = "degraded"
                row["health_detail"] = f"{active_prov} in cooldown ({cooldowns[active_prov]}s); switching to fallback."
            elif row.get("last_used"):
                row["health"] = "ok"
                row["health_detail"] = f"Verified on last call via {row['provider']}/{row['name']}."
            else:
                row["health"] = "configured"
                row["health_detail"] = "Key configured — not yet probed in this server session."
        elif key in comp_health:
            row["health"] = comp_health[key]["state"]
            row["health_detail"] = comp_health[key]["detail"]
        else:
            row["health"] = "configured"
            row["health_detail"] = "Configured — not yet called in this server session."
        out[key] = row
    return {"models": out}


@app.get("/api/examples")
async def examples():
    docs = await run_in_threadpool(load_example_documents)
    return {"documents": docs}


@app.get("/api/samples")
async def samples():
    docs = await run_in_threadpool(list_sample_documents)
    return {"documents": docs}


@app.post("/api/samples/load")
async def load_sample(request: Request):
    data = await _read_json(request)
    name = data.get("name") if isinstance(data, dict) else None
    try:
        doc = await run_in_threadpool(load_sample_document, name)
        return {"document": doc}
    except FileNotFoundError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception:
        logger.exception("Sample document load failed")
        return JSONResponse({"error": "Unable to read sample document."}, status_code=400)


@app.get("/api/blogs")
async def list_blogs(request: Request):
    """List saved Markdown blogs generated by the Blog Writer agent (newest first)."""
    directory = BLOG_OUTPUT_DIR / jobs.owner_key(request.state.session)
    if not directory.is_dir():
        return {"blogs": []}
    files = sorted(
        (p for p in directory.glob("*.md") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    items = []
    for p in files[:50]:
        try:
            first = p.read_text(encoding="utf-8", errors="replace").splitlines()
            title = next((l[2:].strip() for l in first if l.startswith("# ")), p.stem)
        except Exception:
            title = p.stem
        items.append({"filename": p.name, "title": title, "size_bytes": p.stat().st_size})
    return {"blogs": items}


@app.get("/api/blogs/{filename}")
async def get_blog(filename: str, request: Request):
    """Fetch a single saved Markdown blog safely from generated_blogs/."""
    if "/" in filename or "\\" in filename or Path(filename).name != filename or not filename.endswith(".md"):
        return JSONResponse({"error": "Invalid blog filename."}, status_code=400)
    resolved_dir = (BLOG_OUTPUT_DIR / jobs.owner_key(request.state.session)).resolve()
    target = (resolved_dir / filename).resolve()
    if target.parent != resolved_dir or not target.is_file():
        return JSONResponse({"error": "Blog not found."}, status_code=404)
    return {"filename": target.name, "content": target.read_text(encoding="utf-8", errors="replace")}


@app.post("/api/blogs/export")
async def export_blog(request: Request):
    data = await _read_json(request)
    if not isinstance(data, dict):
        return JSONResponse({"error": "Invalid export request."}, status_code=400)
    content = data.get("content")
    title = data.get("title")
    if not isinstance(content, str) or not content.strip() or len(content) > 1_000_000:
        return JSONResponse({"error": "Invalid blog content."}, status_code=400)
    slug = re.sub(r"[^a-z0-9_-]+", "_", str(title or "blog").lower()).strip("_")[:100] or "blog"
    image_names = list(dict.fromkeys(re.findall(r"!\[[^\]]*\]\(images/([a-f0-9]{20}\.(?:jpg|svg))\)", content)))
    if len(image_names) > 10:
        return JSONResponse({"error": "Too many images in export."}, status_code=400)
    directory = (BLOG_OUTPUT_DIR / jobs.owner_key(request.state.session) / "images").resolve()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr(f"{slug}.md", content)
        for name in image_names:
            target = (directory / name).resolve()
            if target.parent != directory or not target.is_file():
                return JSONResponse({"error": "A linked image is no longer available in this session."}, status_code=404)
            package.write(target, f"images/{name}")
    return Response(
        archive.getvalue(), media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{slug}.zip"'},
    )


@app.get("/api/blog-images/{filename}")
async def get_blog_image(filename: str, request: Request):
    if not re.fullmatch(r"[a-f0-9]{20}\.(?:jpg|svg)", filename):
        return JSONResponse({"error": "Image not found."}, status_code=404)
    directory = (BLOG_OUTPUT_DIR / jobs.owner_key(request.state.session) / "images").resolve()
    target = (directory / filename).resolve()
    if target.parent != directory or not target.is_file():
        return JSONResponse({"error": "Image not found."}, status_code=404)
    if filename.endswith(".svg"):
        return FileResponse(
            target,
            media_type="image/svg+xml",
            headers={
                "Content-Security-Policy": "sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )
    return FileResponse(target, media_type="image/jpeg")


@app.get("/api/deck-images/{filename}")
async def get_deck_image(filename: str, request: Request):
    if not re.fullmatch(r"[a-f0-9]{20}\.(?:jpg|svg)", filename):
        return JSONResponse({"error": "Image not found."}, status_code=404)
    directory = (DECK_OUTPUT_DIR / jobs.owner_key(request.state.session) / "images").resolve()
    target = (directory / filename).resolve()
    if target.parent != directory or not target.is_file():
        return JSONResponse({"error": "Image not found."}, status_code=404)
    if filename.endswith(".svg"):
        return FileResponse(
            target,
            media_type="image/svg+xml",
            headers={
                "Content-Security-Policy": "sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )
    return FileResponse(target, media_type="image/jpeg")


@app.post("/api/decks/export")
async def export_deck(request: Request):
    import base64

    data = await _read_json(request)
    if not isinstance(data, dict):
        return JSONResponse({"error": "Invalid export request."}, status_code=400)
    fmt = str(data.get("format") or "html").strip().lower()
    if fmt not in ("html", "md", "zip"):
        return JSONResponse({"error": "Invalid export format. Use 'html', 'md', or 'zip'."}, status_code=400)
    title = data.get("title")
    slug = re.sub(r"[^a-z0-9_-]+", "_", str(title or "slide_deck").lower()).strip("_")[:100] or "slide_deck"
    deck_md = data.get("deck_md")
    deck_html = data.get("deck_html")
    session_dir = (DECK_OUTPUT_DIR / jobs.owner_key(request.state.session)).resolve()
    images_dir = (session_dir / "images").resolve()

    if not isinstance(deck_md, str) or not deck_md.strip():
        md_file = (session_dir / "deck.md").resolve()
        if md_file.parent == session_dir and md_file.is_file():
            deck_md = md_file.read_text(encoding="utf-8", errors="replace")
    if not isinstance(deck_html, str) or not deck_html.strip():
        html_file = (session_dir / "deck.html").resolve()
        if html_file.parent == session_dir and html_file.is_file():
            deck_html = html_file.read_text(encoding="utf-8", errors="replace")

    if fmt == "md":
        if not isinstance(deck_md, str) or not deck_md.strip() or len(deck_md) > 1_000_000:
            return JSONResponse({"error": "Invalid deck Markdown content."}, status_code=400)
        return Response(
            deck_md.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{slug}.md"'},
        )

    if fmt == "html":
        if not isinstance(deck_html, str) or not deck_html.strip() or len(deck_html) > 2_000_000:
            return JSONResponse({"error": "Invalid deck HTML content."}, status_code=400)
        image_names = list(dict.fromkeys(re.findall(r'src="images/([a-f0-9]{20}\.(?:jpg|svg))"', deck_html)))
        if len(image_names) > 12:
            return JSONResponse({"error": "Too many images in export."}, status_code=400)
        inlined_html = deck_html
        for name in image_names:
            target = (images_dir / name).resolve()
            if target.parent != images_dir or not target.is_file():
                continue
            mime = "image/svg+xml" if name.endswith(".svg") else "image/jpeg"
            encoded = base64.b64encode(target.read_bytes()).decode("ascii")
            inlined_html = inlined_html.replace(f'src="images/{name}"', f'src="data:{mime};base64,{encoded}"')
        return Response(
            inlined_html.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{slug}.html"'},
        )

    # ZIP bundle: deck.html + deck.md + images/*
    if not isinstance(deck_md, str) or not deck_md.strip() or len(deck_md) > 1_000_000:
        return JSONResponse({"error": "Invalid deck Markdown content."}, status_code=400)
    if not isinstance(deck_html, str) or not deck_html.strip() or len(deck_html) > 2_000_000:
        return JSONResponse({"error": "Invalid deck HTML content."}, status_code=400)
    image_names = list(
        dict.fromkeys(
            re.findall(r"!\[[^\]]*\]\(images/([a-f0-9]{20}\.(?:jpg|svg))\)", deck_md)
            + re.findall(r'src="images/([a-f0-9]{20}\.(?:jpg|svg))"', deck_html)
        )
    )
    if len(image_names) > 12:
        return JSONResponse({"error": "Too many images in export."}, status_code=400)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr("deck.md", deck_md)
        package.writestr("deck.html", deck_html)
        for name in image_names:
            target = (images_dir / name).resolve()
            if target.parent != images_dir or not target.is_file():
                return JSONResponse({"error": "A linked deck visual is no longer available in this session."}, status_code=404)
            package.write(target, f"images/{name}")
    return Response(
        archive.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{slug}.zip"'},
    )


@app.post("/api/extract")
async def extract(request: Request):
    form = await request.form()
    files = [item for item in form.getlist("files") if isinstance(item, UploadFile)]
    if not 1 <= len(files) <= 10:
        return JSONResponse({"error": "Choose up to 10 files."}, status_code=400)
    try:
        raw_items = []
        for file in files:
            raw_items.append((file.filename or "", await file.read(5_000_001)))
        documents = await run_in_threadpool(
            lambda: [extract_document(name, raw) for name, raw in raw_items]
        )
        return {"documents": documents}
    except Exception as exc:
        message = (
            f"Unable to read document: {exc}"
            if isinstance(exc, ValueError)
            else "Unable to read document."
        )
        return JSONResponse({"error": message}, status_code=400)


def _validate_blog_input(data):
    if isinstance(data, dict) and data.get("task") == "blog":
        try:
            build_initial_state(data.get("query"), blog_options=data.get("blog_options"), documents=data.get("documents"))
        except (ValueError, TypeError):
            return JSONResponse({"error": "Invalid blog topic, options or selected document."}, status_code=400)
    if isinstance(data, dict) and data.get("task") == "slides":
        try:
            build_slide_initial_state(data.get("query"), slide_options=data.get("slide_options"), documents=data.get("documents"))
        except (ValueError, TypeError):
            return JSONResponse({"error": "Invalid slide deck topic, options or selected document."}, status_code=400)
    if isinstance(data, dict) and data.get("task") == "quiz":
        try:
            build_quiz_initial_state(data.get("query"), quiz_options=data.get("quiz_options"), documents=data.get("documents"))
        except (ValueError, TypeError):
            return JSONResponse({"error": "Invalid quiz topic, options or selected document."}, status_code=400)
    return None


def _begin_job(request, data):
    if not isinstance(data, dict):
        return None
    task = data.get("task")
    graph = "blog" if task == "blog" else ("slides" if task == "slides" else ("quiz" if task == "quiz" else "rag"))
    thread_id = f"{graph}-{uuid4().hex}"
    job_id = data.get("job_id") or uuid4().hex
    if not isinstance(job_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", job_id):
        return None
    session = request.state.session
    if not jobs.start(session, job_id, thread_id):
        return None
    try:
        jobs.claim(session, thread_id, graph)
    except Exception:
        jobs.finish(session, job_id)
        raise
    data["thread_id"] = thread_id
    return session, job_id

@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, request: Request):
    if not jobs.cancel(request.state.session, job_id):
        return JSONResponse({"error": "Active job not found."}, status_code=404)
    return {"status": "stopping"}

def _run_search_job(data, job):
    try:
        return run_search(data)
    except jobs.JobCancelled:
        return {"error": "Generation stopped."}, 409
    finally:
        jobs.finish(*job)

@app.get("/api/rag/status")
async def rag_status():
    """Return live non-secret configuration status for SQLite vectors, embeddings, and reranking."""
    return get_hybrid_status()


@app.post("/api/rag/index")
async def rag_index(request: Request):
    """Chunk, embed (locked provider), and upsert documents into local SQLite vector store."""
    data = await _read_json(request)
    docs = data.get("documents") if isinstance(data, dict) else None
    if not isinstance(docs, list) or not docs:
        return JSONResponse({"error": "Provide a non-empty 'documents' list."}, status_code=400)
    collection = data.get("collection") if isinstance(data.get("collection"), str) else None
    try:
        return await run_in_threadpool(index_documents_to_vector_store, docs, collection=collection)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    except Exception as exc:
        logger.exception("Hybrid index failed")
        return JSONResponse({"error": f"Indexing failed: {exc}"}, status_code=502)


@app.post("/api/rag/clear")
async def rag_clear(request: Request):
    """Clear a local SQLite vector collection to allow switching embedding providers cleanly."""
    data = await _read_json(request)
    collection = data.get("collection") if isinstance(data, dict) and isinstance(data.get("collection"), str) else None
    return await run_in_threadpool(clear_vector_collection, collection)


@app.post("/api/rag/query")
async def rag_query(request: Request):
    """Run Render-safe Hybrid Search: BM25 + SQLite dense -> RRF (c=60) -> Cohere/Jina rerank."""
    data = await _read_json(request)
    query = data.get("query") if isinstance(data, dict) else None
    if not isinstance(query, str) or not query.strip():
        return JSONResponse({"error": "Provide a non-empty 'query' string."}, status_code=400)
    docs = data.get("documents") if isinstance(data.get("documents"), list) else []
    web_results = data.get("web_results") if isinstance(data.get("web_results"), list) else None
    collection = data.get("collection") if isinstance(data.get("collection"), str) else None
    try:
        return await run_in_threadpool(
            run_hybrid_query,
            query.strip(),
            docs,
            web_results=web_results,
            top_k_sources=int(data.get("top_k_sources") or 10),
            top_k_llm=int(data.get("top_k_llm") or 6),
            collection=collection,
        )
    except Exception as exc:
        logger.exception("Hybrid query failed")
        return JSONResponse({"error": f"Hybrid query failed: {exc}"}, status_code=502)


@app.post("/api/chat/summarize")
async def chat_summarize(request: Request):
    """Summarize conversation history via the global summarizer (supports force or auto-threshold)."""
    data = await _read_json(request)
    if not isinstance(data, dict):
        return JSONResponse({"error": "Expected a JSON object."}, status_code=400)
    turns = data.get("turns") if isinstance(data.get("turns"), list) else []
    prior = str(data.get("prior_summary") or "")
    force = data.get("force") is True
    return await run_in_threadpool(summarize_chat_history, turns, prior_summary=prior, force=force)


@app.post("/api/chat/title")
async def chat_title(request: Request):
    """Generate a concise 3–6 word sidebar title for a conversation via the fast router model."""
    data = await _read_json(request)
    if not isinstance(data, dict) or not isinstance(data.get("query"), str):
        return JSONResponse({"error": "Provide a 'query' string."}, status_code=400)
    return await run_in_threadpool(
        generate_chat_title, data["query"], str(data.get("answer") or "")
    )


@app.post("/api/search")
async def search(request: Request):
    data = await _read_json(request)
    if data is None:
        data = {}
    invalid = _validate_blog_input(data)
    if invalid is not None:
        return invalid
    job = _begin_job(request, data)
    if job is None:
        return JSONResponse({'error': 'Workers busy or invalid job. Try again.'}, status_code=429)
    payload, status = await run_in_threadpool(_run_search_job, data, job)
    return JSONResponse(payload, status_code=status)


@app.post("/api/search/stream")
async def search_stream(request: Request):
    data = await _read_json(request)
    if data is None:
        data = {}
    invalid = _validate_blog_input(data)
    if invalid is not None:
        return invalid

    # True node-by-node NDJSON streaming for the CampusX LangGraph Blog Writer
    if isinstance(data, dict) and data.get("task") == "blog":
        query = data.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 1000:
            return JSONResponse(
                {"error": "Enter a question of up to 1,000 characters."}, status_code=400
            )
        blog_options = data.get("blog_options") if isinstance(data.get("blog_options"), dict) else {}
        blog_docs = data.get("documents") if isinstance(data.get("documents"), list) else []
        source_mode = "document" if blog_options.get("source_mode") == "document" else "web"
        raw_tid = data.get("thread_id")

        job = _begin_job(request, data)
        if job is None:
            return JSONResponse({'error': 'Workers busy. Try again.'}, status_code=429)
        thread_id = data['thread_id']

        import asyncio
        import math
        import threading
        import time

        async def blog_events():
            started = time.perf_counter()
            loop = asyncio.get_running_loop()
            event_q: asyncio.Queue = asyncio.Queue()

            def _run():
                try:
                    for node_name, upd in stream_blog_writer(
                        query,
                        blog_options=blog_options,
                        documents=blog_docs,
                        thread_id=thread_id,
                    ):
                        loop.call_soon_threadsafe(event_q.put_nowait, ("node", node_name, upd))
                    loop.call_soon_threadsafe(event_q.put_nowait, ("end", None, None))
                except jobs.JobCancelled as exc:
                    loop.call_soon_threadsafe(event_q.put_nowait, ("error", None, exc))
                except Exception as exc:
                    logger.exception("Blog writer stream failed")
                    loop.call_soon_threadsafe(event_q.put_nowait, ("error", None, exc))
                finally:
                    jobs.finish(*job)

            worker_thread = threading.Thread(target=_run, daemon=True)
            worker_thread.start()

            state_acc: dict = {
                "mode": "document" if source_mode == "document" else "",
                "needs_research": False,
                "queries": [],
                "evidence": [],
                "plan": None,
                "sections_done": 0,
                "image_specs": [],
                "final": "",
                "merged_md": "",
            }
            total_tasks = 0

            def _progress(node: str, message: str):
                return json.dumps({"type": "progress", "node": node, "message": message}, ensure_ascii=False) + "\n"

            yield _progress(
                "start",
                "Extracting key passages from selected document (web search disabled)…"
                if source_mode == "document"
                else "Routing blog topic (live web search ready)…",
            )

            while True:
                try:
                    kind, node_name, payload_obj = await asyncio.wait_for(event_q.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    elapsed = int(time.perf_counter() - started)
                    yield _progress("heartbeat", f"Waiting on LLM model response… ({elapsed}s elapsed)")
                    continue

                if kind == "error":
                    yield json.dumps({"type": "error", "error": f"Blog writer unavailable: {payload_obj}"}, ensure_ascii=False) + "\n"
                    return
                if kind == "end":
                    break

                upd = payload_obj if isinstance(payload_obj, dict) else {}
                if node_name == "router":
                    state_acc["mode"] = upd.get("mode") or "closed_book"
                    state_acc["needs_research"] = bool(upd.get("needs_research"))
                    state_acc["queries"] = upd.get("queries") or []
                    if upd.get("evidence"):
                        state_acc["evidence"] = upd["evidence"]
                    if state_acc["mode"] == "document":
                        yield _progress("router", f"Mode: document · extracted {len(state_acc['evidence'])} passages (web search disabled) · planning blog…")
                    elif state_acc["needs_research"]:
                        qcount = len(state_acc["queries"])
                        yield _progress("router", f"Mode: {state_acc['mode']} · searching the web ({qcount} queries)…")
                    else:
                        yield _progress("router", f"Mode: {state_acc['mode']} (evergreen) · planning blog outline…")
                elif node_name == "research":
                    ev = upd.get("evidence") or []
                    state_acc["evidence"] = ev
                    yield _progress("research", f"Gathered {len(ev)} evidence sources · planning blog outline…")
                elif node_name == "orchestrator":
                    plan = upd.get("plan")
                    state_acc["plan"] = plan
                    if plan is not None:
                        total_tasks = len(getattr(plan, "tasks", None) or [])
                        title = getattr(plan, "blog_title", "") or query.strip()
                        yield _progress("orchestrator", f"Planned '{title}' ({total_tasks} sections) · writing sections…")
                    else:
                        yield _progress("orchestrator", "Outline ready · writing sections…")
                elif node_name == "worker":
                    secs = upd.get("sections") or []
                    state_acc["sections_done"] += len(secs)
                    label = f"Wrote section {state_acc['sections_done']}" + (f" / {total_tasks}" if total_tasks else "")
                    if state_acc["sections_done"] >= total_tasks and total_tasks:
                        label += " · merging & planning images…"
                    else:
                        label += " · writing remaining sections…"
                    yield _progress("worker", label)
                elif node_name == "merge_content":
                    yield _progress("merge_content", "Merged article sections · planning visuals…")
                elif node_name == "decide_images":
                    specs = upd.get("image_specs") or []
                    state_acc["image_specs"] = specs
                    yield _progress("decide_images", f"Planned {len(specs)} visuals · generating and placing them…" if specs else "No visuals required for this article.")
                elif node_name == "generate_and_place_images":
                    yield _progress("generate_and_place_images", "Visual processing complete · saved Markdown.")
                elif node_name == "reducer":
                    if upd.get("image_specs") is not None:
                        state_acc["image_specs"] = upd.get("image_specs") or []
                    if upd.get("final"):
                        state_acc["final"] = upd["final"]
                    if upd.get("merged_md"):
                        state_acc["merged_md"] = upd["merged_md"]
                    yield _progress("reducer", "Finalizing blog post and saving Markdown…")

            answer = state_acc["final"] or state_acc["merged_md"] or "No blog content generated."
            results = []
            for idx, item in enumerate(state_acc["evidence"] or [], start=1):
                d = item.model_dump() if hasattr(item, "model_dump") else (item if isinstance(item, dict) else {})
                url = d.get("url") or ""
                if not url:
                    continue
                results.append(
                    {
                        "id": idx,
                        "text": d.get("snippet") or d.get("title") or url,
                        "source": d.get("title") or url,
                        "url": url,
                        "provider": d.get("source") or "Web",
                        "score": 0.0,
                    }
                )
            plan = state_acc["plan"]
            plan_dict = plan.model_dump() if hasattr(plan, "model_dump") else (plan if isinstance(plan, dict) else {})
            mode = state_acc["mode"] or "closed_book"
            blog_last = get_last_used_models().get("blog_writer")
            model_used = (
                {"role": "blog_writer", "provider": blog_last["provider"], "model": blog_last["model"]}
                if blog_last
                else None
            )
            meta = {
                "thread_id": thread_id,
                "checkpointer": CHECKPOINTER_BACKEND,
                "model_used": model_used,
                "results": results,
                "usage": {
                    "input_tokens": math.ceil(len(query) / 4),
                    "output_tokens": math.ceil(len(answer) / 4),
                    "estimated": True,
                },
                "task": "blog",
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "web_status": (
                    f"Blog mode: {mode} · {len(results)} evidence sources"
                    if state_acc["needs_research"]
                    else f"Blog mode: {mode} (no web research needed)"
                ),
                "wiki_status": "",
                "arxiv_status": "",
                "blog_meta": {
                    "title": plan_dict.get("blog_title"),
                    "blog_kind": plan_dict.get("blog_kind"),
                    "audience": plan_dict.get("audience"),
                    "tone": plan_dict.get("tone"),
                    "mode": mode,
                    "needs_research": state_acc["needs_research"],
                    "tasks_count": len(plan_dict.get("tasks") or []),
                    "tasks": plan_dict.get("tasks") or [],
                    "images_planned": len(state_acc["image_specs"] or []),
                },
            }
            yield json.dumps({"type": "metadata", "data": meta}) + "\n"
            for offset in range(0, len(answer), 24):
                yield json.dumps({"type": "text", "text": answer[offset : offset + 24]}, ensure_ascii=False) + "\n"
            yield json.dumps({"type": "done"}) + "\n"

        return StreamingResponse(
            blog_events(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # True node-by-node NDJSON streaming for Slide Deck Studio
    if isinstance(data, dict) and data.get("task") == "slides":
        query = data.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 1000:
            return JSONResponse(
                {"error": "Enter a question of up to 1,000 characters."}, status_code=400
            )
        slide_options = data.get("slide_options") if isinstance(data.get("slide_options"), dict) else {}
        slide_docs = data.get("documents") if isinstance(data.get("documents"), list) else []
        source_mode = "document" if slide_options.get("source_mode") == "document" else "web"

        job = _begin_job(request, data)
        if job is None:
            return JSONResponse({"error": "Workers busy. Try again."}, status_code=429)
        thread_id = data["thread_id"]

        import asyncio
        import math
        import threading
        import time

        async def slide_events():
            started = time.perf_counter()
            loop = asyncio.get_running_loop()
            event_q: asyncio.Queue = asyncio.Queue()

            def _run():
                try:
                    for node_name, upd in stream_slide_deck(
                        query,
                        slide_options=slide_options,
                        documents=slide_docs,
                        thread_id=thread_id,
                    ):
                        loop.call_soon_threadsafe(event_q.put_nowait, ("node", node_name, upd))
                    loop.call_soon_threadsafe(event_q.put_nowait, ("end", None, None))
                except jobs.JobCancelled as exc:
                    loop.call_soon_threadsafe(event_q.put_nowait, ("error", None, exc))
                except Exception as exc:
                    logger.exception("Slide deck stream failed")
                    loop.call_soon_threadsafe(event_q.put_nowait, ("error", None, exc))
                finally:
                    jobs.finish(*job)

            worker_thread = threading.Thread(target=_run, daemon=True)
            worker_thread.start()

            state_acc: dict = {
                "mode": "document" if source_mode == "document" else "",
                "needs_research": False,
                "queries": [],
                "evidence": [],
                "plan": None,
                "slides_done": 0,
                "assembled_slides": [],
                "image_specs": [],
                "deck_md": "",
                "deck_html": "",
                "deck_dir": "",
                "final": "",
            }
            total_slides = int(slide_options.get("slide_count") or 8)

            def _progress(node: str, message: str):
                return json.dumps({"type": "progress", "node": node, "message": message}, ensure_ascii=False) + "\n"

            yield _progress(
                "start",
                "Extracting key passages from selected document (web search disabled)…"
                if source_mode == "document"
                else "Routing slide deck topic (live web search ready)…",
            )

            while True:
                try:
                    kind, node_name, payload_obj = await asyncio.wait_for(event_q.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    elapsed = int(time.perf_counter() - started)
                    yield _progress("heartbeat", f"Waiting on LLM model response… ({elapsed}s elapsed)")
                    continue

                if kind == "error":
                    yield json.dumps({"type": "error", "error": f"Slide deck studio unavailable: {payload_obj}"}, ensure_ascii=False) + "\n"
                    return
                if kind == "end":
                    break

                upd = payload_obj if isinstance(payload_obj, dict) else {}
                if node_name == "router":
                    state_acc["mode"] = upd.get("mode") or "closed_book"
                    state_acc["needs_research"] = bool(upd.get("needs_research"))
                    state_acc["queries"] = upd.get("queries") or []
                    if upd.get("evidence"):
                        state_acc["evidence"] = upd["evidence"]
                    if state_acc["mode"] == "document":
                        yield _progress("router", f"Mode: document · extracted {len(state_acc['evidence'])} passages · planning slides…")
                    elif state_acc["needs_research"]:
                        qcount = len(state_acc["queries"])
                        yield _progress("router", f"Mode: {state_acc['mode']} · searching the web ({qcount} queries)…")
                    else:
                        yield _progress("router", f"Mode: {state_acc['mode']} (evergreen) · planning slide deck…")
                elif node_name == "research":
                    ev = upd.get("evidence") or []
                    state_acc["evidence"] = ev
                    yield _progress("research", f"Gathered {len(ev)} evidence sources · planning slide deck…")
                elif node_name == "orchestrator":
                    plan = upd.get("plan")
                    state_acc["plan"] = plan
                    if plan is not None:
                        total_slides = len(getattr(plan, "slides", None) or []) or total_slides
                        title = getattr(plan, "deck_title", "") or query.strip()
                        yield _progress("orchestrator", f"Planned '{title}' ({total_slides} slides) · drafting slides…")
                    else:
                        yield _progress("orchestrator", "Slide outline ready · drafting slides…")
                elif node_name == "worker":
                    items = upd.get("slides") or []
                    state_acc["slides_done"] += len(items)
                    label = f"Drafted slide {state_acc['slides_done']}" + (f" / {total_slides}" if total_slides else "")
                    if state_acc["slides_done"] >= total_slides and total_slides:
                        label += " · rendering visuals & HTML deck…"
                    else:
                        label += " · drafting remaining slides…"
                    yield _progress("worker", label)
                elif node_name == "assemble_and_persist_deck":
                    yield _progress("assemble_and_persist_deck", "Assembled slides, processed visuals and saved Markdown and HTML.")
                elif node_name == "reducer":
                    if upd.get("assembled_slides"):
                        state_acc["assembled_slides"] = upd["assembled_slides"]
                    if upd.get("image_specs") is not None:
                        state_acc["image_specs"] = upd.get("image_specs") or []
                    if upd.get("deck_md"):
                        state_acc["deck_md"] = upd["deck_md"]
                    if upd.get("deck_html"):
                        state_acc["deck_html"] = upd["deck_html"]
                    if upd.get("deck_dir"):
                        state_acc["deck_dir"] = upd["deck_dir"]
                    if upd.get("final"):
                        state_acc["final"] = upd["final"]
                    yield _progress("reducer", "Finalizing slide deck and saving deck.md + deck.html…")

            answer = state_acc["final"] or state_acc["deck_md"] or "No slide deck content generated."
            results = []
            for idx, item in enumerate(state_acc["evidence"] or [], start=1):
                d = item.model_dump() if hasattr(item, "model_dump") else (item if isinstance(item, dict) else {})
                url = d.get("url") or ""
                if not url:
                    continue
                results.append(
                    {
                        "id": idx,
                        "text": d.get("snippet") or d.get("title") or url,
                        "source": d.get("title") or url,
                        "url": url,
                        "provider": d.get("source") or "Web",
                        "score": 0.0,
                    }
                )
            plan = state_acc["plan"]
            plan_dict = plan.model_dump() if hasattr(plan, "model_dump") else (plan if isinstance(plan, dict) else {})
            mode = state_acc["mode"] or "closed_book"
            deck_last = get_last_used_models().get("blog_writer")
            model_used = (
                {"role": "blog_writer", "provider": deck_last["provider"], "model": deck_last["model"]}
                if deck_last
                else None
            )
            meta = {
                "thread_id": thread_id,
                "checkpointer": CHECKPOINTER_BACKEND,
                "model_used": model_used,
                "results": results,
                "usage": {
                    "input_tokens": math.ceil(len(query) / 4),
                    "output_tokens": math.ceil(len(answer) / 4),
                    "estimated": True,
                },
                "task": "slides",
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "web_status": (
                    f"Slide mode: {mode} · {len(results)} evidence sources"
                    if state_acc["needs_research"]
                    else f"Slide mode: {mode} (no web research needed)"
                ),
                "wiki_status": "",
                "arxiv_status": "",
                "slide_meta": {
                    "deck_title": plan_dict.get("deck_title") or query.strip(),
                    "subtitle": plan_dict.get("subtitle") or "",
                    "audience": plan_dict.get("audience") or slide_options.get("audience") or "",
                    "theme": slide_options.get("theme") or "warm_paper",
                    "mode": mode,
                    "needs_research": state_acc["needs_research"],
                    "slides_count": len(state_acc["assembled_slides"] or plan_dict.get("slides") or []),
                    "plan_slides": plan_dict.get("slides") or [],
                    "slides": state_acc["assembled_slides"] or [],
                    "deck_html": state_acc["deck_html"] or "",
                    "deck_dir": state_acc["deck_dir"] or "",
                    "images_planned": len(state_acc["image_specs"] or []),
                },
            }
            yield json.dumps({"type": "metadata", "data": meta}) + "\n"
            for offset in range(0, len(answer), 24):
                yield json.dumps({"type": "text", "text": answer[offset : offset + 24]}, ensure_ascii=False) + "\n"
            yield json.dumps({"type": "done"}) + "\n"

        return StreamingResponse(
            slide_events(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # True node-by-node NDJSON streaming for Game-Based Quiz Studio
    if isinstance(data, dict) and data.get("task") == "quiz":
        query = data.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 1000:
            return JSONResponse(
                {"error": "Enter a question of up to 1,000 characters."}, status_code=400
            )
        quiz_options = data.get("quiz_options") if isinstance(data.get("quiz_options"), dict) else {}
        quiz_docs = data.get("documents") if isinstance(data.get("documents"), list) else []
        source_mode = "document" if quiz_options.get("source_mode") == "document" else "web"

        job = _begin_job(request, data)
        if job is None:
            return JSONResponse({"error": "Workers busy. Try again."}, status_code=429)
        thread_id = data["thread_id"]

        import asyncio
        import math
        import threading
        import time

        async def quiz_events():
            started = time.perf_counter()
            loop = asyncio.get_running_loop()
            event_q: asyncio.Queue = asyncio.Queue()

            def _run():
                try:
                    for node_name, upd in stream_quiz_studio(
                        query,
                        quiz_options=quiz_options,
                        documents=quiz_docs,
                        thread_id=thread_id,
                    ):
                        loop.call_soon_threadsafe(event_q.put_nowait, ("node", node_name, upd))
                    loop.call_soon_threadsafe(event_q.put_nowait, ("end", None, None))
                except jobs.JobCancelled as exc:
                    loop.call_soon_threadsafe(event_q.put_nowait, ("error", None, exc))
                except Exception as exc:
                    logger.exception("Quiz studio stream failed")
                    loop.call_soon_threadsafe(event_q.put_nowait, ("error", None, exc))
                finally:
                    jobs.finish(*job)

            worker_thread = threading.Thread(target=_run, daemon=True)
            worker_thread.start()

            state_acc: dict = {
                "mode": source_mode,
                "evidence": [],
                "deck": None,
                "used_fallback": False,
                "markdown_summary": "",
                "final": "",
            }

            def _progress(node: str, message: str):
                return json.dumps({"type": "progress", "node": node, "message": message}, ensure_ascii=False) + "\n"

            yield _progress(
                "start",
                "Extracting key passages from selected document (web search disabled)…"
                if source_mode == "document"
                else "Searching the web and reranking evidence passages…",
            )

            while True:
                try:
                    kind, node_name, payload_obj = await asyncio.wait_for(event_q.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    elapsed = int(time.perf_counter() - started)
                    yield _progress("heartbeat", f"Waiting on LLM model response… ({elapsed}s elapsed)")
                    continue

                if kind == "error":
                    yield json.dumps({"type": "error", "error": f"Quiz studio unavailable: {payload_obj}"}, ensure_ascii=False) + "\n"
                    return
                if kind == "end":
                    break

                upd = payload_obj if isinstance(payload_obj, dict) else {}
                if node_name == "retrieve":
                    state_acc["mode"] = upd.get("mode") or source_mode
                    ev = upd.get("evidence") or []
                    state_acc["evidence"] = ev
                    yield _progress(
                        "retrieve",
                        f"Retrieved {len(ev)} evidence passage(s) ({state_acc['mode']} mode) · generating quiz questions…",
                    )
                elif node_name == "generate_quiz":
                    if upd.get("deck") is not None:
                        state_acc["deck"] = upd["deck"]
                    state_acc["used_fallback"] = bool(upd.get("used_fallback"))
                    if upd.get("markdown_summary"):
                        state_acc["markdown_summary"] = upd["markdown_summary"]
                    if upd.get("final"):
                        state_acc["final"] = upd["final"]
                    deck_obj = state_acc["deck"]
                    q_cnt = len(getattr(deck_obj, "questions", None) or (deck_obj.get("questions") if isinstance(deck_obj, dict) else None) or [])
                    suffix = " (offline fallback)" if state_acc["used_fallback"] else ""
                    yield _progress(
                        "generate_quiz",
                        f"Generated {q_cnt} quiz questions with hints{suffix}…",
                    )

            answer = state_acc["final"] or state_acc["markdown_summary"] or "No quiz content generated."
            results = []
            for idx, item in enumerate(state_acc["evidence"] or [], start=1):
                d = item.model_dump() if hasattr(item, "model_dump") else (item if isinstance(item, dict) else {})
                url = d.get("url") or ""
                if not url:
                    continue
                results.append(
                    {
                        "id": idx,
                        "text": d.get("snippet") or d.get("title") or url,
                        "source": d.get("title") or url,
                        "url": url,
                        "provider": d.get("source") or "Web",
                        "score": 0.0,
                    }
                )
            deck = state_acc["deck"]
            deck_dict = deck.model_dump() if hasattr(deck, "model_dump") else (deck if isinstance(deck, dict) else {})
            mode = state_acc["mode"] or source_mode
            text_last = get_last_used_models().get("text_gen")
            model_used = (
                {"role": "text_gen", "provider": text_last["provider"], "model": text_last["model"]}
                if text_last
                else None
            )
            meta = {
                "thread_id": thread_id,
                "checkpointer": CHECKPOINTER_BACKEND,
                "model_used": model_used,
                "results": results,
                "usage": {
                    "input_tokens": math.ceil(len(query) / 4),
                    "output_tokens": math.ceil(len(answer) / 4),
                    "estimated": True,
                },
                "task": "quiz",
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "web_status": f"Quiz mode: {mode} · {len(results)} evidence sources",
                "wiki_status": "",
                "arxiv_status": "",
                "quiz_meta": {
                    "title": deck_dict.get("title") or query.strip(),
                    "summary": deck_dict.get("summary") or "",
                    "mode": mode,
                    "source_mode": source_mode,
                    "difficulty": quiz_options.get("difficulty") or "medium",
                    "questions_count": len(deck_dict.get("questions") or []),
                    "questions": deck_dict.get("questions") or [],
                    "used_fallback": state_acc["used_fallback"],
                    "deck": deck_dict,
                },
            }
            yield json.dumps({"type": "metadata", "data": meta}) + "\n"
            for offset in range(0, len(answer), 24):
                yield json.dumps({"type": "text", "text": answer[offset : offset + 24]}, ensure_ascii=False) + "\n"
            yield json.dumps({"type": "done"}) + "\n"

        return StreamingResponse(
            quiz_events(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    job = _begin_job(request, data)
    if job is None:
        return JSONResponse({'error': 'Workers busy or invalid job. Try again.'}, status_code=429)
    payload, status = await run_in_threadpool(_run_search_job, data, job)
    if status != 200:
        return JSONResponse(payload, status_code=status)
    answer = payload.pop("answer")

    async def events():
        yield json.dumps({"type": "metadata", "data": payload}) + "\n"
        for offset in range(0, len(answer), 12):
            yield (
                json.dumps({"type": "text", "text": answer[offset : offset + 12]}, ensure_ascii=False)
                + "\n"
            )
        yield json.dumps({"type": "done"}) + "\n"

    return StreamingResponse(
        events(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _resolve_graph_app(graph: str):
    if graph == "rag":
        return rag_graph_app
    if graph == "blog":
        return blog_graph_app
    if graph == "slides":
        return slide_deck_graph_app
    if graph == "quiz":
        return quiz_graph_app
    return None


@app.get("/api/threads/{thread_id}/state")
async def get_thread_state(thread_id: str, request: Request, graph: str = "rag"):
    """Inspect the latest LangGraph checkpoint snapshot for a thread."""
    if not thread_id.strip() or len(thread_id) > 128:
        return JSONResponse({"error": "Invalid thread_id."}, status_code=400)
    if not jobs.owns(request.state.session, thread_id, graph):
        return JSONResponse({"error": "Checkpoint not found."}, status_code=404)
    target = _resolve_graph_app(graph)
    if target is None:
        return JSONResponse({"error": "Invalid graph. Use 'rag', 'blog', 'slides', or 'quiz'."}, status_code=400)
    snapshot = await run_in_threadpool(inspect_thread_state, target, thread_id.strip())
    if snapshot is None:
        return JSONResponse({"error": "Checkpoint not found for thread_id."}, status_code=404)
    return {"graph": graph, "backend": CHECKPOINTER_BACKEND, "snapshot": snapshot}


@app.get("/api/threads/{thread_id}/history")
async def get_thread_history(thread_id: str, request: Request, graph: str = "rag", limit: int = 20):
    """Inspect checkpoint history (newest first) for a LangGraph thread."""
    if not thread_id.strip() or len(thread_id) > 128:
        return JSONResponse({"error": "Invalid thread_id."}, status_code=400)
    if not jobs.owns(request.state.session, thread_id, graph):
        return JSONResponse({"error": "Checkpoint not found."}, status_code=404)
    target = _resolve_graph_app(graph)
    if target is None:
        return JSONResponse({"error": "Invalid graph. Use 'rag', 'blog', 'slides', or 'quiz'."}, status_code=400)
    history = await run_in_threadpool(inspect_thread_history, target, thread_id.strip(), limit)
    if not history:
        return JSONResponse({"error": "Checkpoint history not found for thread_id."}, status_code=404)
    return {"graph": graph, "backend": CHECKPOINTER_BACKEND, "count": len(history), "history": history}


@app.post("/api/voice/transcribe")
async def transcribe_voice(request: Request):
    content = await request.body()
    if not content or len(content) > 10_000_000:
        return JSONResponse({"error": "Record audio under 10 MB."}, status_code=400)
    try:
        result = await run_in_threadpool(
            transcribe_audio,
            content,
            request.headers.get("content-type") or "application/octet-stream",
        )
        if isinstance(result, Response):
            return result
        return {"text": result}
    except Exception:
        logger.exception("Whisper transcription failed")
        return JSONResponse(
            {"error": "Whisper transcription unavailable. Check the voice service."},
            status_code=503,
        )


@app.post("/api/voice/speak")
async def speak_voice(request: Request):
    data = await _read_json(request)
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        return JSONResponse(
            {"error": "Read-aloud requires 1 to 4,000 characters."}, status_code=400
        )
    try:
        result, media_type = await run_in_threadpool(synthesize_speech_with_type, text)
        if isinstance(result, Response):
            return result
        return Response(content=result, media_type=media_type)
    except Exception:
        logger.exception("Piper synthesis failed")
        return JSONResponse(
            {"error": "Piper read-aloud unavailable. Check the voice service."},
            status_code=503,
        )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
