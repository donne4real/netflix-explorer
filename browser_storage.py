"""Keep a cloud visitor's watchlist in their own browser (localStorage), so it survives a refresh.

On page load the component sends the stored list to Python once; from then on it writes the
session's list back whenever that changes. Nothing is stored on the server.
"""
from __future__ import annotations

import streamlit as st

from watchlist import export_watchlist_json, import_watchlist_json

_JS = """
const KEY = "netflix-explorer-watchlist";
let lastWritten = null;

export default function ({ data, setStateValue }) {
  if (!data.loaded) {
    let stored = "[]";
    try { stored = localStorage.getItem(KEY) || "[]"; } catch (e) { /* storage blocked */ }
    setStateValue("stored", stored);
  } else if (data.watchlist !== lastWritten) {
    try { localStorage.setItem(KEY, data.watchlist); } catch (e) { /* storage blocked or full */ }
    lastWritten = data.watchlist;
  }
}
"""

_component = st.components.v2.component("watchlist_storage", js=_JS)


def merge_stored(stored: str, current: list[dict]) -> list[dict]:
    """Merge the browser's saved list into the session's; ignore corrupt storage."""
    try:
        return import_watchlist_json(stored, current=current, persist_disk=False)[0]
    except ValueError:
        return current


def sync_watchlist() -> None:
    """Call once per run, before the watchlist is displayed."""
    loaded = st.session_state.get("wl_browser_loaded", False)
    result = _component(
        key="wl_browser",
        data={"loaded": loaded, "watchlist": export_watchlist_json(st.session_state["watchlist"]).decode("utf-8")},
        on_stored_change=lambda: None,
    )
    if not loaded and result.stored is not None:
        st.session_state["watchlist"] = merge_stored(result.stored, st.session_state["watchlist"])
        st.session_state["wl_browser_loaded"] = True
        st.rerun()
