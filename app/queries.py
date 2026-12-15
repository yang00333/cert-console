"""Shared certificate query builder: the list endpoint and CSV export both use it, so search
and sort can never drift apart (AGENTS.md rule 7)."""
from fastapi import HTTPException

SORT_COLUMNS = {
    "issue_date": "c.local_date",  # tenant-local calendar date (A5)
    "learner_name": "c.learner_name",
    "serial": "c.serial",
    "course_title": "c.course_title",
}
ORDERS = {"asc": "ASC", "desc": "DESC"}


def order_by_clause(sort: str, order: str) -> str:
    """Always ends with the id tiebreaker so equal sort keys have a stable order."""
    if sort not in SORT_COLUMNS:
        raise HTTPException(400, f"sort must be one of {sorted(SORT_COLUMNS)}")
    if order not in ORDERS:
        raise HTTPException(400, "order must be asc or desc")
    direction = ORDERS[order]
    return f"ORDER BY {SORT_COLUMNS[sort]} {direction}, c.id {direction}"


def escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def where_clause(tenant_id: int, q: str | None) -> tuple[str, list]:
    """tenant_id comes from the authenticated actor only (AGENTS.md rule 1)."""
    sql = "WHERE c.tenant_id = ?"
    params: list = [tenant_id]
    if q and q.strip():
        pattern = f"%{escape_like(q.strip())}%"
        sql += " AND (c.learner_name LIKE ? ESCAPE '\\' OR c.serial LIKE ? ESCAPE '\\')"
        params += [pattern, pattern]
    return sql, params


LIST_COLUMNS = (
    "c.id, c.serial, c.learner_name, c.course_title, c.local_date AS issue_date,"
    " c.local_datetime AS issued_at_local, c.status"
)
