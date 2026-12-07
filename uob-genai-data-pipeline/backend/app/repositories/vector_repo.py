import hashlib
import logging
import math
import os
from typing import Any, Dict, List, Optional

import chromadb
import ollama

from app.config import settings

logger = logging.getLogger(__name__)

_chroma_client: Optional[chromadb.PersistentClient] = None
_ollama_client: Optional[ollama.Client] = None


def get_chroma_client() -> chromadb.PersistentClient:
    global _chroma_client
    if _chroma_client is None:
        os.makedirs(settings.chroma_persist_dir, exist_ok=True)
        _chroma_client = chromadb.PersistentClient(path=settings.chroma_persist_dir)
    return _chroma_client


def get_ollama_client() -> ollama.Client:
    global _ollama_client
    if _ollama_client is None:
        _ollama_client = ollama.Client(host=settings.ollama_base_url)
    return _ollama_client


def get_collection():
    """Mengambil atau membuat koleksi utama ChromaDB."""
    client = get_chroma_client()
    return client.get_or_create_collection(name=settings.chroma_collection)


def _get_existing_collection_dim(collection: Any) -> Optional[int]:
    """Mendeteksi dimensi vektor koleksi yang sudah terisi jika tersedia."""
    if collection.count() == 0:
        return None
    sample = collection.peek(limit=1)
    embeddings = (
        sample.get("embeddings")
        if isinstance(sample, dict)
        else getattr(sample, "embeddings", None)
    )
    if embeddings is not None and len(embeddings) > 0 and len(embeddings[0]) > 0:
        return len(embeddings[0])
    return None


def _ensure_collection_for_dim(target_dim: int):
    """Memastikan koleksi cocok dengan target_dim; recreate jika dimensi berbeda."""
    client = get_chroma_client()
    collection = get_collection()
    existing_dim = _get_existing_collection_dim(collection)

    if existing_dim is not None and existing_dim != target_dim:
        logger.warning(
            "Dimensi koleksi '%s' (%d) tidak cocok dengan embedding (%d). Recreate koleksi.",
            settings.chroma_collection,
            existing_dim,
            target_dim,
        )
        client.delete_collection(name=settings.chroma_collection)
        collection = client.create_collection(name=settings.chroma_collection)

    return collection


def _extract_embeddings(resp: Any) -> List[List[float]]:
    if resp is None:
        return []
    if isinstance(resp, dict):
        emb = resp.get("embeddings")
    else:
        emb = getattr(resp, "embeddings", None)
    return list(emb) if emb else []


def _fallback_embedding(text: str, dim: int = settings.embed_dim) -> List[float]:
    """Fallback vektor deterministik (default 768-d) jika Ollama belum tersedia."""
    vec = [0.0] * dim
    tokens = text.lower().split() or ["empty"]
    for idx, tok in enumerate(tokens):
        digest = hashlib.sha256(f"{idx}:{tok}".encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[bucket] += sign * (1.0 + (digest[5] / 255.0))
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def embed_texts(texts: List[str]) -> tuple[List[List[float]], str]:
    """Menghasilkan vector embedding via Ollama dengan fallback deterministik berdimensi embed_dim."""
    if not texts:
        return [], "none"
    try:
        client = get_ollama_client()
        resp = client.embed(model=settings.embed_model, input=texts)
        embeddings = _extract_embeddings(resp)
        if len(embeddings) == len(texts) and len(embeddings[0]) > 0:
            return embeddings, f"ollama:{settings.embed_model}"
        logger.warning("Respons embedding Ollama tidak sesuai jumlah/dimensi input.")
    except Exception as exc:
        logger.warning(
            "Gagal memanggil Ollama (%s) di %s: %s",
            settings.embed_model,
            settings.ollama_base_url,
            exc,
        )

    return [_fallback_embedding(t, dim=settings.embed_dim) for t in texts], "local-hash-fallback"


def upsert_chunks_to_vectordb(job_id: str, chunks: List[Dict[str, Any]]) -> dict:
    """Menyelaraskan dimensi koleksi, menghapus chunk lama milik job_id, lalu menyimpan embedding baru."""
    if not chunks:
        collection = get_collection()
        existing = collection.get(where={"job_id": job_id})
        if existing and existing.get("ids"):
            collection.delete(ids=existing["ids"])
        return {"indexed_count": 0, "embedding_provider": "none", "vector_dim": 0}

    texts = [c["text"] for c in chunks]
    embeddings, provider = embed_texts(texts)
    vector_dim = len(embeddings[0]) if embeddings else 0

    collection = _ensure_collection_for_dim(vector_dim)

    existing = collection.get(where={"job_id": job_id})
    if existing and existing.get("ids"):
        collection.delete(ids=existing["ids"])

    ids = [c["chunk_id"] for c in chunks]
    metadatas = [
        {
            "job_id": c["job_id"],
            "document_title": c["document_title"],
            "domain": c["domain"],
            "source_system": c["source_system"],
            "target_system": c["metadata"].get("target_system", "GENAI_RAG_STORE"),
            "source_type": c["metadata"].get("source_type", "POLICY_DOC"),
            "chunk_index": int(c["chunk_index"]),
            "word_count": int(c["metadata"].get("word_count", 0)),
            "dq_score": float(c["metadata"].get("dq_score", 0.0)),
            "embedding_provider": provider,
        }
        for c in chunks
    ]

    collection.upsert(
        ids=ids,
        embeddings=embeddings,
        documents=texts,
        metadatas=metadatas,
    )

    return {
        "indexed_count": len(ids),
        "embedding_provider": provider,
        "vector_dim": vector_dim,
    }


def search_vectors(
    query: str,
    top_k: int = 3,
    domain: Optional[str] = None,
    job_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Mencari chunk paling relevan di ChromaDB berdasarkan kemiripan vektor + filter metadata."""
    collection = get_collection()
    if collection.count() == 0:
        return []

    query_vecs, _ = embed_texts([query])
    existing_dim = _get_existing_collection_dim(collection)
    if existing_dim is not None and query_vecs and len(query_vecs[0]) != existing_dim:
        logger.warning(
            "Dimensi query embedding (%d) tidak cocok dengan koleksi (%d).",
            len(query_vecs[0]),
            existing_dim,
        )
        return []

    where_clauses = []
    if domain and domain != "ALL":
        where_clauses.append({"domain": domain})
    if job_id:
        where_clauses.append({"job_id": job_id})

    where_filter = None
    if len(where_clauses) == 1:
        where_filter = where_clauses[0]
    elif len(where_clauses) > 1:
        where_filter = {"$and": where_clauses}

    res = collection.query(
        query_embeddings=query_vecs,
        n_results=top_k,
        where=where_filter,
    )

    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    ids = (res.get("ids") or [[]])[0]
    distances = (res.get("distances") or [[]])[0]

    matches = []
    for cid, doc, meta, dist in zip(ids, docs, metas, distances):
        matches.append(
            {
                "chunk_id": cid,
                "text": doc,
                "distance": round(float(dist), 4),
                "metadata": meta,
            }
        )
    return matches
