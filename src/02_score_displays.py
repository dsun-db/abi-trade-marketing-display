# Databricks notebook source
# MAGIC %md
# MAGIC # 02 · Score display photos with a vision model
# MAGIC
# MAGIC For every photo x brand record:
# MAGIC 1. **Eligibility** - brands with IRIS product count < 5 are *Not Eligible - Product Count Below Threshold*.
# MAGIC 2. **Relative size (9 pts)** - deterministic, from product count vs Brand x Channel quartiles.
# MAGIC 3. **Pricing (13), theme (11), presentation (7)** - a vision model reads the photo with the rubric
# MAGIC    from `rubric_config` as its instructions and returns JSON per brand.
# MAGIC 4. **Evaluation** - compares model scores with the labelled set and logs accuracy to MLflow.
# MAGIC
# MAGIC Model calls go through the workspace's Foundation Model API endpoint, so usage shows up in
# MAGIC Unity AI Gateway usage tracking.

# COMMAND ----------

dbutils.widgets.text("catalog", "derek_classic_azure_pzga4z")
dbutils.widgets.text("schema", "trade_marketing_display")
dbutils.widgets.text("model", "databricks-claude-sonnet-5-5")
CATALOG, SCHEMA, MODEL = (dbutils.widgets.get(k) for k in ("catalog", "schema", "model"))
FQ = f"{CATALOG}.{SCHEMA}"

# COMMAND ----------

import base64, json, re, time, datetime, concurrent.futures as cf
from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
client = w.serving_endpoints.get_open_ai_client()

rubric = {r.category: r for r in spark.table(f"{FQ}.rubric_config").filter("version = 'V6'").collect()}
records = spark.sql(f"""
  SELECT p.photo_id, p.file_path, a.channel, i.brand, b.brand_type, i.product_count,
         bm.q1, bm.q2, bm.q3
  FROM {FQ}.photos p
  JOIN {FQ}.accounts a USING (account_id)
  JOIN {FQ}.iris_counts i USING (photo_id)
  JOIN {FQ}.brands b USING (brand)
  LEFT JOIN {FQ}.brand_channel_benchmarks bm ON bm.brand = i.brand AND bm.channel = a.channel
""").collect()

by_photo = {}
for r in records:
    by_photo.setdefault(r.photo_id, []).append(r)
print(f"{len(by_photo)} photos, {len(records)} brand-photo records")

# COMMAND ----------

SYSTEM = f"""You are a trade marketing display auditor for a beer company. You score retail display photos
per brand using this rubric (version V6). Score ONLY the brands you are asked about.

- pricing (0-{rubric['pricing'].max_points}): {rubric['pricing'].guidance}
- theme (0-{rubric['theme'].max_points}): {rubric['theme'].guidance} It is currently December.
- presentation (0-{rubric['presentation'].max_points}): {rubric['presentation'].guidance}

Use only the allowed values described for each category.
Return ONLY a JSON object: {{"brands": [{{"brand": "...", "pricing": int, "theme": int,
"presentation": int, "rationale": "one short sentence"}}]}}"""

def score_photo(photo_id, rows):
    eligible = [r for r in rows if r.product_count >= 5]
    if not eligible:
        return photo_id, {}, None
    with open(rows[0].file_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    brands = ", ".join(r.brand for r in eligible)
    err = None
    for attempt in range(6):
        try:
            resp = client.chat.completions.create(
                model=MODEL, max_tokens=800,  # this endpoint rejects temperature
                messages=[{"role": "system", "content": SYSTEM},
                          {"role": "user", "content": [
                              {"type": "text", "text": f"Score these brands in the photo: {brands}."},
                              {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}])
            txt = resp.choices[0].message.content
            if isinstance(txt, list):  # some endpoints return content blocks
                txt = "".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in txt)
            data = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
            # match brand names case-insensitively
            return photo_id, {b["brand"].strip().lower(): b for b in data.get("brands", [])}, None
        except Exception as e:  # retry rate limits / transient errors / bad JSON with backoff
            err = f"{type(e).__name__}: {str(e)[:200]}"
            time.sleep(min(2 ** attempt, 30))
    return photo_id, {}, err

with cf.ThreadPoolExecutor(max_workers=4) as ex:
    results = list(ex.map(lambda kv: score_photo(*kv), by_photo.items()))
errors = [(p, e) for p, _, e in results if e]
print(f"scored {len(results)} photos, {len(errors)} errors", errors[:3])

# COMMAND ----------

def rel_size(r):
    if r.q1 is None:
        return 0
    return 9 if r.product_count >= r.q3 else 6 if r.product_count >= r.q2 else 3 if r.product_count >= r.q1 else 0

def clamp(v, hi):
    try:
        return max(0, min(int(v), hi))
    except Exception:
        return None

now = datetime.datetime.utcnow()
model_out = {p: m for p, m, _ in results}
model_err = {p: e for p, _, e in results if e}
rows_out = []
for r in records:
    if r.product_count < 5:
        rows_out.append((r.photo_id, r.brand, r.brand_type, r.channel, r.product_count, False,
                         "Not Eligible - Product Count Below Threshold", None, None, None, None, None, None, MODEL, "V6", now))
        continue
    m = model_out.get(r.photo_id, {}).get(r.brand.lower(), {})
    p, t, pr = clamp(m.get("pricing"), 13), clamp(m.get("theme"), 11), clamp(m.get("presentation"), 7)
    rs = rel_size(r)
    total = None if None in (p, t, pr) else p + t + pr + rs
    rows_out.append((r.photo_id, r.brand, r.brand_type, r.channel, r.product_count, True,
                     "Eligible" if total is not None else "Scoring failed", p, t, pr, rs, total,
                     m.get("rationale") or model_err.get(r.photo_id), MODEL, "V6", now))

schema = ("photo_id string, brand string, brand_type string, channel string, product_count int, eligible boolean, "
          "status string, pricing_pts int, theme_pts int, presentation_pts int, relative_size_pts int, "
          "total_score int, rationale string, model string, rubric_version string, scored_at timestamp")
scores = spark.createDataFrame(rows_out, schema)
scores.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{FQ}.display_scores")
spark.sql(f"COMMENT ON TABLE {FQ}.display_scores IS 'Brand-level display quality scores (40-point core, V6)'")
display(spark.table(f"{FQ}.display_scores").orderBy("photo_id"))

# COMMAND ----------

# MAGIC %md ## Evaluate against the labelled set

# COMMAND ----------

ev = spark.sql(f"""
  SELECT s.photo_id, s.brand,
         s.pricing_pts = m.pricing_pts AS pricing_ok,
         s.theme_pts = m.theme_pts AS theme_ok,
         s.presentation_pts = m.presentation_pts AS presentation_ok,
         abs((s.pricing_pts + s.theme_pts + s.presentation_pts) - (m.pricing_pts + m.theme_pts + m.presentation_pts)) AS abs_err
  FROM {FQ}.display_scores s JOIN {FQ}.manual_scores m USING (photo_id, brand)
  WHERE s.total_score IS NOT NULL
""")
ev.createOrReplaceTempView("ev")
summary = spark.sql("""
  SELECT count(*) AS n,
         round(avg(CAST(pricing_ok AS INT)), 3) AS pricing_acc,
         round(avg(CAST(theme_ok AS INT)), 3) AS theme_acc,
         round(avg(CAST(presentation_ok AS INT)), 3) AS presentation_acc,
         round(avg(CAST(pricing_ok AND theme_ok AND presentation_ok AS INT)), 3) AS all_categories_acc,
         round(avg(abs_err), 2) AS mae_points
  FROM ev""").first().asDict()
print(summary)

spark.createDataFrame([(now, MODEL, "V6", *[summary[k] for k in
    ("n", "pricing_acc", "theme_acc", "presentation_acc", "all_categories_acc", "mae_points")])],
    "run_ts timestamp, model string, rubric_version string, n long, pricing_acc double, theme_acc double, "
    "presentation_acc double, all_categories_acc double, mae_points double"
).write.mode("append").saveAsTable(f"{FQ}.eval_results")

try:
    import mlflow
    mlflow.set_experiment(f"/Users/{w.current_user.me().user_name}/trade-marketing-display-scoring")
    with mlflow.start_run(run_name=f"{MODEL}-V6"):
        mlflow.log_params({"model": MODEL, "rubric_version": "V6"})
        mlflow.log_metrics({k: float(v) for k, v in summary.items() if v is not None})
except Exception as e:
    print("MLflow logging skipped:", e)
