import os
from dataclasses import dataclass

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA_DIR = os.path.join(BASE_DIR, "data")


@dataclass(frozen=True)
class Settings:
    # Konfigurasi Celery & Redis
    broker_url: str = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
    result_backend: str = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")
    celery_timezone: str = os.getenv("CELERY_TIMEZONE", "Asia/Singapore")

    # Konfigurasi CORS FastAPI
    cors_allow_origins_raw: str = os.getenv(
        "CORS_ALLOW_ORIGINS",
        "http://38.101.58.62:20144,http://localhost:30080,http://127.0.0.1:30080,http://localhost:5173,http://127.0.0.1:5173",
    )

    # Konfigurasi penyimpanan lokal & state JSON
    data_dir: str = os.getenv("PIPELINE_DATA_DIR", DEFAULT_DATA_DIR)

    # Konfigurasi ChromaDB & Ollama embedding
    chroma_persist_dir: str = os.getenv(
        "CHROMA_PERSIST_DIR",
        os.path.join(DEFAULT_DATA_DIR, "chroma"),
    )
    chroma_collection: str = os.getenv("CHROMA_COLLECTION", "genai_rag_chunks")
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
    embed_model: str = os.getenv("EMBED_MODEL", "nomic-embed-text")
    embed_dim: int = int(os.getenv("EMBED_DIM", "768"))

    @property
    def state_file(self) -> str:
        return os.path.join(self.data_dir, "pipeline_state.json")

    @property
    def cors_allow_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.cors_allow_origins_raw.split(",")
            if origin.strip()
        ]


settings = Settings()
