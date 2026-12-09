import hashlib
import logging
import math
import os
import time
from typing import Any, Dict, List, Optional

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
os.environ.setdefault("POSTHOG_DISABLED", "1")

import chromadb
from chromadb.config import Settings
import ollama

from app.config import settings

logger = logging.getLogger(__name__)

_chroma_client: Optional[chromadb.PersistentClient] = None
_ollama_client: Optional[ollama.Client] = None


def _noop(*args: Any, **kwargs: Any) -> None:
    return None


def _patch_chroma_telemetry(client: Any = None) -> None:
    """Mematikan telemetry capture ChromaDB/PostHog sebelum dan sesudah inisialisasi client."""
    for mod_path in (
        "chromadb.telemetry.posthog",
        "chromadb.telemetry.product.posthog",
    ):
        try:
            mod = __import__(mod_path, fromlist=["Posthog"])
            if hasattr(mod, "Posthog"):
                mod.Posthog.capture = _noop
        except Exception:
            pass

    try:
        import posthog

        posthog.disabled = True
        posthog.capture = _noop
        if hasattr(posthog, "Posthog"):
            posthog.Posthog.capture = _noop
    except Exception:
        pass

    if client is not None:
        for attr in ("_telemetry_client", "telemetry_client"):
            tel = getattr(client, attr, None)
            if tel is not None:
                for method_name in ("capture", "_send", "flush"):
                    if hasattr(tel, method_name):
                        try:
                            setattr(tel, method_name, _noop)
                        except Exception:
                            pass


_patch_chroma_telemetry()


def get_chroma_client() -> chromadb.PersistentClient:
    global _chroma_client
    if _chroma_client is None:
        _patch_chroma_telemetry()
        os.makedirs(settings.chroma_persist_dir, exist_ok=True)
        chroma_settings = Settings(anonymized_telemetry=False)
        _chroma_client = chromadb.PersistentClient(
            path=settings.chroma_persist_dir,
            settings=chroma_settings,
        )
        _patch_chroma_telemetry(_chroma_client)
    return _chroma_client


def get_ollama_client() -> ollama.Client:
    global _ollama_client
    if _ollama_client is None:
        timeout = float(os.getenv("OLLAMA_TIMEOUT", "30.0"))
        _ollama_client = ollama.Client(
            host=settings.ollama_base_url,
            timeout=timeout,
        )
    return _ollama_client


def get_collection():
    """Mengambil atau membuat koleksi utama ChromaDB."""
    client = get_chroma_client()
    _patch_chroma_telemetry(client)
    col = client.get_or_create_collection(name=settings.chroma_collection)
    _patch_chroma_telemetry(client)
    return col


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
        _patch_chroma_telemetry(client)

    return collection


def _extract_embeddings(resp: Any) -> List[List[float]]:
    if resp is None:
        return []
    if isinstance(resp, dict):
        emb = resp.get("embeddings")
    else:
        emb = getattr(resp, "embeddings", None)
    return list(emb) if emb else []


def _call_ollama_embed(client: ollama.Client, texts: List[str]) -> List[List[float]]:
    """Memanggil endpoint /api/embed (dengan fallback ke /api/embeddings jika 404)."""
    try:
        resp = client.embed(model=settings.embed_model, input=texts)
        embeddings = _extract_embeddings(resp)
        if len(embeddings) == len(texts) and len(embeddings[0]) > 0:
            return embeddings
    except Exception as exc:
        if "404" not in str(exc):
            raise
        legacy_vectors: List[List[float]] = []
        for item in texts:
            r = client.embeddings(model=settings.embed_model, prompt=item)
            vec = r.get("embedding") if isinstance(r, dict) else getattr(r, "embedding", None)
            if not vec:
                raise ValueError("Respons legacy /api/embeddings kosong.")
            legacy_vectors.append(list(vec))
        return legacy_vectors

    raise ValueError("Respons embedding Ollama tidak sesuai jumlah/dimensi input.")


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
    """Menghasilkan vector embedding via Ollama dengan retry ringan & fallback deterministik."""
    if not texts:
        return [], "none"

    max_retries = int(os.getenv("OLLAMA_MAX_RETRIES", "2"))
    last_exc: Optional[Exception] = None

    for attempt in range(1, max_retries + 1):
        try:
            client = get_ollama_client()
            embeddings = _call_ollama_embed(client, texts)
            return embeddings, f"ollama:{settings.embed_model}"
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries:
                time.sleep(0.4 * attempt)

    logger.warning(
        "Gagal memanggil Ollama (%s) di %s setelah %d percobaan: %s",
        settings.embed_model,
        settings.ollama_base_url,
        max_retries,
        last_exc,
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
    total_count = collection.count()
    if total_count == 0:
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

    n_results = max(1, min(top_k, total_count))
    res = collection.query(
        query_embeddings=query_vecs,
        n_results=n_results,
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
