"""Orchestration layer for RAX.

Responsibilities:
- Discover content via OFS API
- Drive chunking + embedding pipelines
- Progress reporting and resets

Note: In phase 1, this module will re-export the current ProjectEmbeddingManager once moved.
"""
