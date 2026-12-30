import { DEMO, fileUrl } from "./api.js";
import { date, number } from "./format.js";
import { MapCard } from "./PriorityMap.jsx";
import { PriorityTable } from "./Results.jsx";
import { Alert, PageHead, useData } from "./ui.jsx";

export default function Overview({ run }) {
  const done = run.status === "done";
  const key = `${run.status} ${run.step}`;
  const { data: extraction } = useData(`/runs/${run.id}/stage/ekstraksi`, key);
  const { data: polarity } = useData(`/runs/${run.id}/stage/polaritas`, key);
  const { data: results, error } = useData(done ? `/runs/${run.id}/results` : null, key);

  const { data: origin } = useData(run.parent && done && !DEMO ? `/runs/${run.id}/origin` : null, key);

  const crs = extraction?.length ? new Set(extraction.map((r) => r.id_cr)).size : null;
  const masters = results?.rows.length ?? null;
  const selected = results?.rows.filter((r) => r.selected).length ?? null;
  const limited = results?.rows.filter((r) => r.selected && r.evidence_status !== "cukup").length;
  const link = (page) => `#/run/${run.id}/${page}`;

  return (
    <>
      <PageHead label="OVERVIEW" title={run.product} intro={`Analisis ulasan pelanggan · hasil eksploratif · ${date(run.created)}${run.note ? ` · ${run.note}` : ""}`}>
        {done && <a className="button" download href={fileUrl(`/runs/${run.id}/excel`)}>↓ Excel report</a>}
        {done && <a className="button" download href={fileUrl(`/runs/${run.id}/csv`)}>↓ CSV lengkap</a>}
        {done && <a className="button primary" title="Excel, semua CSV, JSON asli, gambar, dan execution log" download href={fileUrl(`/runs/${run.id}/all`)}>↓ Unduh semua (ZIP)</a>}
      </PageHead>
      <Alert>{error}</Alert>
      {!done && <p className="notice warn">Run ini belum selesai. <a href={link("run")}>Buka halaman Run ANDAL</a> untuk melanjutkan.</p>}
      {done && (
        <p className="notice warn">
          <strong>Belum divalidasi manusia.</strong> CR, skor, dan penggabungan dibuat oleh model AI. Baca kutipannya sebelum mengambil keputusan.
          {limited > 0 && ` ${limited} dari ${selected} kandidat memiliki bukti terbatas.`}
          {run.excluded.length > 0 && ` ${run.excluded.length} ulasan tidak ikut dianalisis karena gagal diproses.`}
        </p>
      )}
      {run.parent && (
        <p className="notice warn">
          Versi terkoreksi oleh satu peneliti yang melihat jawaban AI. {number(run.checked.cr)} dari {number(run.checked.total)} CR hasil AI sudah diputuskan; sisanya dipakai apa adanya.
        </p>
      )}
      {origin && results && <Compare origin={origin} rows={results.rows.filter((r) => r.selected)} />}
      <dl className="tiles">
        <div><dt>Ulasan</dt><dd>{number(run.reviews)}</dd><small>{run.cleaning ? `dari ${number(run.cleaning.rows)} baris, setelah dibersihkan` : `${number(run.reviews_filled)} berisi teks`}</small></div>
        <div><dt>CR terekstraksi</dt><dd>{number(crs)}</dd><small>Semua jenis aspek</small></div>
        <div><dt>Master CR</dt><dd>{number(masters)}</dd><small>Setelah konsolidasi</small></div>
        <div className="accent"><dt>Kandidat HoQ</dt><dd>{number(selected)}</dd><small>Underserved</small></div>
      </dl>
      <div className="split">
        <MapCard results={results} runId={run.id} />
        <section className="card">
          <h2>Alur analisis</h2>
          <p className="muted">Telusuri output setiap tahap</p>
          <ul className="flow">
            {[
              ["pembersihan", "Pembersihan data", "Ulasan yang dianalisis", run.reviews],
              ["ekstraksi", "Ekstraksi CR", "Kebutuhan dan kutipan", crs],
              ["polaritas", "Penilaian polaritas", "Evidence produk", polarity?.length || null],
              ["konsolidasi", "Konsolidasi", "Master CR", masters],
              ["prioritas", "Prioritisasi", "CR dengan opportunity", results ? results.rows.filter((r) => r.opportunity != null).length : null],
              ["kandidat", "Kandidat HoQ", "Wilayah underserved", selected],
            ].map(([page, title, note, n]) => (
              <li key={page}>
                <a href={link(page)}>
                  <span className={n == null ? "check off" : "check"} aria-hidden="true">{n == null ? "·" : "✓"}</span>
                  <span><strong>{title}</strong><small>{note}</small></span>
                  <b>{number(n)}</b>
                </a>
              </li>
            ))}
          </ul>
        </section>
      </div>
      {results && (
        <section className="card">
          <div className="row spread">
            <div>
              <h2>Kebutuhan prioritas</h2>
              <p className="muted">Kandidat untuk dilanjutkan ke HoQ</p>
            </div>
            <a className="button" href={link("kandidat")}>Lihat kandidat</a>
          </div>
          {selected > 0 ? <PriorityTable rows={results.rows.filter((r) => r.selected)} reviews={results.reviews} /> : <p className="muted">Tidak ada CR di wilayah underserved.</p>}
          <p className="note">Evidence terbatas perlu diperiksa sebelum keputusan desain. CR yang paling sering disebut selalu masuk underserved bila punya skor, walaupun banyak dipuji. HoQ di sini belum mencakup matriks CR–EC.</p>
        </section>
      )}
    </>
  );
}

/** Kandidat HoQ sebelum dan sesudah koreksi. */
function Compare({ origin, rows }) {
  const list = (title, items) => (
    <div>
      <h3>{title}</h3>
      {items.length === 0 && <p className="muted">Tidak ada kandidat.</p>}
      <ul>{items.map((r) => <li key={r.cr}>{r.cr}<small className="muted id">{number(r.reviews)} ulasan · I {number(r.importance, 2)} · S {number(r.satisfaction, 2)} · O {number(r.opportunity, 2)}</small></li>)}</ul>
    </div>
  );
  return (
    <section className="card">
      <div className="row spread"><h2>Kandidat HoQ sebelum dan sesudah koreksi</h2><a href={`#/run/${origin.id}/overview`}>Buka run asal</a></div>
      <div className="columns">{list("Asli AI", origin.rows)}{list("Terkoreksi", rows)}</div>
    </section>
  );
}
