<h1 align="center">QueryLab</h1>
<p align="center"><strong>Modular Hybrid RAG &amp; Agentic Research Workspace</strong></p>
<p align="center">
  <img alt="Status" src="https://img.shields.io/badge/status-active%20prototype-orange?style=for-the-badge">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12.11-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/License-MIT-green?style=for-the-badge">
</p>
<p align="center"><a href="#about">About</a> · <a href="#features">Features</a> · <a href="#demo">Demo</a> · <a href="#tech-stack">Tech Stack</a> · <a href="#workflows">Workflows</a> · <a href="#quick-start-local">Getting Started</a></p>

## About

QueryLab is an interactive hybrid RAG and agentic research workspace. Upload documents or search the web, ask questions with cited evidence, produce illustrated articles and presentations, or study with adaptive quizzes. FastAPI streams responses while LangGraph coordinates retrieval and generation; anonymous sessions keep conversations independent.

## Demo

<p align="center"><img src="docs/assets/querylab-demo.gif" alt="QueryLab chat, Blog Writer, Slide Deck and Quiz Studio output walkthrough" width="960"></p>

<p align="center"><a href="docs/assets/querylab-demo.mp4">Watch the full-resolution output walkthrough</a> · <a href="docs/assets/blog-writer.mp4">Watch an actual Blog Writer generation run</a></p>

The output walkthrough replays completed runs in the application, including a cited chat answer, rendered Mermaid diagrams, an AI illustration and interactive quiz choices. The separate Blog Writer recording shows the generation process.

<table align="center">
<tr><td align="center"><a href="docs/assets/querylab-chat.png"><img src="docs/assets/querylab-chat.png" width="460" alt="Cited research chat"></a><br><sub>Research chat</sub></td><td align="center"><a href="docs/assets/blog-output.png"><img src="docs/assets/blog-output.png" width="460" alt="Illustrated blog preview"></a><br><sub>Blog Writer</sub></td></tr>
<tr><td align="center"><a href="docs/assets/slide-deck.png"><img src="docs/assets/slide-deck.png" width="460" alt="Slide Deck diagram"></a><br><sub>Slide Deck</sub></td><td align="center"><a href="docs/assets/quiz-studio.png"><img src="docs/assets/quiz-studio.png" width="460" alt="Interactive quiz"></a><br><sub>Quiz Studio</sub></td></tr>
</table>

## Features

- Hybrid document and web research with cited, structured answers and code blocks.
- Blog Writer with adjustable tone and length, parallel section generation, diagrams and illustrations.
- Slide Deck with validated slide content, speaker notes, Mermaid/SVG/FLUX visuals and export.
- Quiz Studio with four-option questions, hints, streak rewards, first-attempt scoring and adaptive practice.
- Session-local conversations, cancellable background jobs, live workflow graphs and provider usage insights.
- Voice input and read-aloud through Whisper, Piper or configured remote services.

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
  <img alt="Dense embeddings" src="https://img.shields.io/badge/Dense%20embeddings-4285F4?style=for-the-badge">
  <img alt="RRF" src="https://img.shields.io/badge/RRF-555555?style=for-the-badge">
  <img alt="Cohere" src="https://img.shields.io/badge/Cohere-3858D6?style=for-the-badge">
  <img alt="BM25" src="https://img.shields.io/badge/BM25-B96332?style=for-the-badge">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-003B57?style=for-the-badge&amp;logo=sqlite&amp;logoColor=white">
  <img alt="LangGraph SQLite checkpoints" src="https://img.shields.io/badge/LangGraph%20SQLite%20checkpoints-003B57?style=for-the-badge">
  <img alt="PyPDF" src="https://img.shields.io/badge/PyPDF-555555?style=for-the-badge">
  <img alt="Python document parsing" src="https://img.shields.io/badge/Python%20document%20parsing-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white">
</p>

<h3 align="center">Tool calling</h3>
<p align="center">
  <img alt="Cloudflare" src="https://img.shields.io/badge/Cloudflare-F38020?style=for-the-badge&amp;logo=cloudflare&amp;logoColor=white">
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

## Workflows

### 1. Hybrid research chat

```mermaid
flowchart TD
    A[Query and selected sources] --> B[Validate and chunk documents]
    B --> C{Selected task}
    C -->|Compare| CMP[Extractive document comparison]
    C -->|Summarize| SUM[LLM summarization with fallback]
    C -->|Question or research| D[Parallel retrieval]
    D --> E[BM25 lexical search]
    D --> F[Gemini embeddings and SQLite dense search]
    E --> G[Reciprocal rank fusion]
    F --> G
    G --> H[Cohere or Jina rerank]
    H --> I{External tools enabled?}
    I -->|Yes| J[Web Wikipedia arXiv]
    I -->|No| L[Ranked evidence]
    J --> K[Fuse and rerank combined results]
    K --> L
    L --> M{Answer route}
    M -->|Code request| N[Structured code schema]
    M -->|Image request| O[Web image or FLUX]
    M -->|Question or Deep Research| P[Structured cited LLM synthesis]
    P --> Q[Validate citation IDs and bounded retry]
    CMP --> R[Stream response]
    SUM --> R
    N --> R
    O --> R
    Q --> R
```

Retrieval uses 1,000-character chunks with 150-character overlap by default. BM25 and dense search run concurrently, then RRF (`k=60`) and remote reranking order the candidates. Standard synthesis receives up to six passages; Deep Research receives up to twelve combined passages. Unavailable dense retrieval falls back to lexical search. Citation IDs are checked against supplied evidence; semantic entailment verification remains a limitation.

### 2. Blog Writer

```mermaid
flowchart TD
    A[Topic tone length and source mode] --> B[Router]
    B -->|Document only| C[Extract relevant document passages]
    B -->|Evergreen closed book| D[Plan outline]
    B -->|Hybrid or open book| E[Web research and evidence pack]
    C --> D
    E --> D
    D --> F[Validated section tasks]
    F --> G1[Section worker 1]
    F --> G2[Section worker 2]
    F --> GN[Remaining workers]
    G1 --> H[Merge sections]
    G2 --> H
    GN --> H
    H --> I[Plan visuals]
    I -->|Diagram| J[Mermaid or SVG]
    I -->|Illustration| K[Cloudflare FLUX]
    I -->|None| L[Finalize Markdown]
    J --> L
    K --> L
    L --> M[Preview and Markdown or ZIP export]
```

The router chooses closed-book, hybrid or open-book according to topic and evidence needs. Document-only mode disables web access. Section tasks run in parallel with bounded concurrency; the reducer merges their output, selects visuals and saves the article for the active session.

### 3. Slide Deck

```mermaid
flowchart TD
    A[Topic audience theme slide count] --> B[Router]
    B -->|Document only| C[Document evidence]
    B -->|Closed book| D[Slide outline]
    B -->|Web research needed| E[Search and evidence pack]
    C --> D
    E --> D
    D --> F[Validate exact count and IDs]
    F --> G1[Parallel slide worker 1]
    F --> G2[Parallel slide worker 2]
    F --> GN[Remaining slides]
    G1 --> H[Assemble and persist deck]
    G2 --> H
    GN --> H
    H --> I[Render assets and build Markdown and HTML]
    I --> J[Slide preview and export]
```

Workers generate headlines, concise bullets, notes, source references and a discriminated visual schema. Mermaid and SVG are preferred for technical diagrams. FLUX is reserved for illustrations, with a maximum of three FLUX slides per plan.

### 4. Quiz Studio

```mermaid
flowchart TD
    A[Topic difficulty count source mode] --> B{Source mode}
    B -->|Web default| C[Web evidence retrieval]
    B -->|Document| D[Document hybrid retrieval]
    C --> E[Structured question generation]
    D --> E
    E --> F[Validate count options and citations]
    F -->|Invalid| G[Bounded repair or offline fallback]
    G --> H[Quiz game]
    F -->|Valid| H
    H --> I[Lock first attempt and show explanation]
    I --> J[Scorecard hints streak and rewards]
    J -->|Generate practice| K[Missed concepts and prior answers]
    K --> B
    J -->|Finish| L[Session results]
```

Practice rounds regenerate questions around missed concepts and retain cumulative attempts, mistakes, correct answers, hints and best streak. The learner cannot replace a previously revealed wrong answer within the same round.

### 5. Shared Mermaid preview

```mermaid
flowchart LR
    A[Diagram source] --> B{Mermaid parse}
    B -->|Valid| C[Render SVG]
    B -->|Invalid| D[Normalize legacy syntax]
    D --> E{Parse again}
    E -->|Valid| C
    E -->|Invalid| F[One bounded LLM repair]
    F --> G{Parser check}
    G -->|Valid| C
    G -->|Invalid or unavailable| H[Display source]
```

Both studios share the browser renderer. Diagram repair is bounded and uses the existing text-provider fallback chain.

## Providers and models

The registry centralizes configurable model IDs and skips providers without API credentials. The fallback order is role-specific and can be overridden via `LLM_FALLBACK_ORDER`.

| Role | Primary model | Default fallback order |
|---|---|---|
| Router | Groq `qwen/qwen3.8-27b` | Gemini → NVIDIA → OpenRouter → OpenAI-compatible |
| Research | Gemini `gemini-3.5-flash-lite` | NVIDIA → OpenRouter → Groq → OpenAI-compatible |
| Chat / quiz | Groq `openai/gpt-oss-120b` | NVIDIA → Gemini → OpenRouter → OpenAI-compatible |
| Blog / slide writing | NVIDIA `nvidia/nemotron-3-ultra-550b-a55b` | Gemini → Groq → OpenRouter → OpenAI-compatible |
| Image generation | Cloudflare `@cf/black-forest-labs/flux-1-schnell` | Mermaid / SVG where appropriate; unavailable raster images can be omitted |
| Speech | Whisper `tiny`, Piper `en_US-lessac-medium` | Optional remote voice service; Cloudflare Aura TTS configuration |

OpenRouter defaults to `openrouter/free`; the OpenAI-compatible adapter defaults to `gpt-4.1-mini` unless overridden. Actual model availability and usage depend on credentials and provider quotas.

### Retrieval and storage

| Component | Implementation | Fallback / alternatives |
|---|---|---|
| Embeddings | Gemini `gemini-embedding-001`, 768 dimensions | Configurable Cloudflare `@cf/baai/bge-base-en-v1.5`, Jina `jina-embeddings-v3`, NVIDIA `nvidia/nemotron-3.5-embed-1b` |
| Vector store | Local SQLite `vectors.sqlite`, collection `querylab_docs` | Lexical BM25 when dense service is unavailable |
| Fusion | Reciprocal rank fusion (`k=60`) | Available ranked channels |
| Reranker | Cohere `rerank-v3.5` | Jina `jina-reranker-v3` → raw RRF ordering |
| Web Search | Tavily | Keyless Keenable |
| Checkpoints | LangGraph SQLite | Memory backend configurable |

Embedding models are locked to a collection. Changing embedding providers requires rebuilding its vectors because their embedding spaces are incompatible. Reranker fallback is safe because it only rescales retrieved candidates.

## Quick Start (Local)

```bash
conda create -n rag python=3.12.11 -y
conda activate rag
pip install -r requirements.txt
pip check
```

Create a local `.env` with the credentials for your chosen providers. The example below lists recognized variables without credentials.

```dotenv
GROQ_API_KEY=
GEMINI_API_KEY=
NVIDIA_API_KEY=
OPENROUTER_API_KEY=
OPENAI_API_KEY=

EMBEDDING_PROVIDER=gemini
GEMINI_EMBED_MODEL=gemini-embedding-001
GEMINI_EMBED_DIMS=768
VECTOR_STORE_PROVIDER=sqlite_local
VECTOR_COLLECTION=querylab_docs
COHERE_API_KEY=
JINA_API_KEY=
RERANK_ORDER=cohere,jina
COHERE_RERANK_MODEL=rerank-v3.5
JINA_RERANK_MODEL=jina-reranker-v3

TAVILY_API_KEY=
TAVILY_MONTHLY_LIMIT=900
CLOUDFLARE_ACCOUNT_ID=
CLOUDFLARE_API_TOKEN=
IMAGE_GEN_MODEL=@cf/black-forest-labs/flux-1-schnell
IMAGE_DAILY_LIMIT=30

CHECKPOINTER_BACKEND=sqlite
QUERYLAB_WORKERS=2
VOICE_SERVICE_URL=
TTS_PROVIDER=piper
LANGCHAIN_TRACING_V2=false
LANGCHAIN_API_KEY=
```

```bash
python -m uvicorn app:app --host 127.0.0.1 --port 5000 --workers 1
```

Open [QueryLab locally](http://127.0.0.1:5000). FastAPI's [interactive API documentation](http://127.0.0.1:5000/docs) is available for developers.

## Deployment and current limitations

- Render start command: `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`.
- Remote inference limits local CPU/RAM use. Provider rate limits affect availability; local speech may need a remote voice service on constrained hosting.
- Anonymous sessions reset on refresh. Local SQLite and generated artifacts are ephemeral on Render Free. Export results before refreshing.
- Two concurrent jobs are supported by default; excess requests receive a busy response. Cancellation is cooperative at workflow boundaries.
- Automated claim entailment evaluation, retrieval benchmarking and human approval gates are planned. Source IDs are validated, but citations require human review for factual accuracy.
- Environment credentials, local model weights, generated artifacts and SQLite databases are excluded from Git.
