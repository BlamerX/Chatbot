"""Hosted embedding API helpers for QueryLab (Render-Free safe, zero PyTorch)."""

from backend.embeddings.client import embed_texts, get_embedding_config

__all__ = ["embed_texts", "get_embedding_config"]
