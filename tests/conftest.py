"""Ensure repo root is importable regardless of pytest invocation directory."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import streamlit as st

ROOT = str(Path(__file__).resolve().parent.parent)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture(autouse=True)
def _clear_streamlit_cache():
    """st.cache_data is process-wide; keep one test's API results out of the next."""
    st.cache_data.clear()
