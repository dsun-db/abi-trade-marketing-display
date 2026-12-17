import { useState } from "react";
import { api, BRAND_COLORS, CATEGORIES, scoreTone } from "./api.js";

export function ScorePill({ total, override, size = "md" }) {
  const shown = override ?? total;
  return (
    <span className={`pill pill-${scoreTone(shown)} pill-${size}`} title={override != null ? `Override (model: ${total})` : ""}>
      {shown == null ? "–" : shown}
      {override != null && <span className="pill-flag">✎</span>}
    </span>
  );
}

export function BrandDot({ brand }) {
  return <span className="brand-dot" style={{ background: BRAND_COLORS[brand] || "#999" }} />;
}

export function StatusTag({ rec }) {
  if (!rec.eligible) return <span className="tag tag-muted">Not eligible</span>;
  if (rec.status === "Needs review") return <span className="tag tag-warn">Needs review</span>;
  return <span className="tag tag-ok">Scored</span>;
}

/** Stacked bar of the four core categories out of 40, plus bonus. */
export function ScoreBar({ rec }) {
  return (
    <div className="scorebar" aria-label="score breakdown">
      {CATEGORIES.map((c) => (
        <div key={c.key} className="scorebar-seg" style={{ flex: c.max }}>
          <div className="scorebar-fill" style={{ width: `${((rec[c.key] ?? 0) / c.max) * 100}%`, background: c.color }} />
        </div>
      ))}
    </div>
  );
}

export function Breakdown({ rec }) {
  return (
    <div className="breakdown">
      {CATEGORIES.map((c) => {
        const v = rec[c.key];
        const lost = v == null ? null : c.max - v;
        return (
          <div key={c.key} className="breakdown-row">
            <span className="breakdown-swatch" style={{ background: c.color }} />
            <span className="breakdown-label">{c.label}</span>
            <div className="breakdown-track">
              <div className="breakdown-fill" style={{ width: `${((v ?? 0) / c.max) * 100}%`, background: c.color }} />
            </div>
            <span className="breakdown-val">{v ?? "–"}<span className="muted">/{c.max}</span></span>
            <span className={`breakdown-lost ${lost ? "neg" : ""}`}>{lost ? `−${lost}` : ""}</span>
          </div>
        );
      })}
      <div className="breakdown-row">
        <span className="breakdown-swatch" style={{ background: "#8B5CF6" }} />
        <span className="breakdown-label">Cross-merch bonus</span>
        <div className="breakdown-track">
          <div className="breakdown-fill" style={{ width: `${((rec.bonus_pts ?? 0) / 2) * 100}%`, background: "#8B5CF6" }} />
        </div>
        <span className="breakdown-val">+{rec.bonus_pts ?? 0}<span className="muted">/2</span></span>
        <span className="breakdown-lost" />
      </div>
    </div>
  );
}

export function Confidence({ value }) {
  if (value == null) return <span className="muted">–</span>;
  const pct = Math.round(value * 100);
  return (
    <span className={`conf ${value < 0.7 ? "conf-low" : ""}`}>
      <span className="conf-track"><span className="conf-fill" style={{ width: `${pct}%` }} /></span>
      {pct}%
    </span>
  );
}

export function OverrideForm({ rec, onSaved }) {
  const [open, setOpen] = useState(false);
  const [val, setVal] = useState(rec.override_total ?? rec.total_score ?? 0);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  if (!rec.eligible) return null;
  if (!open)
    return (
      <button className="btn btn-ghost" onClick={() => setOpen(true)}>
        {rec.override_total != null ? "Change override" : "Override score"}
      </button>
    );
  const save = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.addOverride({ photo_id: rec.photo_id, brand: rec.brand, original_total: rec.total_score,
                              override_total: Number(val), reason });
      setOpen(false);
      onSaved && onSaved();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="override">
      <label>
        New total
        <input type="number" min={0} max={42} value={val} onChange={(e) => setVal(e.target.value)} />
      </label>
      <label className="grow">
        Reason
        <input type="text" placeholder="e.g. price tag is for this brand" value={reason}
               onChange={(e) => setReason(e.target.value)} />
      </label>
      <button className="btn btn-primary" disabled={busy || !reason.trim()} onClick={save}>
        {busy ? "Saving…" : "Save"}
      </button>
      <button className="btn btn-ghost" onClick={() => setOpen(false)}>Cancel</button>
      {err && <div className="error">{err}</div>}
    </div>
  );
}

export function Empty({ children }) {
  return <div className="empty">{children}</div>;
}

export function Loading() {
  return <div className="loading"><span className="spinner" /> Loading…</div>;
}
