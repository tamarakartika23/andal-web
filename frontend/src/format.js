export const number = (value, digits = 0) =>
  value == null ? "–" : value.toLocaleString("id-ID", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const usd = (value) => "$" + number(value, value > 0 && value < 1 ? 3 : 2);

export function duration(seconds) {
  const minutes = Math.max(1, Math.round(seconds / 60));
  return minutes < 90 ? `${minutes} menit` : `${number(minutes / 60, 1)} jam`;
}

export const date = (value) => new Date(value).toLocaleString("id-ID", { dateStyle: "medium", timeStyle: "short" });

export const STATUS = {
  created: "Belum dimulai",
  running: "Berjalan",
  waiting: "Menunggu persetujuan",
  stopped: "Dihentikan",
  failed: "Gagal",
  done: "Selesai",
};

export const REGION = {
  underserved: "Underserved",
  "appropriately served": "Appropriately served",
  overserved: "Overserved",
  "tidak terdefinisi": "Belum dapat dihitung",
};

export const SCORE = { "-1": "Keluhan kuat", "-0.5": "Keluhan ringan", 0: "Moderat atau ambigu", 0.5: "Pujian", 1: "Pujian kuat" };
