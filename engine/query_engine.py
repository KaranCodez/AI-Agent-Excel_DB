"""DuckDB-backed query layer + fuzzy name resolution.

The roadmap DataFrame is mirrored into an in-memory DuckDB table called
``roadmap`` so the model can run plain SQL against it. We re-load the table only
when the underlying DataFrame object actually changes (identity check), so the
common case is just executing a query against an already-loaded table.
"""

import difflib
import re

import duckdb

from engine.sheet_loader import load_roadmap

TABLE = "roadmap"

# Columns that hold partner / person / line-of-business names — the ones the
# fuzzy matcher searches. These strings MUST match the real sheet headers.
NAME_COLUMNS = (
    "Partner",
    "Line of Business",
    "VG SPOC",
    "Product SPOC",
    "Tech Lead",
    "QA SPOC",
)

# Cell values that mean "nothing here" and should be ignored when matching.
EMPTYISH = {"", "-", "na", "n/a", "tbd"}

# Weekly meeting-note columns are named like "Review 12-Mar" / "Comments ..." —
# we keep them out of the schema summary unless asked about a specific date.
_LOG_HEADER = re.compile(r"^\s*(review|comments?|fin review|finance weekly)\b", re.I)


def _is_log_column(name: str) -> bool:
    return bool(_LOG_HEADER.match(name))


# One long-lived in-memory connection, plus the id() of the DataFrame currently
# materialised into it (so we know when to refresh the table).
_db = duckdb.connect(database=":memory:")
_table_source_id = None


def _sync_table() -> None:
    """Make sure the DuckDB table reflects the latest roadmap DataFrame."""
    global _table_source_id

    frame = load_roadmap()
    if id(frame) == _table_source_id:
        return

    _db.register("_staging", frame)
    _db.execute(f"CREATE OR REPLACE TABLE {TABLE} AS SELECT * FROM _staging")
    _db.unregister("_staging")
    _table_source_id = id(frame)


def run_select(sql: str):
    """Execute a SQL statement and return the result as a DataFrame."""
    _sync_table()
    return _db.execute(sql).df()


# --------------------------------------------------------------------------- #
# Schema summary for the system prompt                                         #
# --------------------------------------------------------------------------- #
def _example_values(frame, column: str, count: int) -> str:
    out = []
    for value in frame[column].astype(str).unique():
        value = " ".join(str(value).split())
        if value:
            out.append(value[:40])
        if len(out) >= count:
            break
    return ", ".join(f"'{v}'" for v in out) if out else "(mostly empty)"


def describe_table(samples: int = 3) -> str:
    """Produce the human-readable column listing embedded in the prompt."""
    _sync_table()
    frame = load_roadmap()

    main = [c for c in frame.columns if not _is_log_column(c)]
    logs = [c for c in frame.columns if _is_log_column(c)]

    lines = [
        f'Table "{TABLE}" — {len(frame)} rows, {len(frame.columns)} columns.',
        "",
        "PRIMARY columns (use these for nearly every question):",
    ]
    for col in main:
        lines.append(f'  - "{col}"  ->  e.g. {_example_values(frame, col, samples)}')

    if logs:
        preview = ", ".join(f'"{c}"' for c in logs[:4])
        lines += [
            "",
            f"WEEKLY NOTE columns: there are also {len(logs)} free-text "
            f"review/meeting-note columns (e.g. {preview}) — one per review date, "
            "blank in most rows. Touch them only when the user asks what was said "
            "or changed on a SPECIFIC date. To get the exact column for a date, "
            "run: SELECT column_name FROM information_schema.columns "
            f"WHERE table_name = '{TABLE}' AND column_name ILIKE '%<date>%'.",
        ]

    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Fuzzy name resolution                                                        #
# --------------------------------------------------------------------------- #
def _words(text: str):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 2]


def rank_name_matches(term: str, limit: int = 8):
    """Rank the closest real partner / person / LOB values to ``term``.

    Returns a list of ``(value, column, similarity, coverage)`` tuples, sorted
    best-first, where *coverage* is how many of the query words found a strong
    (>=0.8) match inside the candidate.
    """
    _sync_table()
    frame = load_roadmap()

    query = " ".join(term.lower().split())
    query_words = set(_words(query))

    scored: dict = {}
    for col in NAME_COLUMNS:
        if col not in frame.columns:
            continue
        for cell in frame[col].astype(str).unique():
            cell = cell.strip()
            if cell.lower() in EMPTYISH:
                continue

            # Score the whole cell and each comma/slash/"and"-separated piece.
            pieces = {cell} | {
                p.strip() for p in re.split(r"[,/&]|\band\b", cell) if p.strip()
            }
            for piece in pieces:
                norm = " ".join(piece.lower().split())
                piece_words = set(_words(norm))

                whole_ratio = difflib.SequenceMatcher(None, query, norm).ratio()
                coverage = 0
                best_word = 0.0
                for qw in query_words:
                    hit = max(
                        (difflib.SequenceMatcher(None, qw, pw).ratio() for pw in piece_words),
                        default=0.0,
                    )
                    best_word = max(best_word, hit)
                    if hit >= 0.8:
                        coverage += 1

                similarity = max(whole_ratio, best_word)
                rank_key = (coverage, similarity)
                if piece not in scored or rank_key > scored[piece][0]:
                    scored[piece] = (rank_key, col, similarity)

    ordered = sorted(scored.items(), key=lambda kv: kv[1][0], reverse=True)
    return [
        (value, col, round(sim, 2), key[0])
        for value, (key, col, sim) in ordered
        if sim >= 0.6
    ][:limit]
