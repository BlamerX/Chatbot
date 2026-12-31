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
from backend.llm_apis import MODEL_REGISTRY
from backend.llm_apis.image_gen import image_provider_configured
from backend.rag_graph import rag_graph_app
from backend.retrieval import run_search
from backend.sidebar.blog_writer import app as blog_graph_app, stream_blog_writer
from backend.sidebar.blog_writer.graph import build_initial_state
from backend.sidebar.blog_writer.reducer import OUTPUT_DIR as BLOG_OUTPUT_DIR
from backend.speech.voice import synthesize_speech, transcribe_audio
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
    has_openai = bool(os.getenv("OPENAI_API_KEY", "").strip())
    has_image_provider = image_provider_configured()
    has_tavily = bool(os.getenv("TAVILY_API_KEY", "").strip())
    has_qdrant = bool(os.getenv("QDRANT_URL", "").strip())
    has_cohere = bool(os.getenv("COHERE_API_KEY", "").strip())

    def _status(key: str) -> tuple[bool, str]:
        if key in ("text_gen", "blog_writer", "router", "research"):
            return has_openai, ("Active" if has_openai else "Needs key")
        if key == "image_gen":
            return has_image_provider, ("Cloudflare configured" if has_image_provider else "Optional")
        if key == "web_search":
            return True, ("Tavily + Keenable" if has_tavily else "Keenable (keyless)")
        if key == "vector_store":
            return has_qdrant, ("Configured" if has_qdrant else "Planned")
        if key == "reranking":
            return has_cohere, ("Cohere active" if has_cohere else "Planned")
        if key == "embeddings":
            return False, "Planned"
        if key in ("stt", "tts"):
            return True, "Local"
        return False, "Planned"

    out = {}
    for key, cfg in MODEL_REGISTRY.items():
        row = asdict(cfg)
        configured, status_label = _status(key)
        row["configured"] = configured
        row["status_label"] = status_label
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
    image_names = list(dict.fromkeys(re.findall(r"!\[[^\]]*\]\(images/([a-f0-9]{20}\.jpg)\)", content)))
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
    if not re.fullmatch(r"[a-f0-9]{20}\.jpg", filename):
        return JSONResponse({"error": "Image not found."}, status_code=404)
    directory = (BLOG_OUTPUT_DIR / jobs.owner_key(request.state.session) / "images").resolve()
    target = (directory / filename).resolve()
    if target.parent != directory or not target.is_file():
        return JSONResponse({"error": "Image not found."}, status_code=404)
    return FileResponse(target, media_type="image/jpeg")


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
    return None


def _begin_job(request, data):
    if not isinstance(data, dict):
        return None
    graph = "blog" if data.get("task") == "blog" else "rag"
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
            meta = {
                "thread_id": thread_id,
                "checkpointer": CHECKPOINTER_BACKEND,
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
        return JSONResponse({"error": "Invalid graph. Use 'rag' or 'blog'."}, status_code=400)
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
        return JSONResponse({"error": "Invalid graph. Use 'rag' or 'blog'."}, status_code=400)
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
        result = await run_in_threadpool(synthesize_speech, text)
        if isinstance(result, Response):
            return result
        return Response(content=result, media_type="audio/wav")
    except Exception:
        logger.exception("Piper synthesis failed")
        return JSONResponse(
            {"error": "Piper read-aloud unavailable. Check the voice service."},
            status_code=503,
        )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
