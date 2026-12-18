from contextlib import asynccontextmanager
import hashlib
import math
import os
from typing import List

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app.config import settings
from app.repositories.product_repo import ProductVectorRepository
from app.routers import api_router
from app.routers.products import configure_product_router
from app.services.product_search import ProductSearchService


def _resolve_embedding_dim() -> int:
    for attr in ("embedding_dim", "vector_dim", "chroma_embedding_dim"):
        val = getattr(settings, attr, None)
        if isinstance(val, int) and val > 0:
            return val
    env_val = os.getenv("EMBEDDING_DIM", "").strip()
    if env_val.isdigit() and int(env_val) > 0:
        return int(env_val)
    return 768


def _local_deterministic_vector(text: str, dim: int) -> List[float]:
    normalized_text = (text or "").strip()
    vec: List[float] = []
    counter = 0

    while len(vec) < dim:
        digest = hashlib.sha256(f"{counter}:{normalized_text}".encode("utf-8")).digest()
        for offset in range(0, len(digest), 4):
            if len(vec) >= dim:
                break
            chunk = int.from_bytes(digest[offset : offset + 4], "big", signed=False)
            vec.append((chunk / 2147483647.5) - 1.0)
        counter += 1

    norm = math.sqrt(sum(val * val for val in vec))
    if norm == 0.0:
        return [0.0] * dim
    return [val / norm for val in vec]


def _build_embed_fn():
    dim = _resolve_embedding_dim()

    def embed_fn(texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        return [_local_deterministic_vector(text, dim=dim) for text in texts]

    return embed_fn


@asynccontextmanager
async def lifespan(app: FastAPI):
    persist_dir = getattr(settings, "chroma_persist_dir", None) or getattr(
        settings, "persist_dir", "/data/chroma"
    )
    embed_fn = _build_embed_fn()

    product_repo = ProductVectorRepository(
        persist_dir=persist_dir,
        embed_fn=embed_fn,
        collection_name="nhp_products",
    )
    search_service = ProductSearchService(product_repo)

    configure_product_router(product_repo, search_service)
    app.state.product_repo = product_repo
    app.state.product_search = search_service

    yield

    configure_product_router(None, None)
    app.state.product_repo = None
    app.state.product_search = None


app = FastAPI(
    title="Enterprise GenAI Data Integration & Preparation API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")
