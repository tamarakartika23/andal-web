import { useState } from "react";
import { duration, number, STATUS, usd } from "./format.js";
import KeyForm from "./KeyForm.jsx";
import { PageHead } from "./ui.jsx";

const STEPS = [
  ["ekstraksi", "Mencari kebutuhan di setiap ulasan"],
  ["polaritas", "Menilai kepuasan pada setiap kutipan"],
  ["embedding", "Menyaring pasangan yang mirip (embedding)"],
  ["relasi", "Membandingkan pasangan kebutuhan"],
  ["wakil", "Memilih rumusan wakil"],
  ["hasil", "Menghitung prioritas"],
];
const CHOICES = [
  ["ekstraksi", "Ekstraksi CR", "ulasan"],
  ["polaritas", "Polaritas", "ulasan"],
  ["relasi", "Relasi antar-CR dan rumusan wakil", "pasangan"],
];

export default function Run({ run, act, status, setStatus }) {
  const [busy, setBusy] = useState(false);
  const running = run.status === "running";
  const filtered = run.pairing === "embedding";
  const send = async (path, data) => {
    setBusy(true);
    await act(path, data);
    setBusy(false);
  };

  return (
    <>
      <PageHead label="RUN API" title={run.product} intro={`${number(run.reviews)} ulasan${run.cleaning ? " bersih" : ""} dari ${run.source}. Biaya sejauh ini ${usd(run.cost_usd)}.`}>
        {!running && run.status !== "created" && <a className="button" href={`/api/runs/${run.id}/export`}>↓ Ekspor run ini</a>}
      </PageHead>

      <section className={"card run-status " + run.status} role="status">
        <div className="row spread"><h2>{statusTitle(run)}</h2><span className={"tag " + run.status}>{STATUS[run.status]}</span></div>
        <Progress run={run} />
        {running && <button onClick={() => send("cancel")} disabled={busy || !!run.message}>Hentikan</button>}
        {running && run.message && <p className="muted">{run.message}</p>}
        {run.status === "done" && (
          <>
            {run.history?.file && <p className="muted">Cadangan: <code>riwayat/{run.history.file}</code>. Supaya ikut ke GitHub, buka GitHub Desktop, lalu Commit dan Push. File itu memuat teks ulasan dan hasil run, tanpa API key; siapa pun yang dapat membuka repo dapat membacanya.</p>}
            {run.history?.error && <p className="notice warn">Run ini tidak masuk folder riwayat. {run.history.error}</p>}
            <a className="button primary" href={`#/run/${run.id}/overview`}>Lihat hasil</a>
          </>
        )}
      </section>

      <Models run={run} status={status} busy={busy} choose={(models) => send("models", models)} choosePairing={(pairing) => send("pairing", { pairing })} />

      {run.status !== "done" && !running && <KeyForm status={status} setStatus={setStatus} />}

      {run.parent && (
        <p className="notice warn">
          Versi terkoreksi dari <a href={`#/run/${run.parent}/overview`}>run {run.parent}</a>. {number(run.checked.cr)} dari {number(run.checked.total)} CR hasil AI sudah diputuskan; sisanya dipakai apa adanya.
        </p>
      )}

      {run.status === "created" && run.parent && (
        <section className="card">
          <h2>Jalankan versi terkoreksi</h2>
          <p>Jawaban run asal dipakai lagi. AI hanya menilai polaritas CR yang dikoreksi atau ditambahkan ({number(run.estimate.calls)} panggilan, sekitar {usd(run.estimate.cost_usd)}), lalu membandingkannya dengan CR lain.</p>
          <button className="primary" disabled={busy || !status?.key_set} onClick={() => send("start")}>Mulai run</button>
        </section>
      )}

      {run.status === "created" && !run.parent && (
        <section className="card">
          <h2>Tahap 1: ekstraksi dan polaritas</h2>
          <p>
            Sampai {number(run.estimate.calls)} panggilan API, perkiraan biaya {usd(run.estimate.cost_usd)}
            {run.estimate.seconds ? ` dan waktu ${duration(run.estimate.seconds)}` : ""}. Setelah itu aplikasi berhenti dan menunjukkan jumlah pasangan sebelum melanjutkan.
          </p>
          <button className="primary" disabled={busy || !status?.key_set} onClick={() => send("start")}>Mulai run</button>
        </section>
      )}

      {run.status === "waiting" && (
        <section className="card">
          <h2>Tahap 2: bandingkan pasangan</h2>
          <p>Ditemukan <strong>{number(run.candidates)} kebutuhan produk unik</strong>. {run.parent
            ? `${number(run.pairs)} pasangan belum pernah dibandingkan. ${number(run.pairs_known)} pasangan lain memakai jawaban run asal dan keputusan Anda.`
            : filtered
            ? `Dari ${number(run.pairs_all)} pasangan, embedding memilih ${number(run.pairs)} yang cukup mirip untuk dibandingkan model. Sisanya dicatat "tidak dibandingkan".`
            : "Untuk menemukan yang bermakna sama, semuanya dibandingkan satu per satu."}</p>
          <dl className="facts">
            <div><dt>Pasangan</dt><dd>{number(run.pairs)}</dd></div>
            <div><dt>Panggilan API</dt><dd>{number(run.pair_calls)}</dd></div>
            <div><dt>Perkiraan biaya</dt><dd>{usd(run.pair_cost_usd)}</dd></div>
            {run.pair_seconds != null && <div><dt>Perkiraan waktu</dt><dd>{duration(run.pair_seconds)}</dd></div>}
          </dl>
          {run.pair_measured === false && <p className="notice warn">Model ini belum pernah dipakai untuk tahap relasi pada riset. Biaya dan waktunya hanya taksiran kasar dan bisa meleset jauh.</p>}
          <p className="muted">Biaya sebenarnya mengikuti OpenRouter. Anda dapat menghentikan dan melanjutkannya kapan saja.</p>
          <button className="primary" disabled={busy} onClick={() => send("start", { approved_pairs: run.pairs })}>Setujui dan lanjutkan</button>
        </section>
      )}

      {(run.status === "failed" || run.status === "stopped") && (
        <section className="card">
          <p className={"notice " + (run.status === "failed" ? "bad" : "warn")}>{run.message || "Run belum selesai."}</p>
          {run.failed.length > 0 && (
            <ul className="failures">{run.failed.map((f) => <li key={f.review_id}><code>{f.review_id}</code> {f.error}</li>)}</ul>
          )}
          <div className="row">
            <button className="primary" disabled={busy} onClick={() => send("start")}>{run.status === "failed" ? "Coba lagi" : "Lanjutkan"}</button>
            {run.failed.length > 0 && <button disabled={busy} onClick={() => send("start", { exclude_failed: true })}>Lanjutkan tanpa {run.failed.length} ulasan ini</button>}
          </div>
          <p className="muted">Panggilan yang sudah berhasil tidak diulang dan tidak dibayar lagi.</p>
        </section>
      )}

      {run.status === "done" && (
        <section className="card">
          <h2>Halaman demo untuk dibagikan</h2>
          <p>Mengubah run ini menjadi situs statis yang hanya bisa dilihat, tanpa server dan API key. Unggah isi ZIP-nya ke GitHub Pages atau hosting lain.</p>
          <p className="notice warn">Siapa pun yang membuka halaman demo dapat membaca semua teks ulasan, kutipan, dan hasil run ini. Tombol ini hanya membuat file; belum ada yang diterbitkan.</p>
          <a className="button" download href={`/api/runs/${run.id}/demo`}>↓ Buat halaman demo (ZIP)</a>
        </section>
      )}
    </>
  );
}

function Models({ run, status, busy, choose, choosePairing }) {
  if (!status) return null;
  const chosen = { ...status.defaults, ...run.models };
  const editable = run.status !== "running" && run.status !== "done";
  const order = STEPS.map(([key]) => key);
  const started = run.started ?? (run.status === "created" ? [] : order.slice(0, order.indexOf(run.step) + 1));
  return (
    <section className="card">
      <h2>Model per tahap</h2>
      <p className="muted">{run.status === "running" ? "Hentikan run untuk mengganti model tahap yang belum dimulai." : "Setelan setiap model mengikuti run riset. Model sebuah tahap terkunci setelah tahap itu dimulai; untuk mencoba model lain, buat run baru."}</p>
      <div className="columns">
        {CHOICES.map(([stage, label, unit]) => {
          const model = status.models[chosen[stage]];
          const cost = model?.cost[stage];
          return (
            <div key={stage}>
              <label>
                {label}
                <select value={chosen[stage]} disabled={!editable || busy || started.includes(stage)} onChange={(e) => choose({ ...chosen, [stage]: e.target.value })}>
                  {Object.entries(status.models).map(([key, m]) => <option key={key} value={key}>{m.name}</option>)}
                </select>
              </label>
              {cost && (
                <p className="muted small">
                  Sekitar ${number(cost.usd * 1000, 2)} per 1.000 {unit}{!cost.measured && " (taksiran kasar, belum diukur)"}. {model.notes[stage] ?? model.notes.semua}
                </p>
              )}
            </div>
          );
        })}
        <div>
          <label>
            Pasangan CR yang dibandingkan
            <select value={run.pairing ?? "semua"} disabled={!editable || busy || started.includes("relasi")} onChange={(e) => choosePairing(e.target.value)}>
              <option value="embedding">Yang mirip saja (embedding)</option>
              <option value="semua">Semua pasangan</option>
            </select>
          </label>
          <p className="muted small">
            {run.pairing === "embedding"
              ? `${status.embedding.name}, top-k ${status.embedding.top_k}, kemiripan minimal ${number(status.embedding.threshold, 2)}. Lebih murah, tetapi CR yang sama dengan kata yang jauh berbeda dapat terlewat.`
              : "Paling lengkap, tetapi biaya tumbuh kuadratik terhadap jumlah CR."}
          </p>
        </div>
      </div>
    </section>
  );
}

const stepsOf = (run) => STEPS.filter(([key]) => key !== "embedding" || run.pairing === "embedding");
/** Langkah yang sedang atau terakhir dikerjakan; jumlah langkah bila selesai, -1 bila belum mulai. */
const position = (run) => (run.status === "done" ? stepsOf(run).length : run.status === "created" ? -1 : Math.max(0, stepsOf(run).findIndex(([key]) => key === run.step)));

function statusTitle(run) {
  const of = `langkah ${position(run) + 1} dari ${stepsOf(run).length}`;
  return { created: "Belum dijalankan", running: `Sedang berjalan: ${of}`, waiting: `Menunggu persetujuan Anda: ${of}`, stopped: `Dihentikan di ${of}`, failed: `Gagal di ${of}`, done: "Run selesai" }[run.status];
}

function Progress({ run }) {
  const at = position(run);
  return (
    <ol className="steps">
      {stepsOf(run).map(([key, label], i) => (
        <li key={key} className={i < at ? "past" : i === at ? "now" : ""}>
          <span>{label}</span>
          {i < at && <span className="done-mark">✓ selesai</span>}
          {i === at && run.status === "running" && run.total > 0 && (
            <>
              <progress value={run.done} max={run.total} aria-label={label} />
              <span className="muted">{number(run.done)} dari {number(run.total)}</span>
            </>
          )}
        </li>
      ))}
    </ol>
  );
}
