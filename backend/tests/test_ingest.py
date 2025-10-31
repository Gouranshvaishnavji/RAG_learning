"""
backend/tests/test_ingest.py
Unit tests for the ingest script.
"""

import pytest
import json
from pathlib import Path
import tempfile
import shutil
from scripts.ingest import clean_text, chunk_text

def test_clean_text():
    text = "  This   is\na\n\n\nmessy   text.  "
    cleaned = clean_text(text)
    assert cleaned == "This is a messy text."

def test_chunk_text():
    text = "This is a long text that should be chunked into smaller pieces for processing."
    chunks = chunk_text(text, chunk_size=20, overlap=5)
    assert len(chunks) > 1
    assert chunks[0].startswith("This is a long text")
    assert chunks[1].startswith("text that should")  # overlap