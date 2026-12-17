# Trade marketing display scoring on Databricks

A working reference implementation of display-photo scoring for trade marketing:

1. Store display photos land in a **Unity Catalog volume**, with IRIS-style product counts and
   Brand x Channel benchmarks in Delta tables.
2. A **vision model** (Foundation Model APIs) scores every brand in every photo against a
   40-point rubric, with the rubric itself stored in a config table.
3. Every run is **evaluated against a labelled set** and logged to MLflow, so a rubric or model
   change shows its accuracy before it goes live.
4. Managers review and override scores in a **Databricks App** (React + FastAPI). Every override
   is recorded with who made it and why.

> **All data is synthetic.** The setup job draws display photos programmatically, so the ground
> truth (price tags, theme banners, display condition, cross-merchandising) is known and accuracy
> can be measured. Swap in real photos and counts to use it for real.

## What the app shows

- **Overview** – photos and brand records scored, average AB vs competitor score, model accuracy
  by category, where points are lost, score by brand and channel, lowest-scoring AB displays.
- **Displays** – photo gallery with per-brand score chips; filter by channel, brand type or search.
- **Photo detail** – the photo, each brand's breakdown (pricing, theme, presentation, relative size,
  bonus), model confidence and reasoning, review flags, and the override form.
- **Review queue** – records that need a person: brands missing from the brand table, repeat
  photos of the same display, low model confidence, failed scoring.
- **Accounts** – average AB display score per account next to its display incentive budget,
  with an illustrative quality-weighted allocation.
- **Audit log** – every override with reviewer, time and reason.

## Scoring rules

| Category | Points | How it's scored |
|---|---|---|
| Pricing & consumer activation | 13 | Vision model: brand-attributed price/offer 13, generic 6, none 0 |
| Current program / theme | 11 | Vision model: in-season theme 11, stale theme 4, none 0 |
| Presentation | 7 | Vision model: neat 7, disorganized 3 |
| Relative size | 9 | Deterministic: product count vs Brand x Channel quartiles (9/6/3/0) |
| Cross-merch bonus (illustrative) | +2 | Vision model: food cross-merchandising sign |

- Scoring grain is photo x brand; AB and competitor brands are scored on the same rubric.
- Brands with fewer than 5 products in the photo are **not eligible** and get no quality score.
- Brands not in the brand table are scored but flagged **needs mapping**.
- Repeat photos of the same display (same survey, same brands and counts) are flagged and left out
  of roll-ups.
- The point levels above are illustrative. Edit `rubric_config` (and the labels) to match your
  rubric; the prompt is built from that table.

## Deploy into your workspace

Requirements: Unity Catalog, serverless jobs, a SQL warehouse, Databricks Apps, and access to a
vision-capable Foundation Model API endpoint (default `databricks-claude-sonnet-5-5`).

**Option A – Databricks CLI (laptop)**

```bash
git clone https://github.com/dsun-db/trade-marketing-display-scoring.git
cd trade-marketing-display-scoring
databricks auth login --host https://<your-workspace-url> --profile <profile>

# deploy the jobs and the app (pick a catalog you can create schemas in)
databricks bundle deploy -p <profile> --var="catalog=<catalog>" --var="warehouse_id=<warehouse-id>"

# 1) create the synthetic data and score it (about 5 minutes)
databricks bundle run display_scoring -p <profile> --var="catalog=<catalog>" --var="warehouse_id=<warehouse-id>"
# 2) give the app's service principal access to the data
databricks bundle run grant_app_access -p <profile> --var="catalog=<catalog>" --var="warehouse_id=<warehouse-id>"
# 3) start the app
databricks bundle run display_review -p <profile> --var="catalog=<catalog>" --var="warehouse_id=<warehouse-id>"
```

**Option B – in the workspace only**

1. *Workspace → Create → Git folder*, paste this repo's URL.
2. Open the folder, click the **Deployments** (bundle) icon, set the `catalog` and `warehouse_id`
   variables, and **Deploy**.
3. Run the three resources in order: `display_scoring`, `grant_app_access`, `display_review`.

Granting needs `MANAGE` (or ownership) on the catalog/schema. The grant job gives the app's
service principal `USE CATALOG`, `USE SCHEMA` + `SELECT` on the schema, `MODIFY` on
`score_overrides`, and `READ VOLUME` on `display_photos`.

## Repo layout

```
databricks.yml              Asset Bundle: scoring job, grant job, the app
src/01_setup_data.py        synthetic photos + input tables + rubric config + labels
src/02_score_displays.py    vision scoring, review flags, evaluation, MLflow
src/03_grant_app_access.py  grants for the app's service principal
app/main.py                 FastAPI backend (SQL warehouse + Files API)
app/static/                 built React front end (committed, so no Node build on deploy)
frontend/                   React source (Vite)
```

To change the UI: `cd frontend && npm install && npm run build` (writes to `app/static`), then
redeploy. For local development run `uvicorn main:app --port 8000` in `app/` with
`DATABRICKS_CONFIG_PROFILE`, `DATABRICKS_WAREHOUSE_ID`, `CATALOG` and `SCHEMA` set, and
`npm run dev` in `frontend/`.

## From demo to production

- **Photos**: land survey photos in the volume with Auto Loader or a Lakeflow Connect connector.
- **Counts and benchmarks**: IRIS counts into Delta; refresh benchmarks with a job instead of an
  uploaded spreadsheet.
- **Scale**: the scoring loop is batch and parallel; at hundreds of thousands of photos a month,
  run it incrementally on new photos only and consider `ai_query` batch inference.
- **Labels**: keep a labelled sample per rubric version; the evaluation step is what makes rubric
  and model changes safe.
- **Overrides**: Delta is enough here; use Lakebase if reviewers need high-volume transactional writes.
- **Cost and access**: model calls go through Foundation Model APIs, so usage, rate limits and
  budgets can be governed with Unity AI Gateway.
- **Governance**: build the production app in an App Space through your apps intake process, with
  Git-based CI/CD.
