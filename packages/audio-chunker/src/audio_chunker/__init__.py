"""Standalone audio chunking. Requires the external FFmpeg executable."""

from .core import AudioChunker

# Retain the original class spelling for callers migrating from ingestion.
Audio_Chunker = AudioChunker

__all__ = ["AudioChunker", "Audio_Chunker"]
