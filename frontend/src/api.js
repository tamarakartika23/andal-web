// Semua komunikasi dengan server Python. API key tidak pernah sampai ke sini.
// Pada halaman demo statis tidak ada server; isinya berkas di folder data/ yang dibuat backend/demo.py.
export const DEMO = window.ANDAL_DEMO ?? null;
const EXTENSION = { excel: ".xlsx", csv: ".csv", all: ".zip", "evaluation-excel": ".xlsx", "prompts-text": ".txt" };

/** Alamat unduhan. Contoh: /runs/<id>/excel */
export function fileUrl(path) {
  if (!DEMO) return "/api" + path;
  const last = path.split("/").pop();
  return "data" + path + (/\/runs\/[^/]+\/csv$/.test(path) ? ".zip" : EXTENSION[last] ?? "");
}

async function request(path, options = {}) {
  if (DEMO) {
    const page = await fetch(`data${path}.json`).catch(() => null);
    if (!page?.ok) throw new Error("Bagian ini tidak tersedia di halaman demo.");
    return page.json();
  }
  let response;
  try {
    response = await fetch("/api" + path, { ...options, headers: { "X-ANDAL": "1", ...options.headers } });
  } catch {
    throw new Error("Server ANDAL Web tidak merespons. Pastikan run.py masih berjalan.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Galat server (HTTP ${response.status})`);
  return body;
}

export const get = (path) => request(path);
export const post = (path, data = {}) =>
  request(path, { method: "POST", body: JSON.stringify(data), headers: { "Content-Type": "application/json" } });

export function upload(path, fields) {
  const form = new FormData();
  for (const [key, value] of Object.entries(fields)) form.append(key, value);
  return request(path, { method: "POST", body: form });
}
