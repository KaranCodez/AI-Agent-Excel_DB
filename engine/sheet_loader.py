"""Reads the roadmap workbook tab from Google Sheets into a DataFrame.

The fetch is cached in memory for a while so we don't hammer the Sheets API on
every question; pass ``force=True`` (or have the user type ``sync``) to bypass
the cache. If a refresh ever fails but we already have a cached copy, we hand
back the stale copy rather than blowing up the chat.
"""

import base64
import json
import os
import time

import gspread
import pandas as pd
from dotenv import load_dotenv
from google.oauth2.service_account import Credentials

load_dotenv()

# Read-only scopes — we never write back to the sheet.
GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
)

WORKBOOK_TAB = os.getenv("WORKBOOK_TAB", "New Vision")
CACHE_LIFETIME = 30 * 60          # seconds a cached pull stays fresh
HEADER_SCAN_ROWS = 10            # how far down we look for the real header row

# Tiny module-level cache (df + the epoch second it was fetched).
_cached_frame: pd.DataFrame | None = None
_cached_at: float = 0.0


# --------------------------------------------------------------------------- #
# Auth                                                                         #
# --------------------------------------------------------------------------- #
def _service_account() -> Credentials:
    """Build service-account credentials from env.

    Two ways to supply them, checked in order:
      1. GCP_SA_JSON  — the whole JSON blob inline (raw or base64). Used in prod.
      2. GCP_SA_FILE  — a path to the JSON key on disk. Used in local dev.
    """
    blob = os.getenv("GCP_SA_JSON")
    if blob:
        blob = blob.strip()
        try:
            payload = json.loads(blob)
        except json.JSONDecodeError:
            payload = json.loads(base64.b64decode(blob).decode("utf-8"))
        return Credentials.from_service_account_info(payload, scopes=list(GOOGLE_SCOPES))

    key_path = os.getenv("GCP_SA_FILE")
    if key_path:
        return Credentials.from_service_account_file(key_path, scopes=list(GOOGLE_SCOPES))

    raise RuntimeError(
        "Missing Google credentials: set GCP_SA_JSON (prod) or GCP_SA_FILE (dev)."
    )


def _open_client() -> gspread.Client:
    return gspread.authorize(_service_account())


# --------------------------------------------------------------------------- #
# Turning raw cell grids into a clean DataFrame                                #
# --------------------------------------------------------------------------- #
def _header_row_index(grid: list) -> int:
    """Pick the row (within the first few) that has the most filled cells."""
    pick, most = 0, -1
    for idx, row in enumerate(grid[:HEADER_SCAN_ROWS]):
        filled = sum(1 for cell in row if str(cell).strip())
        if filled > most:
            most, pick = filled, idx
    return pick


def _dedupe_headers(header: list, width: int) -> list:
    """Normalise header text, invent names for blanks, and de-duplicate."""
    names, counts = [], {}
    for i in range(width):
        raw = header[i] if i < len(header) else ""
        label = " ".join(str(raw).split()) or f"Column_{i + 1}"
        if label in counts:
            counts[label] += 1
            label = f"{label}_{counts[label]}"
        else:
            counts[label] = 1
        names.append(label)
    return names


def _grid_to_frame(grid: list) -> pd.DataFrame:
    if not grid:
        return pd.DataFrame()

    head_at = _header_row_index(grid)
    width = max(len(r) for r in grid)
    columns = _dedupe_headers(grid[head_at], width)

    body = [row + [""] * (width - len(row)) for row in grid[head_at + 1:]]
    frame = pd.DataFrame(body, columns=columns)

    # Drop fully-blank rows.
    keep = frame.apply(lambda r: any(str(v).strip() for v in r), axis=1)
    frame = frame[keep].reset_index(drop=True)

    # Drop auto-named columns that turned out to be entirely empty.
    for col in list(frame.columns):
        if col.startswith("Column_") and not frame[col].astype(str).str.strip().any():
            frame = frame.drop(columns=[col])

    return frame


def _match_tab(book, wanted: str):
    """Find a worksheet by exact title, then by a loose contains-match."""
    tabs = book.worksheets()

    for tab in tabs:
        if tab.title == wanted:
            return tab

    target = " ".join(wanted.lower().split())
    for tab in tabs:
        name = " ".join(tab.title.lower().split())
        if target in name or name in target:
            return tab

    raise ValueError(
        f"Tab '{wanted}' not found. Tabs present: {[t.title for t in tabs]}"
    )


# --------------------------------------------------------------------------- #
# Public entry point                                                          #
# --------------------------------------------------------------------------- #
def load_roadmap(force: bool = False) -> pd.DataFrame:
    """Return the roadmap tab as a DataFrame, using the cache when it's fresh."""
    global _cached_frame, _cached_at

    fresh = (
        not force
        and _cached_frame is not None
        and (time.time() - _cached_at) < CACHE_LIFETIME
    )
    if fresh:
        return _cached_frame

    try:
        book = _open_client().open_by_url(os.getenv("WORKBOOK_URL"))
        tab = _match_tab(book, WORKBOOK_TAB)
        frame = _grid_to_frame(tab.get_all_values())

        _cached_frame = frame
        _cached_at = time.time()
        return frame
    except Exception:
        # Network/API hiccup — serve the last good copy if we have one.
        if _cached_frame is not None:
            return _cached_frame
        raise
