from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import model_validator
from pathlib import Path
from dotenv import load_dotenv
import os
import secrets
import logging
from typing import List

load_dotenv()

logger = logging.getLogger("CONFIG")

BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_DIR = BASE_DIR / "models"

PREFERRED_MODELS = [
    "qwen2.5-3b-instruct-q4_k_m.gguf",
    "qwen2.5-7b-instruct-q4_k_m.gguf",
    "Llama-3.2-3B-Instruct-Q8_0.gguf",
]


def _get_or_create_secure_secret(base_dir: Path) -> str:
    """Retrieve SECRET_KEY from env or persist a 256-bit random key in data/.secret_key."""
    env_secret = os.getenv("SECRET_KEY", "").strip()
    if env_secret and env_secret != "libre_library_secure_key_2025":
        return env_secret

    secret_file = base_dir / "data" / ".secret_key"
    if secret_file.exists():
        try:
            stored = secret_file.read_text(encoding="utf-8").strip()
            if stored and stored != "libre_library_secure_key_2025":
                return stored
        except Exception as exc:
            logger.warning("Could not read secret key file %s: %s", secret_file, exc)

    new_secret = secrets.token_urlsafe(32)
    try:
        secret_file.parent.mkdir(parents=True, exist_ok=True)
        secret_file.write_text(new_secret, encoding="utf-8")
        logger.info("Generated and stored new instance-specific encryption key.")
    except Exception as exc:
        logger.warning("Failed to persist secret key to %s: %s", secret_file, exc)
    return new_secret


class Settings(BaseSettings):
    """Single source of truth for Libre-Library configuration (AR6)."""

    # --- APP & AUTH CONFIGURATION ---
    PROJECT_NAME: str = "Libre Library"
    VERSION: str = "2.0.0"
    SECRET_KEY: str = ""
    JWT_SECRET: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    UI_THEME_COLOR: str = "#4f46e5"
    PORT: int = 8080
    FORWARDED_ALLOW_IPS: str = "127.0.0.1,::1"
    SESSION_HTTPS_ONLY: bool = False
    DEBUG: bool = False
    RELOAD: bool = False
    AUTO_INDEX_ON_STARTUP: bool = False
    AI_WARMUP_ON_STARTUP: bool = False
    LOCAL_LLM_THREADS: int = 4
    LOCAL_LLM_BATCH_THREADS: int = 4
    CORS_ALLOWED_ORIGINS: str = "http://localhost:8080,http://127.0.0.1:8080"

    # --- DATABASE CONFIGURATION ---
    MONGO_URI: str = "mongodb://localhost:27017"
    DB_NAME: str = "libre_library_db"

    # --- PATHS ---
    BASE_DIR: Path = BASE_DIR
    BOOKS_DIR: Path = BASE_DIR / "E-Books"
    BOOKS_INFO_DIR: Path = BASE_DIR / "data" / "books"
    MODEL_DIR: Path = MODEL_DIR
    MODEL_FILENAME: str = ""
    CHROMA_PATH: Path = BASE_DIR / "data" / "chroma_db"
    VERBOSE: bool = False

    # --- HARDWARE & CONTEXT LIMITS ---
    GPU_LAYERS: int = -1
    CONTEXT_WINDOW: int = 4096
    BATCH_SIZE: int = 512

    # --- DETERMINISTIC RAG & HYBRID SEARCH CONSTANTS ---
    LLM_TEMPERATURE: float = 0.05
    LLM_TOP_P: float = 0.90
    LLM_REPEAT_PENALTY: float = 1.15
    RAG_MAX_DISTANCE: float = 0.90
    EMBEDDING_MODEL_NAME: str = "all-MiniLM-L6-v2"
    EMBEDDING_MODEL_PATH: str = ""
    RERANKER_MODEL_NAME: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    ENABLE_RERANKER: bool = True
    ENABLE_HYBRID_BM25: bool = True
    BGE_QUERY_PREFIX: str = "Represent this sentence for searching relevant passages: "

    # --- AI PROVIDER CONFIGURATION ---
    AI_PROVIDER: str = "local"
    OPENAI_API_BASE: str = "http://localhost:11434/v1"
    OPENAI_API_KEY: str = "ollama"
    OPENAI_MODEL: str = "qwen2.5:7b"

    @model_validator(mode="after")
    def resolve_runtime_defaults(self) -> "Settings":
        if not self.SECRET_KEY or self.SECRET_KEY == "libre_library_secure_key_2025":
            self.SECRET_KEY = _get_or_create_secure_secret(self.BASE_DIR)
        if not self.JWT_SECRET or self.JWT_SECRET == "libre_library_secure_key_2025":
            self.JWT_SECRET = self.SECRET_KEY

        if not self.MODEL_FILENAME or not (self.MODEL_DIR / self.MODEL_FILENAME).exists():
            resolved = PREFERRED_MODELS[0]
            for candidate in PREFERRED_MODELS:
                if (self.MODEL_DIR / candidate).exists():
                    resolved = candidate
                    break
            if not self.MODEL_FILENAME:
                self.MODEL_FILENAME = resolved

        if not self.EMBEDDING_MODEL_PATH:
            local_embed = self.MODEL_DIR / "all-MiniLM-L6-v2"
            if self.EMBEDDING_MODEL_NAME == "all-MiniLM-L6-v2" and local_embed.exists():
                self.EMBEDDING_MODEL_PATH = str(local_embed)
            else:
                self.EMBEDDING_MODEL_PATH = self.EMBEDDING_MODEL_NAME
        return self

    def get_cors_origins(self) -> List[str]:
        if not self.CORS_ALLOWED_ORIGINS:
            return ["http://localhost:8080", "http://127.0.0.1:8080"]
        return [o.strip() for o in self.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

# Backwards-compatible module attributes derived from the single Settings instance.
MODEL_FILENAME = settings.MODEL_FILENAME
EMBEDDING_MODEL_NAME = settings.EMBEDDING_MODEL_NAME
EMBEDDING_MODEL_PATH = settings.EMBEDDING_MODEL_PATH
RERANKER_MODEL_NAME = settings.RERANKER_MODEL_NAME
ENABLE_RERANKER = settings.ENABLE_RERANKER
ENABLE_HYBRID_BM25 = settings.ENABLE_HYBRID_BM25
BGE_QUERY_PREFIX = settings.BGE_QUERY_PREFIX
GPU_LAYERS = settings.GPU_LAYERS
CONTEXT_WINDOW = settings.CONTEXT_WINDOW
BATCH_SIZE = settings.BATCH_SIZE
LLM_TEMPERATURE = settings.LLM_TEMPERATURE
LLM_TOP_P = settings.LLM_TOP_P
LLM_REPEAT_PENALTY = settings.LLM_REPEAT_PENALTY
RAG_MAX_DISTANCE = settings.RAG_MAX_DISTANCE
AI_PROVIDER = settings.AI_PROVIDER
OPENAI_API_BASE = settings.OPENAI_API_BASE
OPENAI_API_KEY = settings.OPENAI_API_KEY
OPENAI_MODEL = settings.OPENAI_MODEL
