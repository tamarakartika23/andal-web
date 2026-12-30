import { useState } from "react";
import { DEMO, fileUrl } from "./api.js";
import { number } from "./format.js";
import Review from "./Review.jsx";
import { Alert, CleaningFacts, DataTable, PageHead, Score, useData } from "./ui.jsx";

const quote = (r) => `“${r.kutipan}”`;
const TOKENS = [["input_tokens", "Input"], ["cached_tokens", "Cache"], ["output_tokens", "Output"], ["reasoning_tokens", "Reasoning"], ["total_tokens", "Total"]];
const POLARITY = { negatif: (r) => r.dinilai && r.skor < 0, moderat: (r) => r.dinilai && r.skor === 0, positif: (r) => r.dinilai && r.skor > 0, tidak: (r) => !r.dinilai };

const VIEWS = {
  dataset: {
    label: "DATASET", title: "Dataset ulasan", intro: "Teks asli dari file yang diunggah, sebelum dibersihkan. Ulasan lanjutan ditulis di bawah ulasan utama.",
    placeholder: "Cari ulasan atau ID...", search: ["review_id", "review_text"],
    columns: [["review_id", "Review ID", null, "fix"], ["review_text", "Teks ulasan", (r) => r.review_text || <span className="muted">(kosong)</span>, "wide lines"]],
  },
  pembersihan: {
    label: "PEMBERSIHAN DATA", title: "Pembersihan data", intro: "Dikerjakan kode, tanpa AI. Periksa apa yang dibuang sebelum menjalankan ekstraksi.",
    placeholder: "Cari ID atau teks...", search: ["review_id", "teks_asli", "teks_dianalisis"],
    filter: { all: "Semua ulasan", options: [["template", "Ada isian yang dibuang"], ["dipakai", "Dipakai"], ["keluar", "Dikeluarkan"]],
      test: (r, v) => (v === "template" ? Boolean(r.isian_dibuang) : (r.status === "dipakai") === (v === "dipakai")) },
    empty: "Run ini dibuat sebelum ada tahap pembersihan, jadi teksnya tidak dibersihkan aplikasi.",
    columns: [["review_id", "Review ID", null, "fix"], ["status", "Status", (r) => <><span className={"pill " + (r.status === "dipakai" ? "pos" : "limited")}>{r.status}</span>{r.catatan && <small className="muted id">{r.catatan}</small>}</>],
      ["isian_dibuang", "Isian yang dibuang", (r) => (r.isian_dibuang ? <span className="struck">{r.isian_dibuang}</span> : "–"), "wide lines"],
      ["teks_dianalisis", "Teks yang dianalisis", (r) => r.teks_dianalisis || "–", "wide lines"]],
  },
  ekstraksi: {
    label: "EKSTRAKSI CR", title: "Ekstraksi customer requirements", intro: "Periksa setiap rumusan CR dan kutipan literal dari ulasan.",
    placeholder: "Cari CR, ID, atau evidence...", search: ["id_cr", "rumusan_cr", "kutipan"],
    filter: { all: "Semua kategori", options: [["product", "product"], ["non_product", "non_product"], ["uncertain", "uncertain"]], test: (r, v) => r.aspect_type === v },
    columns: [["id_cr", "ID CR", null, "fix"], ["rumusan_cr", "Rumusan CR", null, "wide"], ["aspect_type", "Jenis aspek", (r) => <span className={"pill " + (r.aspect_type === "product" ? "pos" : "")}>{r.aspect_type}</span>],
      ["kutipan", "Kutipan", quote, "wide"], ["review_id", "Review ID", null, "fix"]],
  },
  polaritas: {
    label: "POLARITAS", title: "Penilaian polaritas", intro: "Skor pemenuhan CR berdasarkan evidence produk, bukan rating bintang.",
    placeholder: "Cari CR, ID, atau evidence...", search: ["id_cr", "rumusan_cr", "kutipan", "alasan"],
    filter: { all: "Semua skor", options: [["negatif", "Negatif"], ["moderat", "Moderat (0)"], ["positif", "Positif"], ["tidak", "Tidak dinilai"]], test: (r, v) => POLARITY[v](r) },
    columns: [["id_cr", "ID CR", null, "fix"], ["rumusan_cr", "Rumusan CR", null, "wide"], ["kutipan", "Kutipan", quote, "wide"], ["skor", "Skor", (r) => <Score rated={r.dinilai} value={r.skor} />], ["alasan", "Alasan", null, "wide"]],
  },
  konsolidasi: {
    label: "KONSOLIDASI", title: "Konsolidasi Master CR", intro: "CR digabung hanya bila semua anggotanya dinilai bermakna sama. Rumusan wakil diambil apa adanya dari anggotanya.",
    placeholder: "Cari Master CR atau anggotanya...", search: ["id_master", "rumusan_cr", "anggota"],
    filter: { all: "Semua Master CR", options: [["gabungan", "Hasil gabungan"], ["tunggal", "Anggota tunggal"]], test: (r, v) => (r.jumlah_anggota > 1) === (v === "gabungan") },
    columns: [["id_master", "ID Master", null, "fix"], ["rumusan_cr", "Rumusan wakil", null, "wide"], ["anggota", "Anggota", (r) => r.anggota.split(" | ").map((x) => <div key={x}>{x}</div>), "wide"],
      ["jumlah_ulasan", "Ulasan", null, "num"], ["jumlah_kutipan", "Kutipan", null, "num"]],
  },
  log: {
    label: "EXECUTION LOG", title: "Execution log", intro: "Setiap percobaan panggilan API, termasuk yang gagal, beserta semua tokennya.",
    placeholder: "Cari ID, tahap, model, atau galat...", search: ["stage", "item", "model", "error"],
    filter: { all: "Semua panggilan", options: [["gagal", "Gagal"], ["lolos", "Lolos"]], test: (r, v) => Boolean(r.error) === (v === "gagal") },
    dense: true,
    columns: [["time", "Waktu", (r) => r.time?.slice(5).replace("T", " "), "fix"],
      ["stage", "Tahap", (r) => <>{r.stage}<small className="muted id">{r.model?.split("/").pop()}</small></>], ["item", "ID", (r) => r.item ?? "–", "fix"],
      ...TOKENS.map(([key, label]) => [key, label, (r) => number(r[key]), "num"]),
      ["seconds", "Detik", (r) => number(r.seconds, 1), "num"], ["cost_usd", "Biaya", (r) => (r.cost_usd == null ? "–" : "$" + number(r.cost_usd, 5)), "num"],
      ["error", "Hasil", (r) => <>{r.error ? <span className="bad-text">{r.error}</span> : "Lolos"}<small className="muted id fix">percobaan {r.attempt}</small></>]],
  },
};

export default function Stage({ page, run }) {
  const view = VIEWS[page];
  const reviewable = !DEMO && run.status === "done" && ["ekstraksi", "polaritas", "konsolidasi"].includes(page);
  const [checking, setChecking] = useState(true);
  // Tahap berubah saat run berjalan; log bertambah pada setiap panggilan
  const { data, error } = useData(`/runs/${run.id}/stage/${page}`, `${run.status} ${run.step} ${page === "log" ? run.done : ""}`);
  const { data: results } = useData(page === "konsolidasi" && run.status === "done" ? `/runs/${run.id}/results` : null, run.status);
  return (
    <>
      <PageHead label={view.label} title={view.title} intro={view.intro}>
        {reviewable && (
          <div className="tabs" role="group" aria-label="Tampilan">
            <button aria-pressed={checking} onClick={() => setChecking(true)}>Periksa</button>
            <button aria-pressed={!checking} onClick={() => setChecking(false)}>Tabel</button>
          </div>
        )}
        {data?.length > 0 && <a className="button" download href={fileUrl(`/runs/${run.id}/stage/${page}/csv`)}>↓ Unduh CSV tahap ini</a>}
      </PageHead>
      {reviewable && checking ? <Review page={page} run={run} /> : <Results page={page} run={run} view={view} data={data} error={error} results={results} />}
    </>
  );
}

function Results({ page, run, view, data, error, results }) {
  return (
    <>
      <Alert>{error}</Alert>
      {!data && !error && <p className="muted">Memuat...</p>}
      {page === "pembersihan" && run.cleaning && <section className="card"><CleaningFacts info={run.cleaning} /></section>}
      {page === "log" && data?.length > 0 && <Usage rows={data} />}
      {data && <DataTable rows={data} {...view} empty={view.empty ?? "Tahap ini belum menghasilkan data. Lihat halaman Run ANDAL."} />}
      {results?.conflicts.length > 0 && (
        <section className="card">
          <h2>Perlu diperiksa: {results.conflicts.length} pasangan mirip yang tidak digabung</h2>
          <p className="muted">Model menilai pasangan ini bermakna sama, tetapi tidak semua anggota kelompoknya dinilai sama{run.pairing === "embedding" && " atau sempat dibandingkan (tersaring embedding)"}.</p>
          <ul>{results.conflicts.map((c) => <li key={c.pair_id}>“{c.cr_a}” dan “{c.cr_b}”</li>)}</ul>
        </section>
      )}
    </>
  );
}

/** Token dan biaya per tahap. Panggilan yang gagal ikut dihitung, karena tetap dapat ditagih. */
function Usage({ rows }) {
  const sum = (list, key) => (list.some((r) => r[key] != null) ? list.reduce((n, r) => n + (r[key] ?? 0), 0) : null);
  const stages = [...new Set(rows.map((r) => r.stage))].map((stage) => [stage, rows.filter((r) => r.stage === stage)]);
  return (
    <section className="card">
      <h2>Pemakaian token dan biaya</h2>
      <div className="scroll">
        <table className="dense usage">
          <thead>
            <tr><th>Tahap</th><th className="num">Panggilan</th>{TOKENS.map(([key, label]) => <th key={key} className="num">{label}</th>)}<th className="num">Biaya</th></tr>
          </thead>
          <tbody>
            {[...stages, ["Total", rows]].map(([name, list]) => (
              <tr key={name}>
                <td>{name}</td>
                <td className="num">{number(list.length)}</td>
                {TOKENS.map(([key]) => <td key={key} className="num">{number(sum(list, key))}</td>)}
                <td className="num">${number(sum(list, "cost_usd") ?? 0, 4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">Total = Input + Output. Cache sudah termasuk Input, dan Reasoning sudah termasuk Output, jadi jangan dijumlahkan lagi. Tanda – berarti tidak tercatat.</p>
    </section>
  );
}
