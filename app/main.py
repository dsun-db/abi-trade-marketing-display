"""Display Scoring Review - FastAPI backend for the React front end.

Reads scores and reference data from Unity Catalog through a SQL warehouse, streams photos from the
UC volume with the Files API, and records reviewer overrides. The React build is served from ./static.
"""
import os
import time
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementParameterListItem, StatementState
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

CATALOG = os.getenv("CATALOG", "main")
SCHEMA = os.getenv("SCHEMA", "trade_marketing_display")
WAREHOUSE_ID = os.getenv("DATABRICKS_WAREHOUSE_ID")
FQ = f"{CATALOG}.{SCHEMA}"
STATIC = Path(__file__).parent / "static"

w = WorkspaceClient()
app = FastAPI(title="Display Scoring Review")

_cache: dict = {}


def q(sql: str, params: dict | None = None, ttl: int = 0):
    key = (sql, tuple(sorted((params or {}).items())))
    if ttl and key in _cache and time.time() - _cache[key][0] < ttl:
        return _cache[key][1]
    res = w.statement_execution.execute_statement(
        statement=sql, warehouse_id=WAREHOUSE_ID, wait_timeout="50s",
        parameters=[StatementParameterListItem(name=k, value=None if v is None else str(v))
                    for k, v in (params or {}).items()])
    if res.status.state != StatementState.SUCCEEDED:
        msg = res.status.error.message if res.status.error else str(res.status.state)
        raise HTTPException(status_code=500, detail=msg)
    cols = [c.name for c in res.manifest.schema.columns]
    types = [c.type_name.value if c.type_name else "STRING" for c in res.manifest.schema.columns]
    rows = []
    for r in (res.result.data_array or []) if res.result else []:
        row = {}
        for c, t, v in zip(cols, types, r):
            if v is None:
                row[c] = None
            elif t in ("INT", "LONG", "SHORT", "BYTE"):
                row[c] = int(v)
            elif t in ("DOUBLE", "FLOAT", "DECIMAL"):
                row[c] = float(v)
            elif t == "BOOLEAN":
                row[c] = v.lower() == "true"
            else:
                row[c] = v
        rows.append(row)
    if ttl:
        _cache[key] = (time.time(), rows)
    return rows


SCORES_SQL = f"""
  SELECT s.photo_id, s.brand, s.brand_type, s.channel, s.product_count, s.eligible, s.status,
         s.review_reasons, s.pricing_pts, s.theme_pts, s.presentation_pts, s.relative_size_pts,
         s.bonus_pts, s.core_score, s.total_score, s.confidence, s.rationale, s.duplicate_of,
         s.counts_in_rollup, s.model, s.scored_at,
         p.account_id, p.captured_at, a.account_name, a.region,
         o.override_total, o.reason AS override_reason, o.reviewer AS override_reviewer
  FROM {FQ}.display_scores s
  JOIN {FQ}.photos p USING (photo_id)
  JOIN {FQ}.accounts a USING (account_id)
  LEFT JOIN (
    SELECT photo_id, brand, override_total, reason, reviewer
    FROM {FQ}.score_overrides
    QUALIFY row_number() OVER (PARTITION BY photo_id, brand ORDER BY override_ts DESC) = 1
  ) o USING (photo_id, brand)
"""


@app.get("/api/me")
def me(request: Request):
    return {"email": request.headers.get("X-Forwarded-Email") or request.headers.get("X-Forwarded-User") or "unknown"}


@app.get("/api/summary")
def summary():
    s = q(f"""
      SELECT count(DISTINCT photo_id) AS photos,
             count(*) AS records,
             count_if(eligible) AS eligible,
             count_if(NOT eligible) AS not_eligible,
             count_if(status = 'Needs review') AS needs_review,
             round(avg(CASE WHEN brand_type = 'AB' AND counts_in_rollup THEN total_score END), 1) AS avg_ab,
             round(avg(CASE WHEN brand_type = 'COMPETITIVE' AND counts_in_rollup THEN total_score END), 1) AS avg_comp,
             round(avg(CASE WHEN counts_in_rollup THEN 13 - pricing_pts END), 2) AS lost_pricing,
             round(avg(CASE WHEN counts_in_rollup THEN 11 - theme_pts END), 2) AS lost_theme,
             round(avg(CASE WHEN counts_in_rollup THEN 7 - presentation_pts END), 2) AS lost_presentation,
             round(avg(CASE WHEN counts_in_rollup THEN 9 - relative_size_pts END), 2) AS lost_size,
             max(model) AS model
      FROM {FQ}.display_scores""", ttl=30)[0]
    ev = q(f"SELECT * FROM {FQ}.eval_results ORDER BY run_ts DESC LIMIT 1", ttl=60)
    brands = q(f"""
      SELECT brand, brand_type, round(avg(total_score), 1) AS avg_score, count(*) AS records
      FROM {FQ}.display_scores
      WHERE counts_in_rollup AND total_score IS NOT NULL AND brand_type <> 'UNMAPPED'
      GROUP BY brand, brand_type ORDER BY avg_score DESC""", ttl=30)
    channels = q(f"""
      SELECT channel, round(avg(CASE WHEN brand_type='AB' THEN total_score END), 1) AS avg_ab,
             round(avg(CASE WHEN brand_type='COMPETITIVE' THEN total_score END), 1) AS avg_comp
      FROM {FQ}.display_scores
      WHERE counts_in_rollup AND total_score IS NOT NULL AND brand_type <> 'UNMAPPED'
      GROUP BY channel ORDER BY channel""", ttl=30)
    return {"summary": s, "eval": ev[0] if ev else None, "brands": brands, "channels": channels}


@app.get("/api/photos")
def photos():
    rows = q(SCORES_SQL, ttl=20)
    out: dict = {}
    for r in rows:
        p = out.setdefault(r["photo_id"], {
            "photo_id": r["photo_id"], "account_id": r["account_id"], "account_name": r["account_name"],
            "channel": r["channel"], "region": r["region"], "captured_at": r["captured_at"],
            "duplicate_of": r["duplicate_of"], "brands": []})
        p["brands"].append(r)
    return sorted(out.values(), key=lambda p: p["photo_id"])


@app.get("/api/photos/{photo_id}")
def photo(photo_id: str):
    rows = q(SCORES_SQL + " WHERE s.photo_id = :pid", {"pid": photo_id})
    if not rows:
        raise HTTPException(404, "photo not found")
    hist = q(f"SELECT * FROM {FQ}.score_overrides WHERE photo_id = :pid ORDER BY override_ts DESC",
             {"pid": photo_id})
    r0 = rows[0]
    return {"photo_id": photo_id, "account_name": r0["account_name"], "channel": r0["channel"],
            "region": r0["region"], "captured_at": r0["captured_at"], "duplicate_of": r0["duplicate_of"],
            "brands": rows, "overrides": hist}


@app.get("/api/image/{photo_id}")
def image(photo_id: str):
    rows = q(f"SELECT file_path FROM {FQ}.photos WHERE photo_id = :pid", {"pid": photo_id}, ttl=600)
    if not rows:
        raise HTTPException(404, "photo not found")
    data = w.files.download(rows[0]["file_path"]).contents.read()
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "max-age=600"})


@app.get("/api/accounts")
def accounts():
    return q(f"""
      WITH s AS (
        SELECT p.account_id, avg(total_score) AS avg_score, count(*) AS records,
               count_if(status = 'Needs review') AS needs_review
        FROM {FQ}.display_scores d JOIN {FQ}.photos p USING (photo_id)
        WHERE d.counts_in_rollup AND d.total_score IS NOT NULL AND d.brand_type = 'AB'
        GROUP BY p.account_id)
      SELECT a.account_id, a.account_name, a.channel, a.region, a.monthly_display_incentive_usd,
             round(s.avg_score, 1) AS avg_ab_score, s.records, s.needs_review,
             round(a.monthly_display_incentive_usd * s.avg_score / 40, 0) AS quality_weighted_incentive
      FROM {FQ}.accounts a LEFT JOIN s USING (account_id)
      ORDER BY avg_ab_score DESC NULLS LAST""", ttl=30)


@app.get("/api/queue")
def queue():
    return q(SCORES_SQL + " WHERE s.status = 'Needs review' ORDER BY s.confidence ASC NULLS FIRST", ttl=10)


class Override(BaseModel):
    photo_id: str
    brand: str
    original_total: int | None = None
    override_total: int = Field(ge=0, le=42)
    reason: str = ""


@app.post("/api/overrides")
def add_override(o: Override, request: Request):
    reviewer = request.headers.get("X-Forwarded-Email") or "unknown"
    q(f"""INSERT INTO {FQ}.score_overrides
          VALUES (:pid, :brand, CAST(:orig AS INT), CAST(:new AS INT), :reason, :reviewer, current_timestamp())""",
      {"pid": o.photo_id, "brand": o.brand, "orig": o.original_total, "new": o.override_total,
       "reason": o.reason, "reviewer": reviewer})
    _cache.clear()
    return {"ok": True}


@app.get("/api/overrides")
def list_overrides():
    return q(f"SELECT * FROM {FQ}.score_overrides ORDER BY override_ts DESC LIMIT 200")


if STATIC.exists():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = STATIC / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(STATIC / "index.html")
