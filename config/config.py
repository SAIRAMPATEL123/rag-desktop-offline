"""
Configuration for Offline Desktop RAG Application
Lightweight config without server/API dependencies
"""
import os
from typing import Optional
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Config(BaseSettings):
    """Application configuration for embedded RAG engine"""

    # === Embedded LLM Configuration ===
    llm_model: str = Field(
        default="Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
        description="GGUF model filename in models/ directory"
    )
    llm_n_ctx: int = Field(
        default=2048,
        ge=512,
        le=8192,
        description="Context window size"
    )
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0, description="Lower temperature (0.1) for factual RAG precision")
    llm_top_p: float = Field(default=0.9, ge=0.0, le=1.0)
    llm_max_tokens: int = Field(default=512, ge=128, le=2048)

    # === Embedded Embeddings Configuration ===
    embedding_model: str = Field(
        default="BAAI/bge-small-en-v1.5",
        description="Fastembed model name"
    )
    embedding_batch_size: int = Field(default=32, ge=1)

    # === Chunking Configuration ===
    chunk_size: int = Field(default=256, ge=100)  # Reduced for better precision with cross-encoder reranking
    chunk_overlap: int = Field(default=40, ge=0)  # Reduced overlap with smaller chunks

    # === Retrieval Configuration ===
    retrieval_top_k: int = Field(default=20, ge=1, le=100)
    retrieval_score_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    bm25_weight: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Weight for BM25 in hybrid search (0=cosine only, 1=BM25 only)"
    )

    # === Document Processing ===
    max_file_size: int = Field(
        default=52428800,
        description="Max file size in bytes (50MB)"
    )
    supported_formats: list = Field(
        default_factory=lambda: [".pdf", ".docx", ".md", ".txt", ".html", ".json"]
    )

    # === Logging ===
    log_level: str = Field(
        default="INFO",
        pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="RAG_",
        case_sensitive=False,
        validate_default=True,
        extra="ignore",
    )

    @field_validator('chunk_overlap')
    @classmethod
    def validate_overlap(cls, v, info):
        """Ensure overlap is less than chunk_size"""
        chunk_size = info.data.get('chunk_size', 512)
        if v >= chunk_size:
            raise ValueError(f"chunk_overlap ({v}) must be less than chunk_size ({chunk_size})")
        return v


@lru_cache()
def get_config() -> Config:
    """Get cached configuration instance"""
    return Config()
