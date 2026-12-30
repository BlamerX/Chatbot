# QueryLab — Modular Hybrid RAG & LangGraph Workspace

QueryLab is a FastAPI + LangGraph web application for document retrieval, summarization, comparison, web-augmented research, local voice I/O, and multi-stage agentic blog writing — built with durable SQLite checkpointing and a modular vanilla JavaScript frontend.

> **Status:** Active MVP. Lexical BM25 retrieval, LangGraph orchestration, SQLite checkpointing, Blog Studio, dynamic sample documents, and local voice I/O are **working today**. Dense vector embeddings, Qdrant Cloud, RRF fusion, cross-encoder reranking, and citation entailment checks are **planned next** (see [Roadmap & Current Limitations](#roadmap--current-limitations)).

---

## Architecture Overview

```mermaid
flowchart LR
    UI["Modular Frontend (frontend/js/*)"] -->|HTTP / NDJSON stream| API["FastAPI + Uvicorn (app.py)"]
    API --> RAG["RagState LangGraph (backend/rag_graph.py)"]
    API --> BLOG["Blog Writer LangGraph (backend/sidebar/blog_writer/)"]
    API --> DOCS["Document & Sample Loader (backend/tools/documents.py)"]
    API --> VOICE["Local Voice (faster-whisper + piper-tts)"]

    RAG --> BM25["BM25 Lexical Search"]
    RAG --> CMP["Compare Documents"]
    RAG --> SUM["Summarize Documents (LLM + fallback)"]
    RAG --> EXT["Web (Tavily -> Keenable) / Wiki / ArXiv"]

    BLOG --> ROUTER["router -> optional research"]
    ROUTER --> ORCH["orchestrator -> parallel workers"]
    ORCH --> REDUCER["reducer subgraph (merge -> images -> .md)"]

    RAG --> CP["SqliteSaver Checkpointer (checkpoints.sqlite)"]
    BLOG --> CP
```

---

## Features Implemented Today

| Capability | Details |
|---|---|
| **FastAPI Async Backend** | Native async NDJSON streaming (`asyncio.Queue` + heartbeats), `Cache-Control: no-cache`, 55 MB request cap, interactive OpenAPI docs at `/docs` |
| **LangGraph + SQLite Checkpoints** | Shared `SqliteSaver` (`checkpoints.sqlite`) powering both `RagState` and `Blog Writer` graphs; inspectable via `/api/threads/{thread_id}/state` and `/history` |
| **Centralized Model Registry** | Single source of truth in `backend/llm_apis/models.py` and cached `get_chat_llm()` factory in `backend/llm_apis/client.py` |
| **CampusX-Style Blog Studio** | Two-phase UI with `Web search` (Tavily primary → keyless Keenable fallback) or `Document only (no web)` mode, plus **5 tabs**: `Preview` (light code blocks + Copy), `Raw Markdown`, `Plan`, `Sources (N)`, and **`Workflow`** (live graph + step log + expandable SQLite checkpoints) |
| **Background Tab Isolation** | Active blog runs stay visible in `Recent conversations` (`●` indicator) when switching to `New chat`, without overwriting tabs or leaking topics into the global query box |
| **Document Management** | Per-chat document isolation; dynamic scanning of `Sample Docs/` (`.pdf`, `.docx`, `.md`, `.txt`) with on-demand `View` preview and full-text search modal |
| **Local Speech I/O** | CPU `faster-whisper` (`tiny`) for STT and `piper-tts` (`en_US-lessac-medium.onnx`) for TTS |
| **Modular Frontend** | Zero-bundler vanilla JS split into 11 focused modules across 6 task folders, resizable sidebar, and compact 2×4 live `Query insights` model grid |

---

## Project Structure

```text
app.py                         # FastAPI entrypoint, API routes, NDJSON streaming
requirements.txt               # Pinned dependencies verified with pip check
checkpoints.sqlite             # Local durable LangGraph checkpoints (gitignored)
Sample Docs/                   # Dynamically scanned sample corpus
backend/
  checkpointer.py              # Shared SqliteSaver / InMemorySaver + snapshot serializers
  rag_graph.py                 # Checkpointed RagState LangGraph (Q&A, Compare, Summarize, Research)
  retrieval.py                 # Orchestrator delegating tasks to LangGraph graphs
  llm_apis/                    # MODEL_REGISTRY + cached ChatOpenAI factory
  tools/                       # documents, web_search, wikipedia, arxiv, deep_research
  sidebar/
    new_chat.py
    compare_documents.py
    summarize_documents.py     # LLM-grounded summary with extractive fallback
    blog_writer/               # schemas, prompts, nodes, reducer, graph
  speech/voice.py              # faster-whisper STT + piper-tts TTS (+ optional VOICE_SERVICE_URL)
  embeddings/                  # Placeholder package (planned)
  vector_store/                # Placeholder package (planned — Qdrant Cloud target)
  reranking/                   # Placeholder package (planned)
frontend/
  index.html
  styles.css
  js/
    core/                      # helpers.js, markdown.js, state.js, stream.js
    blog_writer/               # studio.js, workflow.js
    chat/                      # chat.js
    documents/                 # samples.js, viewer.js
    insights/                  # dashboard.js
    voice/                     # speech.js
```

---

## Quick Start (Local)

### 1. Install Dependencies
```bash
conda create -n rag python=3.11 -y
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

# Optional image generation for Blog Studio diagrams (requires google-genai)
GOOGLE_API_KEY=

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

## Render Free Deployment Caveats

- **Start command:** `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`
- **External LLM API required:** Local GGUF inference will exceed Render Free CPU/RAM.
- **Ephemeral disk:** `checkpoints.sqlite` and `generated_blogs/` persist across local restarts, **not** across Render Free redeploys/spin-downs.
- **Voice binaries (`models/`):** `models/` is gitignored to keep `.onnx` weights out of Git. On Render, either fetch the Piper `.onnx` model during build/startup or offload via `VOICE_SERVICE_URL` if Render Free's ~512 MB RAM limit is hit. (`faster-whisper` downloads `tiny` automatically on first transcribe.)
- **Environment variables:** Add API keys in the Render dashboard — never commit `.env`.

---

## Roadmap & Current Limitations

- **Retrieval is currently BM25-only:** Dense embeddings, **Qdrant Cloud** vector store, compound-ID-preserving `rank_bm25`, explicit **Reciprocal Rank Fusion (`c=60`)**, and **cross-encoder reranking** are not wired yet.
- **Prompt budget & verification:** No dynamic per-model token-budget check or `max_tokens` cap yet (`research_node` passes raw web results without a char cap); no automated online citation/entailment verifier or offline `eval/` suite yet.
- **Blog Writer router heuristic:** In `Web search` mode, the LLM router classifies evergreen topics as `closed_book` and skips `research` unless an explicit web-override flag is added. In `open_book` mode, CampusX's strict 7-day recency filter can drop older/undated sources.
- **Document summarization:** Selects top 3–4 term-frequency-salient passages per document rather than full map-reduce summarization across entire multi-hundred-page PDFs.
- **Q&A & Compare:** Currently extractive (no LLM synthesis pass yet).

---

## Security & Ignored Files

Tracked in `.gitignore`: `.env`, `.python-version`, `__pycache__`, `generated_blogs/`, `models/`, `*.onnx`, `*.gguf`, `*.sqlite*`, and `Session Reports/`.
