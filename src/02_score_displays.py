# Databricks notebook source
# MAGIC %md
# MAGIC # 02 · Score display photos with a vision model
# MAGIC
# MAGIC For every photo x brand record:
# MAGIC 1. **Eligibility** - brands with IRIS product count < 5 are *Not Eligible - Product Count Below Threshold*.
# MAGIC 2. **Relative size (9 pts)** - deterministic, from product count vs Brand x Channel quartiles.
# MAGIC 3. **Pricing (13), theme (11), presentation (7), cross-merch bonus (+2)** - a vision model reads the
# MAGIC    photo with the rubric from `rubric_config` as its instructions and returns JSON per brand,
# MAGIC    including its confidence.
# MAGIC 4. **Review flags** - unmapped brands (count >= 5 but not in the brand table), repeat photos of the
# MAGIC    same display, low model confidence, and failed scoring go to the reviewer queue.
# MAGIC 5. **Evaluation** - compares model scores with the labelled set and logs accuracy to MLflow.

# COMMAND ----------

dbutils.widgets.text("catalog", "main")
dbutils.widgets.text("schema", "trade_marketing_display")
dbutils.widgets.text("model", "databricks-claude-sonnet-5-5")
CATALOG, SCHEMA, MODEL = (dbutils.widgets.get(k) for k in ("catalog", "schema", "model"))
FQ = f"{CATALOG}.{SCHEMA}"
CONFIDENCE_FLOOR = 0.6  # this model reports 0.55-0.85 even when correct

# COMMAND ----------

import base64, json, re, time, datetime, concurrent.futures as cf
from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
client = w.serving_endpoints.get_open_ai_client()

rubric = {r.category: r for r in spark.table(f"{FQ}.rubric_config").filter("version = 'V6'").collect()}
records = spark.sql(f"""
  SELECT p.photo_id, p.survey_id, p.file_path, a.channel, i.brand,
         coalesce(b.brand_type, 'UNMAPPED') AS brand_type, i.product_count, bm.q1, bm.q2, bm.q3
  FROM {FQ}.photos p
  JOIN {FQ}.accounts a USING (account_id)
  JOIN {FQ}.iris_counts i USING (photo_id)
  LEFT JOIN {FQ}.brands b USING (brand)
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
- bonus (0-{rubric['bonus_cross_merch'].max_points}): {rubric['bonus_cross_merch'].guidance}

Use only the allowed values described for each category. Also give your confidence (0.0-1.0) that the
scores for that brand are correct.
Return ONLY a JSON object: {{"brands": [{{"brand": "...", "pricing": int, "theme": int,
"presentation": int, "bonus": int, "confidence": float, "rationale": "one short sentence"}}]}}
Do not use double quotes inside the rationale text; use single quotes if you need to quote signage."""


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
                model=MODEL, max_tokens=4000,  # reasoning model: leave room for thinking; rejects temperature
                messages=[{"role": "system", "content": SYSTEM},
                          {"role": "user", "content": [
                              {"type": "text", "text": f"Score these brands in the photo: {brands}."},
                              {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}])
            txt = resp.choices[0].message.content
            if isinstance(txt, list):
                txt = "".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in txt)
            data = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
            return photo_id, {b["brand"].strip().lower(): b for b in data.get("brands", [])}, None
        except Exception as e:  # rate limits / transient errors / bad JSON: back off and retry
            err = f"{type(e).__name__}: {str(e)[:200]}"
            time.sleep(min(2 ** attempt, 30))
    return photo_id, {}, err


with cf.ThreadPoolExecutor(max_workers=4) as ex:
    results = list(ex.map(lambda kv: score_photo(*kv), by_photo.items()))
errors = [(p, e) for p, _, e in results if e]
print(f"scored {len(results)} photos, {len(errors)} errors", errors[:3])

# COMMAND ----------

# Repeat shots: same survey, same brands and counts -> potential duplicates; keep the first for roll-up
sig = {}
for pid, rows in sorted(by_photo.items()):
    key = (rows[0].survey_id, tuple(sorted((r.brand, r.product_count) for r in rows)))
    sig.setdefault(key, []).append(pid)
dup_of = {}
for pids in sig.values():
    for p in pids[1:]:
        dup_of[p] = pids[0]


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
    dup = dup_of.get(r.photo_id)
    if r.product_count < 5:
        rows_out.append((r.photo_id, r.brand, r.brand_type, r.channel, r.product_count, False,
                         "Not eligible", "Product count below threshold", None, None, None, None, None, None,
                         None, None, None, dup, False, MODEL, "V6", now))
        continue
    m = model_out.get(r.photo_id, {}).get(r.brand.lower(), {})
    p, t, pr = clamp(m.get("pricing"), 13), clamp(m.get("theme"), 11), clamp(m.get("presentation"), 7)
    bonus = clamp(m.get("bonus", 0), 2) or 0
    try:
        conf = float(m.get("confidence"))
    except Exception:
        conf = None
    rs = rel_size(r)
    core = None if None in (p, t, pr) else p + t + pr + rs
    reasons = []
    if core is None:
        reasons.append("Scoring failed")
    if r.brand_type == "UNMAPPED":
        reasons.append("Brand needs mapping")
    if dup:
        reasons.append(f"Repeat photo of {dup}")
    if conf is not None and conf < CONFIDENCE_FLOOR:
        reasons.append("Low model confidence")
    status = "Needs review" if reasons else "Scored"
    rows_out.append((r.photo_id, r.brand, r.brand_type, r.channel, r.product_count, True, status,
                     "; ".join(reasons) or None, p, t, pr, rs, bonus, core,
                     None if core is None else core + bonus, conf,
                     m.get("rationale") or model_err.get(r.photo_id), dup, dup is None, MODEL, "V6", now))

schema = ("photo_id string, brand string, brand_type string, channel string, product_count int, eligible boolean, "
          "status string, review_reasons string, pricing_pts int, theme_pts int, presentation_pts int, "
          "relative_size_pts int, bonus_pts int, core_score int, total_score int, confidence double, "
          "rationale string, duplicate_of string, counts_in_rollup boolean, model string, rubric_version string, "
          "scored_at timestamp")
spark.createDataFrame(rows_out, schema).write.mode("overwrite").option("overwriteSchema", "true") \
    .saveAsTable(f"{FQ}.display_scores")
spark.sql(f"COMMENT ON TABLE {FQ}.display_scores IS 'Brand-level display quality scores (40-point core + bonus, V6)'")
display(spark.sql(f"SELECT status, review_reasons, count(*) n FROM {FQ}.display_scores GROUP BY ALL ORDER BY n DESC"))

# COMMAND ----------

# MAGIC %md ## Evaluate against the labelled set

# COMMAND ----------

ev = spark.sql(f"""
  SELECT s.pricing_pts = m.pricing_pts AS pricing_ok,
         s.theme_pts = m.theme_pts AS theme_ok,
         s.presentation_pts = m.presentation_pts AS presentation_ok,
         s.bonus_pts = m.bonus_pts AS bonus_ok,
         abs((s.pricing_pts + s.theme_pts + s.presentation_pts + s.bonus_pts)
           - (m.pricing_pts + m.theme_pts + m.presentation_pts + m.bonus_pts)) AS abs_err
  FROM {FQ}.display_scores s JOIN {FQ}.manual_scores m USING (photo_id, brand)
  WHERE s.core_score IS NOT NULL
""")
ev.createOrReplaceTempView("ev")
summary = spark.sql("""
  SELECT count(*) AS n,
         round(avg(CAST(pricing_ok AS INT)), 3) AS pricing_acc,
         round(avg(CAST(theme_ok AS INT)), 3) AS theme_acc,
         round(avg(CAST(presentation_ok AS INT)), 3) AS presentation_acc,
         round(avg(CAST(bonus_ok AS INT)), 3) AS bonus_acc,
         round(avg(CAST(pricing_ok AND theme_ok AND presentation_ok AND bonus_ok AS INT)), 3) AS all_categories_acc,
         round(avg(abs_err), 2) AS mae_points
  FROM ev""").first().asDict()
print(summary)

cols = ("n", "pricing_acc", "theme_acc", "presentation_acc", "bonus_acc", "all_categories_acc", "mae_points")
spark.createDataFrame([(now, MODEL, "V6", *[summary[k] for k in cols])],
    "run_ts timestamp, model string, rubric_version string, n long, pricing_acc double, theme_acc double, "
    "presentation_acc double, bonus_acc double, all_categories_acc double, mae_points double"
).write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{FQ}.eval_results")

try:
    import mlflow
    mlflow.set_experiment(f"/Users/{w.current_user.me().user_name}/trade-marketing-display-scoring")
    with mlflow.start_run(run_name=f"{MODEL}-V6"):
        mlflow.log_params({"model": MODEL, "rubric_version": "V6"})
        mlflow.log_metrics({k: float(v) for k, v in summary.items() if v is not None})
except Exception as e:
    print("MLflow logging skipped:", e)
