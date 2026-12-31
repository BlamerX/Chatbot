<h1 align="center">QueryLab</h1>
<p align="center"><strong>Modular Hybrid RAG &amp; Agentic Research Workspace</strong></p>
<p align="center">
  <img alt="Status" src="https://img.shields.io/badge/status-active%20MVP-orange?style=for-the-badge">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12.11-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/License-MIT-green?style=for-the-badge">
</p>
<p align="center"><a href="#about">About</a> · <a href="#features">Features</a> · <a href="#demo">Demo</a> · <a href="#tech-stack">Tech Stack</a> · <a href="#architecture-overview">Architecture</a> · <a href="#quick-start-local">Getting Started</a></p>

## About

QueryLab is a document research and writing workspace built with FastAPI, LangChain and LangGraph. It supports cited document Q&A, comparison, summarization, web-augmented research, voice interaction and a multi-stage Blog Studio.

The current MVP uses lexical BM25 retrieval. Dense embeddings, vector storage, hybrid fusion and reranking are planned.

## Demo

### Blog Studio

<p align="center">
  <img src="docs/assets/blog-writer.gif" alt="Watch QueryLab research, plan and generate an illustrated blog" width="960">
</p>

[Watch the MP4 recording](docs/assets/blog-writer.mp4) · [Read the generated article](docs/sample-blog.md)

The demo follows a real five-section article on hybrid search, using ten retrieved sources. The closing preview includes a regenerated Cloudflare FLUX illustration and normalized citation links; the generation segment is time-compressed.

<p align="center">
  <a href="docs/assets/blog-output.png"><img src="docs/assets/blog-output.png" alt="Completed blog preview" width="460" height="259"></a>
  <a href="docs/assets/querylab.png"><img src="docs/assets/querylab.png" alt="Research workspace new conversation" width="460" height="259"></a>
</p>
<p align="center"><sub>Blog Studio output &nbsp;·&nbsp; Research workspace</sub></p>

## Tech Stack

<h3 align="center">Frontend</h3>
<p align="center">
  <img alt="HTML5" src="https://img.shields.io/badge/HTML5-E34F26?style=for-the-badge&amp;logo=html5&amp;logoColor=white">
  <img alt="CSS3" src="https://img.shields.io/badge/CSS3-1572B6?style=for-the-badge&amp;logo=css&amp;logoColor=white">
  <img alt="JavaScript" src="https://img.shields.io/badge/JavaScript-F7DF1E?style=for-the-badge&amp;logo=javascript&amp;logoColor=white">
</p>

<h3 align="center">Backend &amp; API</h3>
<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&amp;logo=fastapi&amp;logoColor=white">
  <img alt="Uvicorn" src="https://img.shields.io/badge/Uvicorn-333333?style=for-the-badge">
  <img alt="Starlette" src="https://img.shields.io/badge/Starlette-222222?style=for-the-badge">
  <img alt="Pydantic" src="https://img.shields.io/badge/Pydantic-E92063?style=for-the-badge&amp;logo=pydantic&amp;logoColor=white">
  <img alt="AnyIO" src="https://img.shields.io/badge/AnyIO-555555?style=for-the-badge">
  <img alt="HTTPX" src="https://img.shields.io/badge/HTTPX-295B80?style=for-the-badge">
</p>

<h3 align="center">Agent orchestration &amp; observability</h3>
<p align="center">
  <img alt="LangChain" src="https://img.shields.io/badge/LangChain-1C3C3C?style=for-the-badge&amp;logo=langchain&amp;logoColor=white">
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-1C3C3C?style=for-the-badge&amp;logo=langchain&amp;logoColor=white">
  <img alt="LangSmith (optional)" src="https://img.shields.io/badge/LangSmith%20%28optional%29-5468FF?style=for-the-badge&amp;logo=langchain&amp;logoColor=white">
  <img alt="OpenAI compatible API" src="https://img.shields.io/badge/OpenAI%20compatible%20API-412991?style=for-the-badge&amp;logo=openai&amp;logoColor=white">
  <img alt="Tiktoken" src="https://img.shields.io/badge/Tiktoken-555555?style=for-the-badge">
</p>

<h3 align="center">Retrieval &amp; storage</h3>
<p align="center">
  <img alt="BM25" src="https://img.shields.io/badge/BM25-B96332?style=for-the-badge">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-003B57?style=for-the-badge&amp;logo=sqlite&amp;logoColor=white">
  <img alt="LangGraph SQLite checkpoints" src="https://img.shields.io/badge/LangGraph%20SQLite%20checkpoints-003B57?style=for-the-badge">
  <img alt="PyPDF" src="https://img.shields.io/badge/PyPDF-555555?style=for-the-badge">
  <img alt="Python document parsing" src="https://img.shields.io/badge/Python%20document%20parsing-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white">
</p>

<h3 align="center">Tool calling</h3>
<p align="center">
  <img alt="Tavily" src="https://img.shields.io/badge/Tavily-2463EB?style=for-the-badge">
  <img alt="Keenable" src="https://img.shields.io/badge/Keenable-333333?style=for-the-badge">
  <img alt="Wikipedia" src="https://img.shields.io/badge/Wikipedia-000000?style=for-the-badge&amp;logo=wikipedia&amp;logoColor=white">
  <img alt="arXiv" src="https://img.shields.io/badge/arXiv-B31B1B?style=for-the-badge&amp;logo=arxiv&amp;logoColor=white">
  <img alt="OpenAlex" src="https://img.shields.io/badge/OpenAlex-5D5DFF?style=for-the-badge">
</p>

<h3 align="center">Speech &amp; inference</h3>
<p align="center">
  <img alt="Faster Whisper" src="https://img.shields.io/badge/Faster%20Whisper-412991?style=for-the-badge&amp;logo=openai&amp;logoColor=white">
  <img alt="Piper TTS" src="https://img.shields.io/badge/Piper%20TTS-B96332?style=for-the-badge">
  <img alt="CTranslate2" src="https://img.shields.io/badge/CTranslate2-555555?style=for-the-badge">
  <img alt="ONNX Runtime" src="https://img.shields.io/badge/ONNX%20Runtime-005CED?style=for-the-badge&amp;logo=onnx&amp;logoColor=white">
  <img alt="PyAV" src="https://img.shields.io/badge/PyAV-555555?style=for-the-badge">
  <img alt="NumPy" src="https://img.shields.io/badge/NumPy-013243?style=for-the-badge&amp;logo=numpy&amp;logoColor=white">
  <img alt="Hugging Face Hub" src="https://img.shields.io/badge/Hugging%20Face%20Hub-FFD21E?style=for-the-badge&amp;logo=huggingface&amp;logoColor=white">
  <img alt="Tokenizers" src="https://img.shields.io/badge/Tokenizers-FFD21E?style=for-the-badge&amp;logo=huggingface&amp;logoColor=white">
</p>

<h3 align="center">Deployment &amp; configuration</h3>
<p align="center">
  <img alt="Render" src="https://img.shields.io/badge/Render-000000?style=for-the-badge&amp;logo=render&amp;logoColor=white">
  <img alt="Conda" src="https://img.shields.io/badge/Conda-44A833?style=for-the-badge&amp;logo=anaconda&amp;logoColor=white">
  <img alt="python-dotenv" src="https://img.shields.io/badge/python--dotenv-ECD53F?style=for-the-badge">
</p>

## Architecture Overview

```mermaid
flowchart LR
    UI["Modular Frontend (frontend/js/*)"] -->|HTTP / NDJSON stream| API["FastAPI + Uvicorn (app.py)"]
    API --> JOBS["Session ownership & bounded jobs"]
    JOBS --> RAG["RagState LangGraph (backend/rag_graph.py)"]
    JOBS --> BLOG["Blog Writer LangGraph (backend/sidebar/blog_writer/)"]
    API --> DOCS["Document & Sample Loader (backend/tools/documents.py)"]
    API --> VOICE["Local Voice (faster-whisper + piper-tts)"]

    RAG --> BM25["BM25 Lexical Search"]
    RAG --> CMP["Compare Documents"]
    RAG --> SUM["Summarize Documents (LLM + fallback)"]
    RAG --> EXT["External tools: Tavily → Keenable, Wikipedia, arXiv/OpenAlex"]
    BLOG --> EXT

    BLOG --> ROUTER["router -> optional research"]
    ROUTER --> ORCH["orchestrator -> parallel workers"]
    ORCH --> REDUCER["reducer subgraph (merge -> plan images -> generate -> save)"]

    RAG --> CP["SqliteSaver Checkpointer (checkpoints.sqlite)"]
    BLOG --> CP
    REDUCER --> SAVED["Session-scoped Markdown and image output"]
```

---

## Features

| Capability | Details |
|---|---|
| **FastAPI Async Backend** | Native async NDJSON streaming (`asyncio.Queue` + heartbeats), `Cache-Control: no-cache`, 55 MB request cap, interactive OpenAPI docs at `/docs` |
| **LangGraph + SQLite Checkpoints** | Shared `SqliteSaver` (`checkpoints.sqlite`) powering both `RagState` and `Blog Writer` graphs; inspectable via `/api/threads/{thread_id}/state` and `/history` |
| **Centralized Model Registry** | Single source of truth in `backend/llm_apis/models.py` and cached `get_chat_llm()` factory in `backend/llm_apis/client.py` |
| **CampusX-Style Blog Studio** | Multi-stage writing with five tone choices, validated outlines and sections, optional Cloudflare illustrations, Markdown or ZIP export, and a two-phase UI with `Web search` (Tavily primary → keyless Keenable fallback) or `Document only (no web)` mode, plus **5 tabs**: `Preview` (light code blocks + Copy), `Raw Markdown`, `Plan`, `Sources (N)`, and **`Workflow`** (live graph + step log + expandable SQLite checkpoints) |
| **Background Tab Isolation** | Active blog runs stay visible in `Recent conversations` (`●` indicator) when switching to `New chat`, without overwriting tabs or leaking topics into the global query box |
| **Document Management** | Per-chat document isolation; dynamic scanning of `Sample Docs/` (`.pdf`, `.docx`, `.md`, `.txt`) with on-demand `View` preview and full-text search modal |
| **Local Speech I/O** | CPU `faster-whisper` (`tiny`) for STT and `piper-tts` (`en_US-lessac-medium.onnx`) for TTS |
| **Modular Frontend** | Zero-bundler vanilla JS split into 11 focused modules across 6 task folders, resizable sidebar, and compact 2×4 live `Query insights` model grid |

---

## Quick Start (Local)

### 1. Install Dependencies
```bash
conda create -n rag python=3.12.11 -y
conda activate rag
pip install -r requirements.txt
pip check
```

### 2. Configure Environment (`.env`)
Create a `.env` file in the project root (never commit it):

```env
# LLM (any OpenAI-compatible endpoint)
OPENAI_API_KEY=your_key_here
OPENAI_API_BASE=https://api.openai.com/v1
OPENAI_MODEL=gpt-4.1-mini

# Optional web search (falls back to keyless Keenable if unset)
TAVILY_API_KEY=

# Optional checkpointer backend (sqlite default | memory)
CHECKPOINTER_BACKEND=sqlite

# Optional Cloudflare Workers AI image generation
CLOUDFLARE_ACCOUNT_ID=
CLOUDFLARE_API_TOKEN=
IMAGE_GEN_MODEL=@cf/black-forest-labs/flux-1-schnell
IMAGE_DAILY_LIMIT=30

# Optional LangSmith tracing
LANGCHAIN_TRACING_V2=false
LANGCHAIN_API_KEY=
LANGCHAIN_PROJECT=querylab

# Optional external voice proxy (leave unset for local Whisper + Piper)
VOICE_SERVICE_URL=
```

### 3. Run the Server
```bash
python -m uvicorn app:app --host 127.0.0.1 --port 5000 --workers 1
```
Open `http://127.0.0.1:5000` (API docs at `http://127.0.0.1:5000/docs`).

---

## Key API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/jobs/{job_id}/cancel` | Request cancellation of a session-owned running job |
| `GET` | `/health` | Health check |
| `GET` | `/api/models` | Live non-secret model & provider registry status |
| `GET` | `/api/samples` / `POST /api/samples/load` | Dynamic `Sample Docs/` catalog and cached loader |
| `POST` | `/api/extract` | Upload & extract `.txt`, `.md`, `.docx`, `.pdf` (caps enforced) |
| `POST` | `/api/search` | Synchronous LangGraph execution (returns `thread_id`) |
| `POST` | `/api/search/stream` | Async NDJSON streaming (live node updates for Blog Studio) |
| `GET` | `/api/threads/{thread_id}/state?graph=rag\|blog` | Inspect latest LangGraph checkpoint snapshot |
| `GET` | `/api/threads/{thread_id}/history?graph=rag\|blog&limit=20` | Inspect full step-by-step checkpoint history |
| `POST` | `/api/voice/transcribe` / `POST /api/voice/speak` | Whisper STT / Piper TTS endpoints |

---

## Session Isolation and Background Work

Anonymous HTTP-only session cookies scope checkpoint inspection and saved Markdown blogs. Reloading the workspace starts a fresh anonymous session, clearing access to previous chats and saved blogs. Export Markdown or the illustrated ZIP before refreshing. Each request receives a server-created thread ID. Two concurrent workflow runs are admitted by default (configure `QUERYLAB_WORKERS`); excess requests receive HTTP 429. Switching conversations preserves active jobs. Stop requests cooperatively cancel graph work at node boundaries, and in-flight provider requests may complete before the slot is released. Run one Uvicorn worker for the process-local limit.

## Render Free Deployment Caveats

- **Start command:** `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`
- **External LLM API required:** Local GGUF inference will exceed Render Free CPU/RAM.
- **Ephemeral disk:** `checkpoints.sqlite` and `generated_blogs/` may remain on local disk, but active workspace access resets on refresh and Render Free redeploys/spin-downs can discard the files.
- **Voice binaries (`models/`):** `models/` is gitignored to keep `.onnx` weights out of Git. On Render, either fetch the Piper `.onnx` model during build/startup or offload via `VOICE_SERVICE_URL` if Render Free's ~512 MB RAM limit is hit. (`faster-whisper` downloads `tiny` automatically on first transcribe.)
- **Environment variables:** Add API keys in the Render dashboard — never commit `.env`.

---

## Roadmap & Current Limitations

- **Retrieval is currently BM25-only:** Dense embeddings, **Qdrant Cloud** vector store, compound-ID-preserving `rank_bm25`, explicit **Reciprocal Rank Fusion (`c=60`)**, and **cross-encoder reranking** are not wired yet.
- **Prompt budget & verification:** No dynamic per-model token-budget check or `max_tokens` cap yet (`research_node` passes raw web results without a char cap); no automated online citation/entailment verifier or offline `eval/` suite yet.
- **Blog Writer router heuristic:** In `Web search` mode, the LLM router classifies evergreen topics as `closed_book` and skips `research` unless an explicit web-override flag is added. In `open_book` mode, CampusX's strict 7-day recency filter can drop older/undated sources.
- **Document summarization:** Selects top 3–4 term-frequency-salient passages per document rather than full map-reduce summarization across entire multi-hundred-page PDFs.
- **Q&A & Compare:** General document Q&A and comparison are extractive. Explicit programming requests use the configured text model with a validated code-response schema.

---

## Security & Ignored Files

Tracked in `.gitignore`: `.env`, `.python-version`, `__pycache__`, `generated_blogs/`, `models/`, `*.onnx`, `*.gguf`, `*.sqlite*`, and `Session Reports/`.
