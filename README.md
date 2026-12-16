# Trade marketing display scoring (demo)

A working demo of display-photo scoring for trade marketing, built on Databricks:
store display photos are scored per brand against a 40-point rubric by a vision model,
checked against a labelled set, and reviewed by managers in a Databricks App.

**All data is synthetic.** Photos are generated programmatically, so the ground truth is
known and accuracy can be measured.

## What's in it

| Path | What it does |
|---|---|
| `src/01_setup_data.py` | Creates the schema, a UC volume of synthetic display photos, and input tables: accounts, surveys, photos, IRIS-style product counts, brands, Brand x Channel benchmarks, rubric config, labelled evaluation set, overrides table. |
| `src/02_score_displays.py` | Scores every photo x brand record: eligibility (product count >= 5), deterministic relative-size points from benchmarks, and pricing / theme / presentation points from a vision model (`databricks-claude-sonnet-5-5`) using the rubric as instructions. Writes `display_scores`, evaluates against `manual_scores`, logs metrics to `eval_results` and MLflow. |
| `app/` | Streamlit Databricks App: overview KPIs and where points are lost, photo-by-photo review with model rationale, and manager overrides written to `score_overrides`. |
| `databricks.yml` | Databricks Asset Bundle: the scoring job and the app. |

## Scoring (summarised V6 core, 40 points)

- Pricing & consumer activation - 13
- Current program / theme execution - 11
- Display presentation & relative size - 16 (presentation 7 by the model + relative size 9 from Brand x Channel quartiles)
- Brands with fewer than 5 products in the photo are *Not Eligible - Product Count Below Threshold*.

## Deploy

```bash
databricks bundle deploy -p <profile>
databricks bundle run display_scoring -p <profile>   # data + scoring
databricks bundle run display_review -p <profile>    # start the app
```

The app's service principal needs `USE CATALOG`, `USE SCHEMA`, `SELECT` on the schema,
`MODIFY` on `score_overrides`, and `READ VOLUME` on `display_photos`.

## Mapping to production

- Photos: survey system -> UC volume (Auto Loader / Lakeflow Connect).
- Product counts: IRIS -> Delta. Benchmarks: refreshed table instead of an uploaded Excel file.
- Overrides: Delta here; Lakebase if reviewers need high-volume transactional writes.
- Cost: model calls go through Foundation Model APIs and show up in Unity AI Gateway usage.
