async function req(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) {
    let msg = `${r.status}`;
    try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
    throw new Error(msg);
  }
  return r.json();
}

export const api = {
  me: () => req("/api/me"),
  summary: () => req("/api/summary"),
  photos: () => req("/api/photos"),
  photo: (id) => req(`/api/photos/${id}`),
  accounts: () => req("/api/accounts"),
  queue: () => req("/api/queue"),
  overrides: () => req("/api/overrides"),
  addOverride: (body) => req("/api/overrides", { method: "POST", body: JSON.stringify(body) }),
  imageUrl: (id) => `/api/image/${id}`,
};

export const BRAND_COLORS = {
  "Budweiser": "#C8102E",
  "Bud Light": "#0052A0",
  "Michelob Ultra": "#0A2A6E",
  "Stella Artois": "#B8902F",
  "Modelo": "#14285A",
  "Coors Light": "#5E8FB8",
  "White Claw": "#6B6B6B",
  "Hometown IPA": "#3C6E3C",
};

export const CATEGORIES = [
  { key: "pricing_pts", label: "Pricing", max: 13, color: "#FF3621" },
  { key: "theme_pts", label: "Theme", max: 11, color: "#F5A623" },
  { key: "presentation_pts", label: "Presentation", max: 7, color: "#00A972" },
  { key: "relative_size_pts", label: "Relative size", max: 9, color: "#2272B4" },
];

export function scoreTone(total) {
  if (total == null) return "muted";
  if (total >= 30) return "good";
  if (total >= 20) return "mid";
  return "low";
}

export const fmtUsd = (n) =>
  n == null ? "–" : n.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
