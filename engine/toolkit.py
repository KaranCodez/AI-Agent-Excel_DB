"""The tools the agent is allowed to call.

Two of them, on purpose: ``execute_sql`` to read the roadmap, and
``lookup_name`` to repair a partner/person/LOB name the user typed loosely.
Everything the model says about the data has to come back through one of these.
"""

from strands import tool

from engine.query_engine import rank_name_matches, run_select

ROW_CAP = 25       # never dump more than this many rows back to the model
CELL_CAP = 220     # truncate any single cell longer than this


def _render(frame) -> str:
    """Turn a result DataFrame into a compact text table for the model."""
    if frame is None or frame.empty:
        return "The query succeeded but matched 0 rows."

    total = len(frame)
    view = frame.head(ROW_CAP).copy()

    for col in view.columns:
        view[col] = view[col].astype(str).apply(
            lambda v: (v[:CELL_CAP] + "…") if len(v) > CELL_CAP else v
        )

    table = view.to_string(index=False)
    footer = f"\n\n(First {ROW_CAP} of {total} rows shown.)" if total > ROW_CAP else ""
    return f"{total} matching row(s):\n\n{table}{footer}"


@tool
def execute_sql(sql: str) -> str:
    """Run a read-only SQL query against the roadmap table and return the rows.

    Reach for this any time you need real numbers to answer something. The table
    is named roadmap. Column names contain spaces, so quote them, for example:
        SELECT "Partner", "Status" FROM roadmap WHERE "Status" ILIKE '%delay%'

    Every column is text: use ILIKE '%...%' for forgiving matches,
    TRY_CAST(... AS DOUBLE) for arithmetic, and compare against '' (not NULL)
    to find empty cells.

    Args:
        sql: a single DuckDB SELECT statement targeting the roadmap table.

    Returns:
        The matching rows as a text table, or an error string if the SQL was
        rejected (in which case, repair the SQL and call this again).
    """
    head = sql.strip().rstrip(";").lstrip("(").strip().lower()
    if not (head.startswith("select") or head.startswith("with")):
        return (
            "ERROR: only read-only SELECT queries are allowed. "
            "Rewrite the statement as a SELECT."
        )

    try:
        return _render(run_select(sql))
    except Exception as err:
        return f"ERROR running query: {type(err).__name__}: {err}\nFix the SQL and retry."


@tool
def lookup_name(term: str) -> str:
    """Resolve a partner / person / line-of-business name to its real spelling.

    Use it whenever the user's wording could be partial, abbreviated, or
    misspelled, OR whenever a query returns 0 rows for a name they used. It maps
    things like 'hdfc retail' -> 'HDFC Bank' and 'sanjiv' -> 'Sanjiv Mehta'.
    ALWAYS run this before claiming something "doesn't exist".

    Args:
        term: the name or phrase as the user typed it.

    Returns:
        A ranked shortlist of the closest real values (and which column each
        lives in) so you can either adopt the best one or ask which was meant.
    """
    hits = rank_name_matches(term)
    if not hits:
        return (
            f"Nothing close to '{term}' in the partner / person / "
            f"line-of-business columns — it may truly not be in the roadmap."
        )

    best_val, best_col, _best_sim, best_cov = hits[0]
    runner_cov = hits[1][3] if len(hits) > 1 else -1

    if len(hits) == 1 or best_cov > runner_cov:
        out = [f'Closest to "{term}": "{best_val}" (column "{best_col}"). Go with this.']
        if len(hits) > 1:
            rest = ", ".join(f'"{v}"' for v, _, _, _ in hits[1:5])
            out.append(f"(Other, weaker options: {rest}.)")
        return "\n".join(out)

    out = [f'A few equally-close matches for "{term}" — confirm which with the user:']
    for val, col, _sim, _cov in hits[:5]:
        out.append(f'    • "{val}"  (column "{col}")')
    return "\n".join(out)
