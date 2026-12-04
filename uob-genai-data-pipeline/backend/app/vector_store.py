import hashlib
import logging
import math
import os
from typing import Any, Dict, List, Optional

import chromadb
import ollama

logger = logging.getLogger(__name__)

CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "/app/data/chroma")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
COLLECTION_NAME = os.getenv("CHROMA_COLLECTION", "genai_rag_chunks")
NOMIC_EMBED_DIM = int(os.getenv("EMBED_DIM", "768"))

os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
_chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
_ollama_client = ollama.Client(host=OLLAMA_BASE_URL)


def get_collection():
    """Mengambil atau membuat koleksi utama ChromaDB."""
    return _chroma_client.get_or_create_collection(name=COLLECTION_NAME)


def _get_existing_collection_dim(collection: Any) -> Optional[int]:
    """Mendeteksi dimensi vektor koleksi yang sudah terisi jika tersedia."""
    if collection.count() == 0:
        return None
    sample = collection.peek(limit=1)
    embeddings = sample.get("embeddings") if isinstance(sample, dict) else getattr(sample, "embeddings", None)
    if embeddings is not None and len(embeddings) > 0 and len(embeddings[0]) > 0:
        return len(embeddings[0])
    return None


def _ensure_collection_for_dim(target_dim: int):
    """Memastikan koleksi cocok dengan target_dim; recreate jika dimensi berbeda."""
    collection = get_collection()
    existing_dim = _get_existing_collection_dim(collection)

    if existing_dim is not None and existing_dim != target_dim:
        logger.warning(
            "Dimensi koleksi '%s' (%d) tidak cocok dengan embedding (%d). Recreate koleksi.",
            COLLECTION_NAME,
            existing_dim,
            target_dim,
        )
        _chroma_client.delete_collection(name=COLLECTION_NAME)
        collection = _chroma_client.create_collection(name=COLLECTION_NAME)

    return collection


def _extract_embeddings(resp: Any) -> List[List[float]]:
    if resp is None:
        return []
    if isinstance(resp, dict):
        emb = resp.get("embeddings")
    else:
        emb = getattr(resp, "embeddings", None)
    return list(emb) if emb else []


def _fallback_embedding(text: str, dim: int = NOMIC_EMBED_DIM) -> List[float]:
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
    """Menghasilkan vector embedding via Ollama dengan fallback deterministik berdimensi NOMIC_EMBED_DIM."""
    if not texts:
        return [], "none"
    try:
        resp = _ollama_client.embed(model=EMBED_MODEL, input=texts)
        embeddings = _extract_embeddings(resp)
        if len(embeddings) == len(texts) and len(embeddings[0]) > 0:
            return embeddings, f"ollama:{EMBED_MODEL}"
        logger.warning("Respons embedding Ollama tidak sesuai jumlah/dimensi input.")
    except Exception as exc:
        logger.warning("Gagal memanggil Ollama (%s) di %s: %s", EMBED_MODEL, OLLAMA_BASE_URL, exc)

    return [_fallback_embedding(t, dim=NOMIC_EMBED_DIM) for t in texts], "local-hash-fallback"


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

    # Sesuaikan koleksi sebelum menghapus/menulis data agar tidak gagal karena mismatch dimensi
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
