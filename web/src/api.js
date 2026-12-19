export async function api(path, { method = "GET", body, isForm = false } = {}) {
  const headers = {};
  let payload;
  if (body !== undefined) {
    if (isForm) {
      payload = body;
    } else {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(body);
    }
  }
  let res;
  try {
    res = await fetch(path, { method, headers, body: payload });
  } catch (err) {
    throw new Error("Backend nicht erreichbar: " + (err?.message || err));
  }
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    if (data && typeof data === "object") {
      msg = data.detail || data.message || JSON.stringify(data.detail || data);
      if (Array.isArray(msg)) {
        msg = msg.map((m) => m.msg || JSON.stringify(m)).join("; ");
      }
    } else if (typeof data === "string" && data.trim()) {
      msg = data.trim().slice(0, 500);
    }
    throw new Error(msg);
  }
  return data;
}

export const getJSON = (path) => api(path);
export const postJSON = (path, body) => api(path, { method: "POST", body });
export const putJSON = (path, body) => api(path, { method: "PUT", body });
export const delJSON = (path) => api(path, { method: "DELETE" });

export function formatDate(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" });
}

export function formatNumber(value) {
  if (value === null || value === undefined) return "–";
  return Number(value).toLocaleString("de-DE");
}

export function formatEuro(value) {
  if (value === null || value === undefined) return "–";
  return Number(value).toLocaleString("de-DE", { style: "currency", currency: "EUR", maximumFractionDigits: 2 });
}
