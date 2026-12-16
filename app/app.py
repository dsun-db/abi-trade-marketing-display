"""Trade marketing display review app.

Managers review brand-level display scores produced by the scoring job, see the photo and the
model's rationale, and record overrides. Reads and writes Unity Catalog through a SQL warehouse;
photos are read from the UC volume with the Files API.
"""
import os
import io

import pandas as pd
import streamlit as st
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementParameterListItem, StatementState

CATALOG = os.getenv("CATALOG", "derek_classic_azure_pzga4z")
SCHEMA = os.getenv("SCHEMA", "trade_marketing_display")
WAREHOUSE_ID = os.getenv("DATABRICKS_WAREHOUSE_ID")
FQ = f"{CATALOG}.{SCHEMA}"

st.set_page_config(page_title="Display Scoring Review", page_icon="🍺", layout="wide")
w = WorkspaceClient()


def q(sql, params=None):
    res = w.statement_execution.execute_statement(
        statement=sql, warehouse_id=WAREHOUSE_ID, wait_timeout="50s",
        parameters=[StatementParameterListItem(name=k, value=str(v)) for k, v in (params or {}).items()])
    if res.status.state != StatementState.SUCCEEDED:
        raise RuntimeError(res.status.error.message if res.status.error else res.status.state)
    cols = [c.name for c in res.manifest.schema.columns]
    return pd.DataFrame(res.result.data_array or [], columns=cols)


@st.cache_data(ttl=60)
def load_scores():
    df = q(f"""
      SELECT s.*, p.file_path, p.account_id, a.account_name, a.region
      FROM {FQ}.display_scores s
      JOIN {FQ}.photos p USING (photo_id)
      JOIN {FQ}.accounts a USING (account_id)""")
    for c in ["product_count", "pricing_pts", "theme_pts", "presentation_pts", "relative_size_pts", "total_score"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["eligible"] = df["eligible"].astype(str).str.lower() == "true"
    return df


@st.cache_data(ttl=300)
def load_photo(path):
    return w.files.download(path).contents.read()


@st.cache_data(ttl=60)
def load_eval():
    return q(f"SELECT * FROM {FQ}.eval_results ORDER BY run_ts DESC LIMIT 1")


def load_overrides():
    return q(f"SELECT * FROM {FQ}.score_overrides ORDER BY override_ts DESC")


st.title("Display scoring review")
st.caption("Brand-level display quality scores (V6 rubric, 40-point core). Synthetic demo data.")

try:
    scores = load_scores()
except Exception as e:
    st.error(f"Could not load scores: {e}")
    st.stop()

with st.sidebar:
    st.header("Filters")
    channels = st.multiselect("Channel", sorted(scores.channel.unique()), default=sorted(scores.channel.unique()))
    types = st.multiselect("Brand type", ["AB", "COMPETITIVE"], default=["AB", "COMPETITIVE"])
    view = scores[scores.channel.isin(channels) & scores.brand_type.isin(types)]

tab_overview, tab_review, tab_overrides = st.tabs(["Overview", "Review a photo", "Overrides"])

with tab_overview:
    elig = view[view.eligible & view.total_score.notna()]
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Photos", view.photo_id.nunique())
    c2.metric("Brand records", len(view))
    c3.metric("Eligible", len(elig))
    c4.metric("Avg score, AB", f"{elig[elig.brand_type == 'AB'].total_score.mean():.1f} / 40" if len(elig) else "-")
    c5.metric("Avg score, competitive", f"{elig[elig.brand_type == 'COMPETITIVE'].total_score.mean():.1f} / 40" if len(elig) else "-")

    try:
        ev = load_eval()
        if len(ev):
            e = ev.iloc[0]
            st.info(f"Model accuracy vs labelled set ({e['model']}, n={e['n']}): all categories "
                    f"{float(e['all_categories_acc']):.0%} · pricing {float(e['pricing_acc']):.0%} · "
                    f"theme {float(e['theme_acc']):.0%} · presentation {float(e['presentation_acc']):.0%} · "
                    f"mean error {float(e['mae_points']):.1f} pts")
    except Exception:
        pass

    left, right = st.columns(2)
    with left:
        st.subheader("Average score by brand")
        st.bar_chart(elig.groupby("brand").total_score.mean().sort_values(ascending=False))
    with right:
        st.subheader("Where points are lost (avg pts missed)")
        lost = pd.DataFrame({
            "Pricing (13)": 13 - elig.pricing_pts, "Theme (11)": 11 - elig.theme_pts,
            "Presentation (7)": 7 - elig.presentation_pts, "Relative size (9)": 9 - elig.relative_size_pts}).mean()
        st.bar_chart(lost)
    st.subheader("Accounts")
    st.dataframe(elig.groupby(["account_name", "channel", "region"]).agg(
        records=("brand", "count"), avg_score=("total_score", "mean")).round(1).reset_index()
        .sort_values("avg_score"), use_container_width=True, hide_index=True)
    st.caption(f"Not eligible (product count below 5): {int((~view.eligible).sum())} brand records")

with tab_review:
    photos = sorted(view.photo_id.unique())
    if not photos:
        st.warning("No photos match the filters.")
    else:
        pid = st.selectbox("Photo", photos)
        recs = view[view.photo_id == pid]
        a, b = st.columns([3, 2])
        with a:
            try:
                st.image(io.BytesIO(load_photo(recs.iloc[0].file_path)), use_container_width=True)
            except Exception as e:
                st.error(f"Could not load photo: {e}")
            st.caption(f"{recs.iloc[0].account_name} · {recs.iloc[0].channel} · {recs.iloc[0].region}")
        with b:
            for _, r in recs.iterrows():
                with st.container(border=True):
                    st.markdown(f"**{r.brand}** · {r.brand_type} · IRIS count {int(r.product_count)}")
                    if not r.eligible:
                        st.write("Not eligible: product count below threshold")
                        continue
                    if pd.isna(r.total_score):
                        st.write("Scoring failed")
                        continue
                    st.markdown(f"### {int(r.total_score)} / 40")
                    st.write(f"Pricing {int(r.pricing_pts)}/13 · Theme {int(r.theme_pts)}/11 · "
                             f"Presentation {int(r.presentation_pts)}/7 · Relative size {int(r.relative_size_pts)}/9")
                    if r.rationale:
                        st.caption(r.rationale)
                    with st.form(f"ovr-{pid}-{r.brand}"):
                        new = st.number_input("Override total", 0, 40, int(r.total_score), key=f"n-{pid}-{r.brand}")
                        reason = st.text_input("Reason", key=f"r-{pid}-{r.brand}")
                        if st.form_submit_button("Save override"):
                            user = st.context.headers.get("X-Forwarded-Email", "unknown")
                            q(f"""INSERT INTO {FQ}.score_overrides
                                  VALUES (:pid, :brand, :orig, :new, :reason, :user, current_timestamp())""",
                              {"pid": pid, "brand": r.brand, "orig": int(r.total_score), "new": int(new),
                               "reason": reason or "", "user": user})
                            st.success("Override saved")

with tab_overrides:
    try:
        st.dataframe(load_overrides(), use_container_width=True, hide_index=True)
    except Exception as e:
        st.error(f"Could not load overrides: {e}")
