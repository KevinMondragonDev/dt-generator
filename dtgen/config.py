"""Configuración por variables de entorno (12-factor). Ver .env.example."""
import os
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _env(nombre: str, defecto: str) -> str:
    return os.environ.get(f"DTGEN_{nombre}", defecto)


def _bool(valor: str) -> bool | None:
    v = valor.strip().lower()
    return None if v in ("", "none", "auto") else v in ("1", "true", "si", "sí", "yes")


@dataclass
class Ajustes:
    # LLM: ollama | openai | simulado
    llm_backend: str = field(default_factory=lambda: _env("LLM_BACKEND", "ollama"))
    llm_url: str = field(default_factory=lambda: _env("LLM_URL", "http://localhost:11434"))
    llm_api_key: str = field(default_factory=lambda: _env("LLM_API_KEY", ""))
    modelo_extraccion: str = field(default_factory=lambda: _env("MODELO_EXTRACCION", "qwen3:4b"))
    modelo_decision: str = field(default_factory=lambda: _env("MODELO_DECISION", "qwen3:4b"))
    modelo_redaccion: str = field(default_factory=lambda: _env("MODELO_REDACCION", "qwen3:4b"))
    temperatura: float = field(default_factory=lambda: float(_env("TEMPERATURA", "0.1")))
    num_ctx: int = field(default_factory=lambda: int(_env("NUM_CTX", "6144")))
    think: bool | None = field(default_factory=lambda: _bool(_env("THINK", "false")))
    num_gpu: int | None = field(default_factory=lambda: int(v) if (v := _env("NUM_GPU", "").strip()) else None)
    reintentos: int = field(default_factory=lambda: int(_env("REINTENTOS", "3")))
    chunk_chars: int = field(default_factory=lambda: int(_env("CHUNK_CHARS", "1500")))
    rag_top_k: int = field(default_factory=lambda: int(_env("RAG_TOP_K", "3")))

    # RAG: bm25 | qdrant
    recuperador: str = field(default_factory=lambda: _env("RECUPERADOR", "bm25"))
    qdrant_url: str = field(default_factory=lambda: _env("QDRANT_URL", "http://localhost:6333"))
    embeddings_url: str = field(default_factory=lambda: _env("EMBEDDINGS_URL", _env("LLM_URL", "http://localhost:11434")))
    embeddings_modelo: str = field(default_factory=lambda: _env("EMBEDDINGS_MODELO", "bge-m3"))

    # Cola de trabajos: local (hilos en la API) | redis (workers escalables)
    cola: str = field(default_factory=lambda: _env("COLA", "local"))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL", "redis://localhost:6379/0"))
    hilos: int = field(default_factory=lambda: int(_env("HILOS", "1")))

    # Rutas y API
    conocimiento_dir: str = field(default_factory=lambda: _env("CONOCIMIENTO_DIR", str(RAIZ / "conocimiento")))
    datos_dir: str = field(default_factory=lambda: _env("DATOS_DIR", str(RAIZ / "datos")))
    api_key: str = field(default_factory=lambda: _env("API_KEY", ""))  # vacío = sin autenticación (solo local)
    max_mb: int = field(default_factory=lambda: int(_env("MAX_MB", "10")))

    def modelos(self) -> dict[str, str]:
        return {"extraccion": self.modelo_extraccion, "decision": self.modelo_decision,
                "redaccion": self.modelo_redaccion}
