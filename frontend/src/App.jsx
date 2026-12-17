import { useCallback, useEffect, useMemo, useState } from "react";
import { api, BRAND_COLORS, CATEGORIES, fmtUsd } from "./api.js";
import {
  BrandDot, Breakdown, Confidence, Empty, Loading, OverrideForm, ScoreBar, ScorePill, StatusTag,
} from "./components.jsx";

const VIEWS = [
  { id: "overview", label: "Overview", icon: "◧" },
  { id: "displays", label: "Displays", icon: "▦" },
  { id: "queue", label: "Review queue", icon: "⚑" },
  { id: "accounts", label: "Accounts", icon: "☰" },
  { id: "audit", label: "Audit log", icon: "⟲" },
];

function useData(loader, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const reload = useCallback(() => {
    setState((s) => ({ ...s, loading: true }));
    loader().then((data) => setState({ data, error: null, loading: false }))
            .catch((error) => setState({ data: null, error, loading: false }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { reload(); }, [reload]);
  return { ...state, reload };
}

export default function App() {
  const params = new URLSearchParams(window.location.search);
  const [view, setView] = useState(params.get("view") || "overview");
  const [photoId, setPhotoId] = useState(params.get("photo"));
  const [me, setMe] = useState(null);
  const [tick, setTick] = useState(0);
  const refresh = () => setTick((t) => t + 1);

  useEffect(() => { api.me().then((m) => setMe(m.email)).catch(() => {}); }, []);

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">◆</div>
          <div>
            <div className="brand-title">Display Scoring</div>
            <div className="brand-sub">NAZ Trade Marketing</div>
          </div>
        </div>
        <nav>
          {VIEWS.map((v) => (
            <button key={v.id} className={`nav-item ${view === v.id ? "active" : ""}`} onClick={() => setView(v.id)}>
              <span className="nav-icon">{v.icon}</span>{v.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="muted small">Rubric V6 · 40-pt core + bonus</div>
          <div className="muted small">Synthetic demo data</div>
          {me && <div className="me small">{me}</div>}
        </div>
      </aside>
      <main className="main" key={tick}>
        {view === "overview" && <Overview onOpen={setPhotoId} />}
        {view === "displays" && <Displays onOpen={setPhotoId} />}
        {view === "queue" && <Queue onOpen={setPhotoId} />}
        {view === "accounts" && <Accounts />}
        {view === "audit" && <Audit />}
      </main>
      {photoId && <PhotoDetail id={photoId} onClose={() => setPhotoId(null)} onChanged={refresh} />}
    </div>
  );
}

function Header({ kicker, title, sub, right }) {
  return (
    <header className="page-head">
      <div>
        <div className="kicker">{kicker}</div>
        <h1>{title}</h1>
        {sub && <p className="sub">{sub}</p>}
      </div>
      {right}
    </header>
  );
}

/* ------------------------------------------------------------------ Overview */
function Overview({ onOpen }) {
  const { data, error, loading } = useData(() => api.summary());
  const photos = useData(() => api.photos());
  if (loading) return <Loading />;
  if (error) return <Empty>Could not load summary: {error.message}</Empty>;
  const s = data.summary, ev = data.eval;
  const lost = [
    { label: "Pricing", v: s.lost_pricing, max: 13, color: CATEGORIES[0].color },
    { label: "Theme", v: s.lost_theme, max: 11, color: CATEGORIES[1].color },
    { label: "Presentation", v: s.lost_presentation, max: 7, color: CATEGORIES[2].color },
    { label: "Relative size", v: s.lost_size, max: 9, color: CATEGORIES[3].color },
  ].sort((a, b) => b.v - a.v);
  const maxBrand = Math.max(...data.brands.map((b) => b.avg_score), 40);
  const lowest = (photos.data || [])
    .flatMap((p) => p.brands.filter((b) => b.brand_type === "AB" && b.total_score != null && b.counts_in_rollup))
    .sort((a, b) => a.total_score - b.total_score).slice(0, 5);

  return (
    <>
      <Header kicker="Trade marketing · OVERVIEW" title="How displays are scoring this month"
              sub="Every brand in every photo gets its own record. Scores roll up without repeat shots of the same display." />
      <section className="kpis">
        <Kpi label="Photos scored" value={s.photos} />
        <Kpi label="Brand records" value={s.records} foot={`${s.eligible} eligible · ${s.not_eligible} below 5 products`} />
        <Kpi label="Avg AB score" value={s.avg_ab ?? "–"} unit="/ 40" tone="accent" />
        <Kpi label="Avg competitor score" value={s.avg_comp ?? "–"} unit="/ 40" />
        <Kpi label="Needs review" value={s.needs_review} tone={s.needs_review ? "warn" : ""} foot="low confidence, repeats, unmapped" />
      </section>

      {ev && (
        <section className="card eval">
          <div className="eval-head">
            <div>
              <div className="kicker">Model quality</div>
              <div className="eval-big">{(ev.all_categories_acc * 100).toFixed(1)}%</div>
              <div className="muted small">exact match on every category vs the labelled set · n={ev.n}</div>
            </div>
            <div className="eval-grid">
              {[["Pricing", ev.pricing_acc], ["Theme", ev.theme_acc], ["Presentation", ev.presentation_acc], ["Bonus", ev.bonus_acc]].map(([l, v]) => (
                <div key={l} className="eval-cell">
                  <div className="muted small">{l}</div>
                  <div className="eval-val">{v == null ? "–" : `${Math.round(v * 100)}%`}</div>
                  <div className="mini-track"><div className="mini-fill" style={{ width: `${(v || 0) * 100}%` }} /></div>
                </div>
              ))}
              <div className="eval-cell">
                <div className="muted small">Mean error</div>
                <div className="eval-val">{ev.mae_points} pts</div>
                <div className="muted small">{ev.model}</div>
              </div>
            </div>
          </div>
        </section>
      )}

      <section className="grid-2">
        <div className="card">
          <h3>Where points are lost</h3>
          <p className="muted small">Average points missed per eligible brand record</p>
          {lost.map((l) => (
            <div key={l.label} className="hbar">
              <span className="hbar-label">{l.label}</span>
              <div className="hbar-track"><div className="hbar-fill" style={{ width: `${(l.v / l.max) * 100}%`, background: l.color }} /></div>
              <span className="hbar-val">−{l.v}<span className="muted"> of {l.max}</span></span>
            </div>
          ))}
        </div>
        <div className="card">
          <h3>Average score by brand</h3>
          <p className="muted small">AB and competitor brands scored on the same rubric</p>
          {data.brands.map((b) => (
            <div key={b.brand} className="hbar">
              <span className="hbar-label"><BrandDot brand={b.brand} />{b.brand}
                {b.brand_type !== "AB" && <span className="tag tag-muted tiny">{b.brand_type === "UNMAPPED" ? "unmapped" : "comp"}</span>}</span>
              <div className="hbar-track"><div className="hbar-fill" style={{ width: `${(b.avg_score / maxBrand) * 100}%`, background: BRAND_COLORS[b.brand] || "#999" }} /></div>
              <span className="hbar-val">{b.avg_score}</span>
            </div>
          ))}
        </div>
      </section>

      <section className="grid-2">
        <div className="card">
          <h3>AB vs competitor by channel</h3>
          <div className="channels">
            {data.channels.map((c) => (
              <div key={c.channel} className="channel">
                <div className="channel-name">{c.channel}</div>
                <div className="channel-bars">
                  <div className="vbar"><div className="vbar-fill ab" style={{ height: `${((c.avg_ab || 0) / 42) * 100}%` }} /><span>{c.avg_ab ?? "–"}</span></div>
                  <div className="vbar"><div className="vbar-fill comp" style={{ height: `${((c.avg_comp || 0) / 42) * 100}%` }} /><span>{c.avg_comp ?? "–"}</span></div>
                </div>
              </div>
            ))}
          </div>
          <div className="legend"><span><i className="sw ab" />AB brands</span><span><i className="sw comp" />Competitors</span></div>
        </div>
        <div className="card">
          <h3>Lowest-scoring AB displays</h3>
          <p className="muted small">Where a visit or a coaching note will move the score most</p>
          {lowest.length === 0 && <Empty>Nothing to show yet.</Empty>}
          {lowest.map((r) => (
            <button key={r.photo_id + r.brand} className="row-link" onClick={() => onOpen(r.photo_id)}>
              <img src={api.imageUrl(r.photo_id)} alt="" className="thumb-sm" loading="lazy" />
              <div className="grow">
                <div><BrandDot brand={r.brand} /><b>{r.brand}</b> · {r.account_name}</div>
                <ScoreBar rec={r} />
              </div>
              <ScorePill total={r.total_score} override={r.override_total} />
            </button>
          ))}
        </div>
      </section>
    </>
  );
}

function Kpi({ label, value, unit, foot, tone }) {
  return (
    <div className={`kpi ${tone ? `kpi-${tone}` : ""}`}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}{unit && <span className="kpi-unit"> {unit}</span>}</div>
      {foot && <div className="kpi-foot">{foot}</div>}
    </div>
  );
}

/* ------------------------------------------------------------------ Displays */
function Displays({ onOpen }) {
  const { data, error, loading } = useData(() => api.photos());
  const [channel, setChannel] = useState("All");
  const [type, setType] = useState("All");
  const [search, setSearch] = useState("");
  const list = useMemo(() => (data || []).filter((p) =>
    (channel === "All" || p.channel === channel) &&
    (type === "All" || p.brands.some((b) => b.brand_type === type)) &&
    (!search || `${p.account_name} ${p.photo_id} ${p.brands.map((b) => b.brand).join(" ")}`.toLowerCase().includes(search.toLowerCase()))
  ), [data, channel, type, search]);
  if (loading) return <Loading />;
  if (error) return <Empty>Could not load photos: {error.message}</Empty>;
  const channels = ["All", ...new Set(data.map((p) => p.channel))];
  return (
    <>
      <Header kicker="Trade marketing · DISPLAYS" title="Display photos"
              sub="Click a photo to see each brand's score, the model's reasoning, and to record an override."
              right={<div className="filters">
                <input className="search" placeholder="Search account, brand or photo" value={search} onChange={(e) => setSearch(e.target.value)} />
                <Segmented options={channels} value={channel} onChange={setChannel} />
                <Segmented options={["All", "AB", "COMPETITIVE"]} labels={{ COMPETITIVE: "Comp" }} value={type} onChange={setType} />
              </div>} />
      <div className="muted small count">{list.length} photos</div>
      <section className="gallery">
        {list.map((p) => (
          <button key={p.photo_id} className="photo-card" onClick={() => onOpen(p.photo_id)}>
            <div className="photo-wrap">
              <img src={api.imageUrl(p.photo_id)} alt={p.photo_id} loading="lazy" />
              {p.duplicate_of && <span className="photo-flag">Repeat of {p.duplicate_of}</span>}
              {p.brands.some((b) => b.status === "Needs review") && !p.duplicate_of && <span className="photo-flag warn">Needs review</span>}
            </div>
            <div className="photo-body">
              <div className="photo-title">{p.account_name}</div>
              <div className="muted small">{p.channel} · {p.region} · {p.photo_id}</div>
              <div className="chips">
                {p.brands.map((b) => (
                  <span key={b.brand} className={`chip ${!b.eligible ? "chip-dim" : ""}`}>
                    <BrandDot brand={b.brand} />{b.brand}
                    {b.eligible ? <ScorePill total={b.total_score} override={b.override_total} size="sm" /> : <span className="muted tiny">n/e</span>}
                  </span>
                ))}
              </div>
            </div>
          </button>
        ))}
      </section>
    </>
  );
}

function Segmented({ options, value, onChange, labels = {} }) {
  return (
    <div className="seg">
      {options.map((o) => (
        <button key={o} className={o === value ? "on" : ""} onClick={() => onChange(o)}>{labels[o] || o}</button>
      ))}
    </div>
  );
}

/* --------------------------------------------------------------- Photo detail */
function PhotoDetail({ id, onClose, onChanged }) {
  const { data, error, loading, reload } = useData(() => api.photo(id), [id]);
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="overlay" onClick={onClose}>
      <div className="drawer" onClick={(e) => e.stopPropagation()}>
        <button className="close" onClick={onClose} aria-label="close">✕</button>
        {loading && <Loading />}
        {error && <Empty>Could not load photo: {error.message}</Empty>}
        {data && (
          <>
            <div className="kicker">{data.channel} · {data.region} · {data.captured_at}</div>
            <h2>{data.account_name} <span className="muted">· {data.photo_id}</span></h2>
            {data.duplicate_of && (
              <div className="notice">Repeat shot of the same display as <b>{data.duplicate_of}</b>. Scored, but left out of roll-ups.</div>
            )}
            <img className="hero" src={api.imageUrl(data.photo_id)} alt={data.photo_id} />
            <div className="brand-cards">
              {data.brands.map((r) => (
                <div key={r.brand} className={`brand-card ${!r.eligible ? "dim" : ""}`}>
                  <div className="brand-card-head">
                    <div>
                      <div className="brand-name"><BrandDot brand={r.brand} />{r.brand}</div>
                      <div className="muted small">
                        {r.brand_type === "UNMAPPED" ? "Unmapped brand" : r.brand_type === "AB" ? "AB brand" : "Competitor"} · IRIS count {r.product_count}
                      </div>
                    </div>
                    <div className="right">
                      <StatusTag rec={r} />
                      {r.eligible && <ScorePill total={r.total_score} override={r.override_total} size="lg" />}
                    </div>
                  </div>
                  {!r.eligible ? (
                    <p className="muted">Not eligible: fewer than 5 products, so no quality score (V6 rule).</p>
                  ) : (
                    <>
                      <Breakdown rec={r} />
                      <div className="meta-row">
                        <span className="muted small">Model confidence</span><Confidence value={r.confidence} />
                      </div>
                      {r.review_reasons && <div className="reasons">{r.review_reasons.split("; ").map((x) => <span key={x} className="tag tag-warn">{x}</span>)}</div>}
                      {r.rationale && <p className="rationale">“{r.rationale}”</p>}
                      {r.override_total != null && (
                        <p className="small">Override: <b>{r.override_total}</b> by {r.override_reviewer} — {r.override_reason}</p>
                      )}
                      <OverrideForm rec={r} onSaved={() => { reload(); onChanged(); }} />
                    </>
                  )}
                </div>
              ))}
            </div>
            {data.overrides?.length > 0 && (
              <div className="history">
                <h4>Override history</h4>
                {data.overrides.map((o, i) => (
                  <div key={i} className="small"><b>{o.brand}</b>: {o.original_total} → {o.override_total} · {o.reviewer} · {o.override_ts?.slice(0, 16).replace("T", " ")} · {o.reason}</div>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

/* --------------------------------------------------------------------- Queue */
function Queue({ onOpen }) {
  const { data, error, loading } = useData(() => api.queue());
  if (loading) return <Loading />;
  if (error) return <Empty>Could not load queue: {error.message}</Empty>;
  const groups = {};
  data.forEach((r) => (r.review_reasons || "Other").split("; ").forEach((reason) => {
    const k = reason.startsWith("Repeat photo") ? "Repeat photo of the same display" : reason;
    (groups[k] = groups[k] || []).push(r);
  }));
  return (
    <>
      <Header kicker="Trade marketing · REVIEW QUEUE" title={`${data.length} records need a reviewer`}
              sub="Low model confidence, brands missing from the brand table, repeat shots, and failed scoring." />
      {data.length === 0 && <Empty>Queue is empty.</Empty>}
      <section className="queue-summary">
        {Object.entries(groups).map(([k, v]) => (
          <div key={k} className="kpi"><div className="kpi-label">{k}</div><div className="kpi-value">{v.length}</div></div>
        ))}
      </section>
      <section className="card table-card">
        <table className="table">
          <thead><tr><th>Photo</th><th>Brand</th><th>Account</th><th>Why</th><th>Confidence</th><th>Score</th><th /></tr></thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.photo_id + r.brand}>
                <td><img src={api.imageUrl(r.photo_id)} alt="" className="thumb-xs" loading="lazy" /> {r.photo_id}</td>
                <td><BrandDot brand={r.brand} />{r.brand}</td>
                <td>{r.account_name}<div className="muted tiny">{r.channel}</div></td>
                <td>{(r.review_reasons || "").split("; ").map((x) => <span key={x} className="tag tag-warn">{x}</span>)}</td>
                <td><Confidence value={r.confidence} /></td>
                <td><ScorePill total={r.total_score} override={r.override_total} /></td>
                <td><button className="btn btn-ghost" onClick={() => onOpen(r.photo_id)}>Review</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

/* ------------------------------------------------------------------ Accounts */
function Accounts() {
  const { data, error, loading } = useData(() => api.accounts());
  if (loading) return <Loading />;
  if (error) return <Empty>Could not load accounts: {error.message}</Empty>;
  const budget = data.reduce((a, r) => a + (r.monthly_display_incentive_usd || 0), 0);
  const weighted = data.reduce((a, r) => a + (r.quality_weighted_incentive || 0), 0);
  return (
    <>
      <Header kicker="Trade marketing · ACCOUNTS" title="Display quality and incentive spend"
              sub="Illustrative: incentive weighted by each account's average AB display score (score ÷ 40 × budget)." />
      <section className="kpis">
        <Kpi label="Monthly display incentive" value={fmtUsd(budget)} />
        <Kpi label="Quality-weighted" value={fmtUsd(weighted)} tone="accent" foot="if paid in proportion to display quality" />
        <Kpi label="Difference" value={fmtUsd(budget - weighted)} foot="spend not backed by display quality" />
      </section>
      <section className="card table-card">
        <table className="table">
          <thead><tr><th>Account</th><th>Channel</th><th>Region</th><th>Avg AB score</th><th>Records</th><th>Review</th><th>Budget</th><th>Quality-weighted</th></tr></thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.account_id}>
                <td><b>{r.account_name}</b><div className="muted tiny">{r.account_id}</div></td>
                <td>{r.channel}</td><td>{r.region}</td>
                <td>{r.avg_ab_score == null ? <span className="muted">no AB displays</span> :
                  <span className="score-cell"><ScorePill total={Math.round(r.avg_ab_score)} size="sm" />
                    <span className="mini-track wide"><span className="mini-fill" style={{ width: `${(r.avg_ab_score / 42) * 100}%` }} /></span></span>}</td>
                <td>{r.records ?? 0}</td>
                <td>{r.needs_review ? <span className="tag tag-warn">{r.needs_review}</span> : <span className="muted">–</span>}</td>
                <td>{fmtUsd(r.monthly_display_incentive_usd)}</td>
                <td>{fmtUsd(r.quality_weighted_incentive)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

/* --------------------------------------------------------------------- Audit */
function Audit() {
  const { data, error, loading } = useData(() => api.overrides());
  if (loading) return <Loading />;
  if (error) return <Empty>Could not load overrides: {error.message}</Empty>;
  return (
    <>
      <Header kicker="Trade marketing · AUDIT LOG" title="Reviewer overrides"
              sub="Every change to a score, who made it and why. This is the audit trail for incentive decisions." />
      {data.length === 0 ? <Empty>No overrides yet. Open a photo and override a score to see it here.</Empty> : (
        <section className="card table-card">
          <table className="table">
            <thead><tr><th>When</th><th>Photo</th><th>Brand</th><th>Model</th><th>Override</th><th>Reviewer</th><th>Reason</th></tr></thead>
            <tbody>
              {data.map((o, i) => (
                <tr key={i}>
                  <td>{o.override_ts?.slice(0, 16).replace("T", " ")}</td><td>{o.photo_id}</td>
                  <td><BrandDot brand={o.brand} />{o.brand}</td>
                  <td>{o.original_total ?? "–"}</td><td><b>{o.override_total}</b></td>
                  <td>{o.reviewer}</td><td>{o.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  );
}
