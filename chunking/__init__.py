"""Source-independent Boolean topic passage extraction."""
from .chunking import BooleanQuery, ChunkConfig, chunk_text

__all__ = ["BooleanQuery", "ChunkConfig", "chunk_text"]
