from typing import Any, Dict, List, Optional
import chromadb

from app.models.product import ProductChunk

PRODUCT_RECORD_KIND = "NHP_PRODUCT"


def _with_product_kind(where_filter: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    kind_clause: Dict[str, Any] = {"record_kind": {"$eq": PRODUCT_RECORD_KIND}}
    if not where_filter:
        return kind_clause
    return {"$and": [kind_clause, where_filter]}


class ProductVectorRepository:
    def __init__(
        self,
        persist_dir: str,
        embed_fn,
        collection_name: str = "nhp_products",
    ) -> None:
        self.client = chromadb.PersistentClient(path=persist_dir)
        self.collection = self.client.get_or_create_collection(name=collection_name)
        self.embed_fn = embed_fn

    def upsert_product_chunks(self, sku: str, chunks: List[ProductChunk]) -> int:
        """Menghapus chunk NHP_PRODUCT lama milik SKU lalu memasukkan chunk terbaru secara idempoten."""
        if not chunks:
            return 0

        try:
            self.collection.delete(
                where={
                    "$and": [
                        {"sku": {"$eq": sku}},
                        {"record_kind": {"$eq": PRODUCT_RECORD_KIND}},
                    ]
                }
            )
        except Exception:
            # Aman diabaikan bila SKU belum pernah ada di koleksi
            pass

        texts = [c.text for c in chunks]
        embeddings = self.embed_fn(texts)

        metadatas: List[Dict[str, Any]] = []
        for chunk in chunks:
            meta = dict(chunk.metadata or {})
            meta["record_kind"] = PRODUCT_RECORD_KIND
            meta["sku"] = chunk.sku
            metadatas.append(meta)

        self.collection.upsert(
            ids=[c.chunk_id for c in chunks],
            documents=texts,
            embeddings=embeddings,
            metadatas=metadatas,
        )
        return len(chunks)

    def get_chunks_by_sku(self, sku: str) -> List[Dict[str, Any]]:
        """Mengambil seluruh chunk NHP_PRODUCT milik satu SKU (untuk fitur compare antar-model)."""
        res = self.collection.get(
            where={
                "$and": [
                    {"sku": {"$eq": sku}},
                    {"record_kind": {"$eq": PRODUCT_RECORD_KIND}},
                ]
            },
            include=["documents", "metadatas"],
        )
        docs = res.get("documents") or []
        metas = res.get("metadatas") or []
        ids = res.get("ids") or []

        items: List[Dict[str, Any]] = []
        for idx, chunk_id in enumerate(ids):
            items.append({
                "chunk_id": chunk_id,
                "document": docs[idx] if idx < len(docs) else "",
                "metadata": metas[idx] if idx < len(metas) else {},
            })
        return items

    def search(
        self,
        query: str,
        top_k: int = 5,
        where_filter: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Menjalankan vector search khusus record_kind=NHP_PRODUCT dengan metadata filter opsional."""
        total_count = self.collection.count()
        if total_count == 0:
            return []

        n_results = min(max(top_k * 3, 1), total_count)
        combined_where = _with_product_kind(where_filter)
        query_embedding = self.embed_fn([query])[0]

        try:
            raw = self.collection.query(
                query_embeddings=[query_embedding],
                n_results=n_results,
                where=combined_where,
                include=["documents", "metadatas", "distances"],
            )
        except Exception:
            return []

        ids = (raw.get("ids") or [[]])[0]
        docs = (raw.get("documents") or [[]])[0]
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]

        results: List[Dict[str, Any]] = []
        for idx, chunk_id in enumerate(ids):
            results.append({
                "chunk_id": chunk_id,
                "document": docs[idx] if idx < len(docs) else "",
                "metadata": metas[idx] if idx < len(metas) else {},
                "distance": dists[idx] if idx < len(dists) else None,
            })
        return results
