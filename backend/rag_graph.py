"""LangGraph StateGraph orchestrating QueryLab's Q&A, Compare, Summarize, and Research workflows.

All checkpoints use the shared backend checkpointer (`backend/checkpointer.py`).
Raw document texts and per-turn token lists are passed via `config["configurable"]`
so checkpoints stay small (metadata + retrieved results + final answer only).
"""

from __future__ import annotations

from collections import Counter
import math
import logging
import os
import re
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import urlparse
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from backend import jobs
from backend.checkpointer import get_checkpointer
from backend.hybrid_search import fuse_and_rerank, run_hybrid_query
from backend.llm_apis import get_available_providers, get_last_used_models
from backend.llm_apis.code_response import is_code_request, synthesize_code_response
from backend.sidebar.compare_documents import run_compare_documents
from backend.sidebar.summarize_documents import run_summarize_documents
from backend.tools.arxiv import arxiv_search
from backend.tools.deep_research import build_research_brief, concise_excerpt
from backend.tools.web_search import web_search
from backend.tools.wikipedia import wikipedia_search

SAMPLE = (
    "Hybrid search combines lexical keyword matching with dense semantic retrieval. "
    "BM25 ranks passages by term frequency and inverse document frequency. "
    "Reciprocal rank fusion combines rankings from different retrieval systems. "
    "A cross-encoder can rerank the candidates by relevance. "
    "Citation verification checks that claims have supporting passages."
)

QUERY_STOPWORDS = {"the", "a", "an", "is", "of", "what", "how", "in", "to", "and", "it", "does"}
TASK_STOPWORDS = {
    "the", "and", "for", "with", "this", "that", "from", "are", "was", "were",
    "have", "will", "can", "each", "not", "but", "into", "using", "use",
}


class RagState(TypedDict, total=False):
    thread_id: str
    query: str
    task: Optional[str]
    use_web: bool
    use_wiki: bool
    use_arxiv: bool
    documents_meta: List[Dict[str, Any]]
    passages_count: int
    results: List[Dict[str, Any]]
    task_answer: Optional[str]
    answer: str
    web_status: str
    wiki_status: str
    arxiv_status: str
    usage: Dict[str, Any]
    latency_ms: float
    model_used: Optional[Dict[str, Any]]
    hybrid_stages: List[str]
    reranker_used: str
    error: Optional[str]
    status_code: int


def _cfg_runtime(config: Optional[RunnableConfig]) -> Dict[str, Any]:
    if not config or not isinstance(config, dict):
        return {}
    return config.get("configurable", {}).get("_runtime", {})


def _validate_and_chunk(state: RagState, config: RunnableConfig) -> dict:
    jobs.check(config)
    runtime = _cfg_runtime(config)
    data = runtime.get("raw_data") or {}
    runtime["started"] = time.perf_counter()

    if not isinstance(data, dict):
        return {"error": "Expected a JSON object.", "status_code": 400}

    query = data.get("query")
    document = data.get("document")
    if not isinstance(query, str) or not query.strip() or len(query) > 1000:
        return {"error": "Enter a question of up to 1,000 characters.", "status_code": 400}

    documents = data.get("documents")
    if documents is None:
        documents = [{"name": "Sample", "text": SAMPLE if document is None else document}]

    use_web = data.get("web") is True
    use_wiki = data.get("wiki") is True
    use_arxiv = data.get("arxiv") is True
    task = data.get("task")
    if task not in (None, "compare", "summarize", "research"):
        return {"error": "Unsupported task.", "status_code": 400}

    if not isinstance(documents, list) or len(documents) > 10 or (
        not documents and not use_web and not use_wiki and not use_arxiv
    ):
        return {"error": "Select between one and ten documents.", "status_code": 400}

    passages: List[str] = []
    sources: List[str] = []
    docs_meta: List[Dict[str, Any]] = []
    for item in documents:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("name"), str)
            or not isinstance(item.get("text"), str)
            or not item["text"].strip()
            or len(item["text"]) > 1_000_000
        ):
            return {"error": "Each selected document must contain valid text.", "status_code": 400}
        docs_meta.append({"name": item["name"], "chars": len(item["text"])})
        chunks = re.split(r"(?<=[.!?])\s+|\n\n+", item["text"].strip())
        for part in chunks:
            if part.strip():
                for offset in range(0, len(part), 1200):
                    passages.append(part[offset : offset + 1200])
                    sources.append(item["name"])

    tokenize = lambda value: re.findall(r"\b\w+\b", value.lower())
    tokens = [tokenize(passage) for passage in passages]

    # Store heavy transient arrays out-of-band so checkpoints remain lightweight.
    runtime["documents"] = documents
    runtime["passages"] = passages
    runtime["sources"] = sources
    runtime["tokens"] = tokens
    runtime["tokenize"] = tokenize
    runtime["research_options"] = data.get("research_options")

    return {
        "query": query,
        "task": task,
        "use_web": use_web,
        "use_wiki": use_wiki,
        "use_arxiv": use_arxiv,
        "documents_meta": docs_meta,
        "passages_count": len(passages),
        "results": [],
        "task_answer": None,
        "answer": "",
        "web_status": "",
        "wiki_status": "",
        "arxiv_status": "",
        "error": None,
        "status_code": 200,
    }


def _route_after_prepare(state: RagState) -> str:
    return "end" if state.get("error") else "bm25_retrieve"


def _bm25_retrieve_node(state: RagState, config: RunnableConfig) -> dict:
    """Global Hybrid Search node: parallel (BM25 || SQLite Dense) -> RRF (c=60) -> Rerank API."""
    jobs.check(config)
    runtime = _cfg_runtime(config)
    documents = runtime.get("documents") or []
    query = state.get("query") or ""
    if not documents:
        return {"results": [], "hybrid_stages": ["no_docs"], "reranker_used": "none"}

    # Skip dense/rerank on compare/summarize since those nodes analyze all passages directly.
    if state.get("task") in ("compare", "summarize"):
        return {"results": [], "hybrid_stages": ["skipped_for_task"], "reranker_used": "none"}

    # If external tools will run next, fuse once after external results arrive (saves rerank calls!).
    will_run_external = bool(state.get("use_web") or state.get("use_wiki") or state.get("use_arxiv"))
    hybrid = run_hybrid_query(
        query,
        documents,
        top_k_sources=10,
        top_k_llm=6,
    )
    if will_run_external:
        runtime["doc_hybrid_hits"] = hybrid.get("sources") or []
    formatted = []
    for idx, item in enumerate(hybrid.get("sources") or [], start=1):
        score_val = item.get("rerank_score")
        if score_val is None:
            score_val = item.get("rrf_score")
        if score_val is None:
            score_val = item.get("score") or 0.0
        formatted.append(
            {
                "id": int(item["id"]) if str(item.get("id", "")).isdigit() else idx,
                "text": item.get("text", ""),
                "source": item.get("source", "Document"),
                "score": round(float(score_val), 4),
                "rrf_score": item.get("rrf_score"),
                "rerank_score": item.get("rerank_score"),
                "channels": item.get("channels") or [],
            }
        )
    return {
        "results": formatted,
        "hybrid_stages": hybrid.get("stages") or [],
        "reranker_used": hybrid.get("reranker_used") or "none",
    }


def _route_after_retrieve(state: RagState) -> str:
    task = state.get("task")
    if task == "compare":
        return "compare_node"
    if task == "summarize":
        return "summarize_node"
    return "external_tools"


def _compare_node(state: RagState, config: RunnableConfig) -> dict:
    jobs.check(config)
    runtime = _cfg_runtime(config)
    task_answer, results, err, err_status = run_compare_documents(
        runtime.get("documents") or [],
        runtime.get("passages") or [],
        runtime.get("sources") or [],
        runtime.get("tokens") or [],
        TASK_STOPWORDS,
    )
    if err is not None:
        return {"error": err.get("error", "Comparison failed."), "status_code": err_status}
    return {"task_answer": task_answer, "results": results}


def _summarize_node(state: RagState, config: RunnableConfig) -> dict:
    jobs.check(config)
    runtime = _cfg_runtime(config)
    task_answer, results, err, err_status = run_summarize_documents(
        runtime.get("documents") or [],
        runtime.get("passages") or [],
        runtime.get("sources") or [],
        runtime.get("tokens") or [],
        TASK_STOPWORDS,
    )
    if err is not None:
        return {"error": err.get("error", "Summarization failed."), "status_code": err_status}
    model_used = None
    if results and results[0].get("provider") == "LLM Summary":
        lu = get_last_used_models().get("text_gen")
        if lu:
            model_used = {"role": "text_gen", "provider": lu["provider"], "model": lu["model"]}
    return {"task_answer": task_answer, "results": results, "model_used": model_used}


def _external_tools_node(state: RagState, config: RunnableConfig) -> dict:
    jobs.check(config)
    query = state.get("query") or ""
    passages_count = int(state.get("passages_count") or 0)
    results = list(state.get("results") or [])
    web_status = ""
    wiki_status = ""
    arxiv_status = ""

    if state.get("use_web"):
        web_items, provider = web_search(query)
        web_results = []
        for index, item in enumerate(web_items):
            url = item.get("url") or ""
            content = item.get("content") or ""
            if urlparse(url).scheme not in {"http", "https"} or not content.strip():
                continue
            web_results.append(
                {
                    "id": passages_count + index + 1,
                    "text": content[:1800],
                    "source": item.get("title") or url,
                    "url": url,
                    "provider": provider,
                    "score": round(float(item.get("score") or 0), 3),
                }
            )
        web_status = f"Web search: {provider} · {len(web_results)} sources"
        results.extend(web_results)

    if state.get("use_wiki"):
        wiki_items, wiki_provider = wikipedia_search(query)
        wiki_results = []
        base_id = passages_count + len([r for r in results if r.get("url")])
        for index, item in enumerate(wiki_items):
            wiki_results.append(
                {
                    "id": base_id + index + 1,
                    "text": item["content"],
                    "source": item["title"],
                    "url": item["url"],
                    "provider": wiki_provider,
                    "score": 0.0,
                }
            )
        wiki_status = f"Wikipedia: {wiki_provider} · {len(wiki_results)} sources"
        results.extend(wiki_results)

    if state.get("use_arxiv"):
        arxiv_items, arxiv_provider = arxiv_search(query)
        arxiv_results = []
        base_id = passages_count + len([r for r in results if r.get("url")])
        for index, item in enumerate(arxiv_items):
            arxiv_results.append(
                {
                    "id": base_id + index + 1,
                    "text": item["content"],
                    "source": item["title"],
                    "url": item["url"],
                    "provider": arxiv_provider,
                    "score": 0.0,
                }
            )
        arxiv_status = f"ArXiv: {arxiv_provider} · {len(arxiv_results)} papers"
        results.extend(arxiv_results)

    stages = list(state.get("hybrid_stages") or [])
    reranker_used = state.get("reranker_used") or "none"

    # Re-fuse doc hits + external web/wiki/arxiv results through the global RRF + Rerank pipeline.
    if (state.get("use_web") or state.get("use_wiki") or state.get("use_arxiv")) and state.get("task") not in ("compare", "summarize"):
        doc_items = [r for r in results if not r.get("url")]
        ext_items = [r for r in results if r.get("url")]
        if ext_items:
            fused = fuse_and_rerank(query, [doc_items, ext_items], top_k=12)
            results = []
            for idx, item in enumerate(fused["items"], start=1):
                score_val = item.get("rerank_score")
                if score_val is None:
                    score_val = item.get("rrf_score")
                if score_val is None:
                    score_val = item.get("score") or 0.0
                row = dict(item)
                row["score"] = round(float(score_val), 4)
                if not row.get("id"):
                    row["id"] = idx
                results.append(row)
            stages.extend([f"ext_fuse:{len(ext_items)}", *fused["stages"]])
            reranker_used = fused["reranker_used"]

    return {
        "results": results,
        "web_status": web_status,
        "wiki_status": wiki_status,
        "arxiv_status": arxiv_status,
        "hybrid_stages": stages,
        "reranker_used": reranker_used,
    }


def _route_after_task(state: RagState) -> str:
    return "end" if state.get("error") else "external_tools"


def _finalize_node(state: RagState, config: RunnableConfig) -> dict:
    jobs.check(config)
    runtime = _cfg_runtime(config)
    started = float(runtime.get("started") or time.perf_counter())
    query = state.get("query") or ""
    results = state.get("results") or []
    use_web = bool(state.get("use_web"))
    use_wiki = bool(state.get("use_wiki"))
    use_arxiv = bool(state.get("use_arxiv"))

    if use_web or use_wiki or use_arxiv:
        document_matches = [result for result in results if not result.get("url")]
        web_matches = [result for result in results if result.get("url")]
        selected = [*document_matches[:1], *web_matches[:2]] if document_matches else web_matches[:2]
        answer = "\n\n".join(
            f"{concise_excerpt(result['text'])} [{result['id']}: {result['source']}]" for result in selected
        )
    else:
        answer = "\n\n".join(f"{result['text']} [{result['id']}: {result['source']}]" for result in results[:2])

    answer = answer or "No matching evidence was found in the selected documents."
    if state.get("task_answer") is not None:
        answer = state["task_answer"] or answer
    if use_web and not any(result.get("url") for result in results):
        message = (
            "Web search is temporarily unavailable. Search returned no usable sources or reached its public quota. "
            "Please try again later."
        )
        answer = f"{answer}\n\n{message}" if results else message

    if state.get("task") == "research":
        answer = build_research_brief(query, results, runtime.get("research_options"))

    model_used = state.get("model_used")
    if not state.get("task") and is_code_request(query):
        if get_available_providers("text_gen"):
            try:
                answer = synthesize_code_response(query, results)
                lu = get_last_used_models().get("text_gen")
                if lu:
                    model_used = {"role": "text_gen", "provider": lu["provider"], "model": lu["model"]}
            except Exception:
                logging.getLogger(__name__).exception("Structured code response synthesis failed")
                answer = "Code generation is temporarily unavailable. Retrieved evidence follows.\n\n" + answer
            jobs.check(config)
        else:
            answer = "Code generation requires a configured text model. Retrieved evidence follows.\n\n" + answer

    input_tokens = math.ceil((len(query) + sum(len(result["text"]) for result in results)) / 4)
    output_tokens = math.ceil(len(answer) / 4)
    usage = {"input_tokens": input_tokens, "output_tokens": output_tokens, "estimated": True}
    return {
        "answer": answer,
        "usage": usage,
        "model_used": model_used,
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        "status_code": 200,
    }


def _build_rag_graph():
    builder = StateGraph(RagState)
    builder.add_node("prepare", _validate_and_chunk)
    builder.add_node("bm25_retrieve", _bm25_retrieve_node)
    builder.add_node("compare_node", _compare_node)
    builder.add_node("summarize_node", _summarize_node)
    builder.add_node("external_tools", _external_tools_node)
    builder.add_node("finalize", _finalize_node)

    builder.add_edge(START, "prepare")
    builder.add_conditional_edges(
        "prepare",
        _route_after_prepare,
        {"bm25_retrieve": "bm25_retrieve", "end": END},
    )
    builder.add_conditional_edges(
        "bm25_retrieve",
        _route_after_retrieve,
        {
            "compare_node": "compare_node",
            "summarize_node": "summarize_node",
            "external_tools": "external_tools",
        },
    )
    builder.add_conditional_edges(
        "compare_node", _route_after_task, {"external_tools": "external_tools", "end": END}
    )
    builder.add_conditional_edges(
        "summarize_node", _route_after_task, {"external_tools": "external_tools", "end": END}
    )
    builder.add_edge("external_tools", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=get_checkpointer())


rag_graph_app = _build_rag_graph()


def run_rag_graph(data: dict, thread_id: Optional[str] = None) -> Tuple[Dict[str, Any], int]:
    """Execute the checkpointed LangGraph RAG workflow and return (payload, status_code)."""
    tid = (
        thread_id.strip()
        if isinstance(thread_id, str) and thread_id.strip()
        else (
            data.get("thread_id").strip()
            if isinstance(data, dict) and isinstance(data.get("thread_id"), str) and data.get("thread_id").strip()
            else f"rag-{uuid4().hex[:12]}"
        )
    )
    config: RunnableConfig = {
        "configurable": {
            "thread_id": tid,
            "_runtime": {"raw_data": data},
        }
    }
    final = rag_graph_app.invoke({"thread_id": tid}, config=config)
    jobs.check(config)
    if final.get("error"):
        return {"error": final["error"], "thread_id": tid}, int(final.get("status_code") or 400)
    return {
        "thread_id": tid,
        "answer": final.get("answer", ""),
        "results": final.get("results", []),
        "usage": final.get("usage", {}),
        "task": final.get("task"),
        "latency_ms": final.get("latency_ms", 0.0),
        "model_used": final.get("model_used"),
        "hybrid_stages": final.get("hybrid_stages") or [],
        "reranker_used": final.get("reranker_used") or "none",
        "web_status": final.get("web_status", ""),
        "wiki_status": final.get("wiki_status", ""),
        "arxiv_status": final.get("arxiv_status", ""),
    }, 200


def stream_rag_graph(data: dict, thread_id: Optional[str] = None) -> Iterator[Tuple[str, dict]]:
    """Yield (node_name, update_dict) events while executing the checkpointed RAG graph."""
    tid = (
        thread_id.strip()
        if isinstance(thread_id, str) and thread_id.strip()
        else f"rag-{uuid4().hex[:12]}"
    )
    config: RunnableConfig = {
        "configurable": {
            "thread_id": tid,
            "_runtime": {"raw_data": data},
        }
    }
    for event in rag_graph_app.stream({"thread_id": tid}, config=config, stream_mode="updates"):
        if isinstance(event, dict):
            for node_name, update in event.items():
                yield node_name, update if isinstance(update, dict) else {}
