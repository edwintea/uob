from contextlib import asynccontextmanager
from typing import List
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
import ollama

from app.config import settings
from app.repositories.product_repo import ProductVectorRepository
from app.routers import api_router
from app.routers.products import configure_product_router
from app.services.product_search import ProductSearchService


def _build_embed_fn():
    ollama_host = getattr(settings, "ollama_base_url", None) or getattr(
        settings, "ollama_host", "http://ollama:11434"
    )
    model_name = getattr(settings, "embedding_model", "nomic-embed-text")
    client = ollama.Client(host=ollama_host)

    def embed_fn(texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        vectors: List[List[float]] = []
        for text in texts:
            resp = client.embeddings(model=model_name, prompt=text)
            vectors.append(resp["embedding"])
        return vectors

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
    # Sesuaikan argumen __init__ ProductSearchService kamu jika berbeda (misal repo=product_repo)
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
