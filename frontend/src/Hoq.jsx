import { useCallback, useEffect, useState } from "react";
import { fileUrl, get, post, upload } from "./api.js";
import { date, number, usd } from "./format.js";
import KeyForm from "./KeyForm.jsx";
import { Stages } from "./Prompts.jsx";
import { Alert, DataTable, PageHead, useData, Versions } from "./ui.jsx";

const TYPES = [
  ["journal_article", "Artikel jurnal"], ["systematic_review", "Tinjauan sistematis"], ["thesis", "Tesis atau disertasi"], ["technical_report", "Laporan uji"],
  ["standard", "Standar"], ["patent", "Paten"], ["product_listing", "Spesifikasi produk"], ["promotional", "Promosi atau brosur"], ["other", "Lainnya"],
];
export const typeName = (value) => TYPES.find(([key]) => key === value)?.[1] ?? (value || "Jenis belum diisi");
const MODELS = [["ekstraksi_ec", "Ekstraksi EC"], ["relasi_ec", "Relasi antar-EC"], ["wakil_ec", "Rumusan wakil"]];
const SUBSTAGE = {
  indeks: "Membaca dokumen (embedding)", retrieval: "Mencari potongan yang relevan", ekstraksi_ec: "Mencari EC", verifikasi_kutipan: "Memeriksa kutipan", exact_deduplication: "Menggabungkan yang identik",
  relasi_ec: "Membandingkan pasangan EC", pengelompokan: "Mengelompokkan", wakil_ec: "Memilih rumusan wakil", master_ec: "Menyusun Master EC",
  joint: "Menilai hubungan dan arah", usulan_nol: "Memeriksa sel tanpa bukti dokumen", terapkan_usulan_nol: "Menerapkan usulan 0", agregasi_arah: "Merangkum arah per EC", atap: "Menilai korelasi antar-EC", interaksi_desain: "Menghitung sinergi dan trade-off", technical_prioritization: "Menghitung prioritas teknis", koreksi_manusia: "Menerapkan koreksi manusia",
};
const KIND = { llm: "Panggilan AI", embedding: "Embedding", retrieval: "Pencarian", deterministic: "Dihitung kode", human: "Penilaian manusia" };
export const MODULE = { ec: "EC Discovery", mapping: "Mapping CR–EC", roof: "Atap", priority: "Prioritas teknis" };
export const EVIDENCE = { mendukung: "Mendukung", kondisional: "Bersyarat", membantah: "Membantah" };
const RUN_STATUS = { done: "Selesai", running: "Berjalan", stopped: "Dihentikan", failed: "Gagal" };

/** Keadaan HoQ untuk run ini; dimuat ulang selama analisis berjalan. */
export function useHoq(run) {
  const [state, setState] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(() => get(`/hoq/run/${run.id}`).then((x) => { setState(x); setError(""); }, (e) => setError(e.message)), [run.id]);
  useEffect(() => { if (run.status === "done") load(); }, [load, run.status]);
  const busy = state?.job?.status === "running";
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(load, 1500);
    return () => clearInterval(timer);
  }, [busy, load]);
  return { state, setState, error, setError, load };
}

export const NotYet = () => <section className="card"><p className="muted">Selesaikan run CR ini dulu. EC Discovery memakai kandidat HoQ dari run yang selesai.</p></section>;

/** Tulisan tetap tentang CR mana yang dipakai, supaya sumbernya tidak pernah tersirat. */
function Source({ source }) {
  const checked = source.review_status.polaritas;
  return (
    <p className="muted">
      CR {source.output_version} dari run {source.module_run_id}.{checked.total > 0 && ` ${number(checked.decided)} dari ${number(checked.total)} skor polaritas sudah diperiksa; pemeriksaan tidak wajib.`}
    </p>
  );
}

const FLOW = {
  ec: [["indeks", "Membaca dokumen"], ["retrieval", "Mencari potongan yang relevan"], ["ekstraksi_ec", "Mengusulkan EC"], ["relasi_ec", "Membandingkan pasangan EC"], ["wakil_ec", "Memilih rumusan wakil dan menyusun Master EC"]],
  mapping: [["indeks", "Membaca dokumen"], ["retrieval", "Mencari potongan yang relevan"], ["joint", "Menilai skor dan arah setiap pasangan CR–EC"], ["usulan_nol", "Memeriksa sel yang tidak dibahas dokumen"], ["prioritas", "Menghitung prioritas teknis"]],
  roof: [["indeks", "Membaca dokumen"], ["retrieval", "Mencari potongan yang relevan"], ["atap", "Menilai korelasi setiap pasangan EC"], ["interaksi", "Menghitung sinergi dan trade-off"]],
};

const SKIPPABLE = { ekstraksi_ec: 1, relasi_ec: 1, wakil_ec: 1, joint: 1, usulan_nol: 1, atap: 1 }; // langkah yang memakai AI

/** Status run satu modul: belum, sedang di langkah berapa, berhenti di mana, atau selesai. last = run terakhir modul ini, atau undefined. */
export function RunStatus({ module, job, last, cancel, disabled, children }) {
  const mine = job?.module === module ? job : null;
  const steps = FLOW[module];
  const state = mine && mine.status !== "done" ? mine.status : last?.status ?? "none";
  const at = state === "done" ? steps.length : state === "none" ? -1 : Math.max(0, steps.findIndex(([key]) => key === mine?.substage));
  const title = {
    none: "Belum pernah dijalankan", running: `Sedang berjalan: langkah ${at + 1} dari ${steps.length}`, done: "Run selesai",
    stopped: mine ? `Dihentikan di langkah ${at + 1} dari ${steps.length}` : "Run terakhir dihentikan", failed: mine ? `Gagal di langkah ${at + 1} dari ${steps.length}` : "Run terakhir gagal",
  }[state];
  const skipped = (key) => state === "done" && last && key in SKIPPABLE && !(key in last.models); // langkah yang belum ada saat run ini dibuat
  const known = state !== "none" && (mine || state === "done");
  return (
    <section className={"card run-status " + state} role="status">
      <div className="row spread"><h2>{title}</h2><span className={"tag " + state}>{state === "none" ? "Belum dijalankan" : RUN_STATUS[state]}</span></div>
      {state === "done" && last && <p className="muted">Selesai {date(last.finished ?? last.created)} dengan {[...new Set(Object.values(last.models))].join(", ")}{last.parent && ", versi terkoreksi"}.</p>}
      <ol className="steps">
        {steps.map(([key, label], i) => (
          <li key={key} className={known && i < at ? "past" : known && i === at ? "now" : ""}>
            <span>{label}</span>
            {known && i < at && (skipped(key) ? <span className="muted">belum ada di run ini</span> : <span className="done-mark">✓ selesai</span>)}
            {state === "running" && i === at && mine?.total > 0 && <><progress value={mine.done} max={mine.total} aria-label={label} /><span className="muted">{number(mine.done)} dari {number(mine.total)}</span></>}
          </li>
        ))}
      </ol>
      {state === "running" && (mine?.message ? <p className="muted">{mine.message}</p> : <button disabled={disabled} onClick={cancel}>Hentikan</button>)}
      {(state === "stopped" || state === "failed") && <p className={"notice " + (state === "failed" ? "bad" : "warn")}>{mine?.message || last?.message} Yang sudah berhasil tidak diulang dan tidak dibayar lagi.</p>}
      {state === "done" && last && !last.current_prompts && <p className="notice warn">Hasil ini dibuat dengan versi prompt lama. Klik Jalankan ulang di bawah untuk memakai versi sekarang; jawaban yang promptnya tidak berubah dipakai lagi tanpa biaya.</p>}
      {state === "done" && children}
    </section>
  );
}

/** Kemajuan analisis yang sedang berjalan, atau alasan berhentinya. Satu pekerjaan berbayar pada satu waktu. */
export function Job({ job, cancel, disabled, except }) {
  if (!job || job.module === except) return null;
  if (job.status === "running") return (
    <section className="card">
      <h2>{MODULE[job.module]} sedang berjalan</h2>
      <p role="status">{SUBSTAGE[job.substage] ?? job.substage}{job.total > 0 && <> <progress value={job.done} max={job.total} aria-label="Kemajuan" /> {number(job.done)} dari {number(job.total)}</>}</p>
      {job.message ? <p className="muted">{job.message}</p> : <button disabled={disabled} onClick={cancel}>Hentikan</button>}
    </section>
  );
  return job.status === "done" ? null : <p className={"notice " + (job.status === "failed" ? "bad" : "warn")} role="alert">{MODULE[job.module]}: {job.message}</p>;
}

/* ---------- dokumen teknis ---------- */

export function Documents({ run }) {
  const { state, setState, error, setError, load } = useHoq(run);
  const [queue, setQueue] = useState([]);
  const [type, setType] = useState("journal_article");
  const [over, setOver] = useState(false);
  const product = state?.product;
  const sending = queue.some((q) => !q.done);

  async function send(files) {
    const list = [...files].map((file) => ({ file, name: file.name, done: false, error: "" }));
    if (!list.length) return;
    setQueue(list);
    for (const item of list) {
      const result = await upload(`/hoq/products/${product.product_id}/documents`, { file: item.file, source_type: type }).then(() => "", (e) => e.message);
      setQueue((q) => q.map((x) => (x.file === item.file ? { ...x, done: true, error: result } : x)));
    }
    await load();
  }
  async function change(doc, body) {
    setError("");
    try {
      await post(`/hoq/products/${product.product_id}/documents/${doc.doc_id}`, body);
    } catch (e) {
      setError(e.message);
    }
    await load();
  }

  const used = product?.documents.filter((d) => d.active ?? true) ?? [];
  const failed = queue.filter((q) => q.error);
  return (
    <>
      <PageHead label="EC" title="Dokumen teknis" intro="Sumber engineering characteristics. Unggah dokumen yang membahas kebutuhan pelanggan di bawah.">
        {used.length > 0 && state.source.items.length > 0 && <a className="button primary" href={`#/run/${run.id}/ec`}>Lanjut ke EC Discovery</a>}
      </PageHead>
      <Alert>{error}</Alert>
      {run.status !== "done" && <NotYet />}
      {state && (
        <>
          <section className="card">
            <h2>Kebutuhan yang dicari EC-nya</h2>
            <Source source={state.source} />
            {state.source.items.length === 0 ? <p className="notice warn">{state.source.reason}</p> : <CrList items={state.source.items} />}
          </section>
          <Product key={product?.product_id ?? "none"} state={state} run={run} disabled={sending} change={setState} />
          {product && (
            <section className="card">
              <h2>Unggah dokumen</h2>
              <p className="muted">PDF, Word (.docx), atau TXT yang teksnya bisa disorot. PDF hasil pindaian belum bisa dibaca.</p>
              <label className="short">
                Jenis dokumen yang akan diunggah
                <select value={type} onChange={(e) => setType(e.target.value)}>{TYPES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select>
              </label>
              <label className={"drop" + (over ? " over" : "")} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
                onDrop={(e) => { e.preventDefault(); setOver(false); if (!sending) send(e.dataTransfer.files); }}>
                <span><b>Pilih dokumen</b> atau seret ke sini. Boleh beberapa sekaligus.</span>
                <input type="file" multiple accept=".pdf,.docx,.txt" disabled={sending} onChange={(e) => { const files = [...e.target.files]; e.target.value = ""; send(files); }} />
              </label>
              {queue.length > 0 && <p role="status">{sending ? `Membaca ${number(queue.filter((q) => q.done).length + 1)} dari ${number(queue.length)} dokumen...` : `${number(queue.length - failed.length)} dari ${number(queue.length)} dokumen berhasil dibaca.`}</p>}
              {failed.length > 0 && <ul className="failures bad-text">{failed.map((q) => <li key={q.name}>{q.name}: {q.error}</li>)}</ul>}
              <p className="note">Dokumen hanya tersimpan di komputer ini dan tidak ikut ke GitHub. Saat analisis berjalan, potongan teksnya dikirim ke OpenRouter.</p>
            </section>
          )}
          {product && (
            <section className="card">
              <h2>Dokumen {product.name}</h2>
              {product.documents.length === 0 ? <p className="muted">Belum ada dokumen.</p> : (
                <>
                  <p className="muted">{number(used.length)} dari {number(product.documents.length)} dokumen dipakai, {number(used.reduce((n, d) => n + d.versions.at(-1).chunks, 0))} potongan teks. Hapus centang untuk tidak memakainya di analisis berikutnya.</p>
                  <ul className="docs">
                    {product.documents.map((d) => <Doc key={d.doc_id + JSON.stringify(d)} doc={d} product={product.product_id} change={(body) => change(d, body)} />)}
                  </ul>
                </>
              )}
            </section>
          )}
        </>
      )}
    </>
  );
}

const CrList = ({ items }) => (
  <ul className="crs">{items.map((c) => <li key={c.cr_id}><b>{c.cr_label}</b><span className="muted">{c.cr_id} · Opportunity {number(c.opportunity_score, 2)} · {number(c.review_count)} ulasan</span></li>)}</ul>
);

function Product({ state, run, disabled, change }) {
  const [adding, setAdding] = useState(!state.product && state.products.length === 0);
  const [name, setName] = useState(run.product);
  const [error, setError] = useState("");
  const choose = async (body) => {
    setError("");
    try {
      change(await post(`/hoq/run/${run.id}/product`, body));
      setAdding(false);
    } catch (e) {
      setError(e.message);
    }
  };
  return (
    <section className="card">
      <h2>Produk</h2>
      <p className="muted">Dokumen melekat pada produk, jadi bisa dipakai lagi oleh run lain tanpa diunggah ulang.</p>
      {state.products.length > 0 && !adding && (
        <div className="row bottom">
          <label className="short">
            Produk untuk run ini
            <select value={state.product?.product_id ?? ""} disabled={disabled} onChange={(e) => choose({ product_id: e.target.value })}>
              {!state.product && <option value="" disabled>Pilih produk</option>}
              {state.products.map((p) => <option key={p.product_id} value={p.product_id}>{p.name} ({p.documents} dokumen)</option>)}
            </select>
          </label>
          <button disabled={disabled} onClick={() => setAdding(true)}>Produk baru</button>
        </div>
      )}
      {adding && (
        <form onSubmit={(e) => { e.preventDefault(); choose({ name }); }}>
          <label className="short">
            Nama produk
            <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} />
            <small className="muted">Ikut dikirim ke AI. Tulis nama produknya saja, tanpa keterangan run.</small>
          </label>
          <div className="row">
            <button className="primary" disabled={!name.trim()}>Buat produk</button>
            {state.products.length > 0 && <button type="button" onClick={() => setAdding(false)}>Batal</button>}
          </div>
        </form>
      )}
      <Alert>{error}</Alert>
    </section>
  );
}

function Doc({ doc, product, change }) {
  const v = doc.versions.at(-1);
  const active = doc.active ?? true;
  const [title, setTitle] = useState(v.title);
  const [removed, setRemoved] = useState(null);
  const show = () => (removed ? setRemoved(null) : get(`/hoq/products/${product}/documents/${doc.doc_id}/${v.version}/references`).then((x) => setRemoved(x.text), (e) => setRemoved(e.message)));
  return (
    <li className={active ? "" : "off"}>
      <input type="checkbox" checked={active} aria-label={`Pakai ${v.title}`} onChange={(e) => change({ active: e.target.checked })} />
      <div>
        <input value={title} aria-label={`Judul ${doc.doc_id}`} onChange={(e) => setTitle(e.target.value)} onBlur={() => title.trim() && title !== v.title && change({ title })} />
        <p className="meta">{doc.doc_id} · {number(v.chunks)} potongan teks · <a download href={fileUrl(`/hoq/products/${product}/documents/${doc.doc_id}/${v.version}/file`)}>{v.file_name}</a></p>
        <p className="meta">
          {v.references ? <>Daftar pustaka tidak dipakai: {v.references.place}, {number(v.references.words)} kata. <button className="small-button" aria-expanded={Boolean(removed)} onClick={show}>{removed ? "Tutup" : "Periksa"}</button></> : "Daftar pustaka tidak ditemukan, jadi seluruh teks dipakai."}
        </p>
        {removed && <pre className="removed">{removed}</pre>}
        {v.warnings.map((w) => <p key={w} className="notice warn">{w}</p>)}
        {v.source_type === "promotional" && active && <p className="meta">Klaim promosi belum tentu hasil pengukuran. Periksa EC yang hanya bersandar pada dokumen ini.</p>}
      </div>
      <select value={v.source_type} aria-label={`Jenis ${doc.doc_id}`} onChange={(e) => change({ source_type: e.target.value })}>
        {!TYPES.some(([key]) => key === v.source_type) && <option value={v.source_type}>{typeName(v.source_type)}</option>}
        {TYPES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select>
    </li>
  );
}

/* ---------- menjalankan EC Discovery ---------- */

export function EcRun({ run, status, setStatus }) {
  const { state, setState, error, setError } = useHoq(run);
  const [chosen, setChosen] = useState({});
  const [sending, setSending] = useState(false);
  const [fresh, setFresh] = useState(false);
  const act = async (path, body) => {
    setSending(true);
    setError("");
    try {
      setState(await post(`/hoq/run/${run.id}/${path}`, body));
    } catch (e) {
      setError(e.message);
    }
    setSending(false);
  };
  const job = state?.job;
  const running = job?.status === "running";
  const need = state?.estimate;
  const model = (stage) => chosen[stage] ?? state.default_model;
  const past = state?.analyses.flatMap((a) => a.runs.filter((m) => m.module === "ec").map((m) => ({ ...m, analysis: a }))).sort((a, b) => b.order - a.order) ?? [];
  const average = need?.average_usd[model("ekstraksi_ec")];
  const ran = past[0]?.status === "done";
  const docs = state?.product?.documents.filter((d) => d.active ?? true).length ?? 0;
  return (
    <>
      <PageHead label="EC" title="Jalankan EC Discovery" intro="Mencari engineering characteristics (EC) di dokumen teknis untuk setiap kandidat HoQ." />
      <Alert>{error}</Alert>
      {run.status !== "done" && <NotYet />}
      {state && (
        <>
          {!status?.key_set && status && <KeyForm status={status} setStatus={setStatus} />}
          <Job job={job} except="ec" disabled={sending} cancel={() => act("cancel")} />
          <RunStatus module="ec" job={job} last={past[0]} disabled={sending} cancel={() => act("cancel")}>
            {need && past[0]?.analysis.analysis_id !== state.current_analysis && <p className="notice warn">Dokumen atau CR-nya sudah berubah sejak run ini. Jalankan lagi supaya hasilnya memakai yang terbaru.</p>}
            <p className="row"><a className="button primary" href={`#/run/${run.id}/ekstraksi_ec`}>Baca dan periksa hasil</a><a className="button" href={`#/run/${run.id}/master`}>Lihat Master EC</a></p>
          </RunStatus>
          {!running && (
            <section className="card">
              <h2>{ran ? "Jalankan ulang" : "Yang akan dijalankan"}</h2>
              <Source source={state.source} />
              {!state.source.items.length ? <p className="notice warn">{state.source.reason}</p> : !need ? (
                <p className="notice warn">Belum ada dokumen teknis yang dipakai. <a href={`#/run/${run.id}/dokumen`}>Unggah dokumen</a></p>
              ) : (
                <>
                  <CrList items={state.source.items} />
                  <dl className="facts">
                    <div><dt>Produk</dt><dd className="textual">{state.product.name}</dd></div>
                    <div><dt>Dokumen</dt><dd>{number(docs)}</dd></div>
                    <div><dt>Panggilan ekstraksi</dt><dd>{number(need.calls)}</dd></div>
                    <div><dt>Potongan baru dibaca</dt><dd>{number(need.embedding.chunks)}</dd></div>
                  </dl>
                  <div className="columns">
                    {MODELS.map(([stage, label]) => (
                      <label key={stage}>{label}
                        <select value={model(stage)} onChange={(e) => setChosen({ ...chosen, [stage]: e.target.value })}>
                          {Object.entries(status?.models ?? {}).map(([key, m]) => <option key={key} value={key}>{m.name}</option>)}
                        </select>
                      </label>
                    ))}
                  </div>
                  <p className="muted">
                    Perkiraan embedding {usd(need.embedding.cost_usd)}. {average != null ? `Ekstraksi sekitar ${usd(average * need.calls)}, dari rata-rata log di komputer ini.` : "Biaya ekstraksi dengan model ini belum pernah tercatat di komputer ini."}
                    {" "}Setelah EC ditemukan, ditambah paling banyak 50 panggilan relasi dan beberapa panggilan rumusan wakil.
                  </p>
                  {ran && <label className="check"><input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} />Tanya AI dari awal, tanpa memakai jawaban lama (biaya penuh; berguna untuk melihat apakah jawabannya konsisten)</label>}
                  {ran && !fresh && <p className="muted">Bila dokumen, CR, dan modelnya sama, hasil yang ada dipakai lagi tanpa biaya.</p>}
                  <button className="primary" disabled={sending || !status?.key_set} onClick={() => { remember(run.id, undefined); act("ec", { approved_calls: need.calls, fresh, models: Object.fromEntries(MODELS.map(([s]) => [s, model(s)])) }); }}>{ran ? "Jalankan ulang" : "Setujui dan jalankan"}</button>
                </>
              )}
            </section>
          )}
          {past.length > 0 && (
            <section className="card">
              <h2>Riwayat EC Discovery run ini</h2>
              <ul className="runs">
                {past.map((m) => (
                  <li key={m.module_run_id}>
                    <a href={`#/run/${run.id}/master`} onClick={() => remember(run.id, m.module_run_id)}>
                      <strong>{m.status === "done" ? `${number(m.counts.master_ec)} Master EC${m.parent ? " · terkoreksi" : ""}` : "Belum selesai"}</strong>
                      <span className="muted">{date(m.created)} · {m.analysis.product_name} · {[...new Set(Object.values(m.models))].join(", ")}</span>
                      <span className={"tag " + m.status}>{RUN_STATUS[m.status]}</span>
                    </a>
                  </li>
                ))}
              </ul>
              <p className="muted small">Hasil lama tidak pernah ditimpa. Yang selesai dicadangkan ke <code>riwayat/hoq/</code>.</p>
            </section>
          )}
        </>
      )}
    </>
  );
}

/* ---------- membaca hasil ---------- */

const picked = {}; // run ANDAL -> run EC yang dipilih untuk dilihat, selama halaman terbuka
export const remember = (run, id) => { picked[run] = id; };

/** Pilihan run EC yang selesai, dan alamat API-nya. */
export function useEc(run) {
  const hoq = useHoq(run);
  const [, redraw] = useState(0);
  const done = hoq.state?.analyses.flatMap((a) => a.runs.filter((m) => m.module === "ec" && m.status === "done").map((m) => ({ ...m, analysis_id: a.analysis_id }))).sort((a, b) => b.order - a.order) ?? [];
  const current = done.find((m) => m.module_run_id === picked[run.id]) ?? done[0];
  const base = current ? `/hoq/analysis/${current.analysis_id}/ec/${current.module_run_id}` : null;
  const log = current ? `/hoq/analysis/${current.analysis_id}/run/${current.module_run_id}` : null;
  // Satu keluarga = jawaban AI asli dan semua versi terkoreksinya
  const parents = Object.fromEntries(done.map((m) => [m.module_run_id, m.parent]));
  const rootOf = (id) => (parents[id] ? rootOf(parents[id]) : id);
  const root = current && rootOf(current.module_run_id);
  const newest = (of) => done.find((m) => rootOf(m.module_run_id) === of)?.module_run_id;
  const use = (id) => { remember(run.id, id); redraw((n) => n + 1); };
  const originals = done.filter((m) => !m.parent);
  const chooser = current && (
    <>
      {originals.length > 1 && <label className="row">Hasil<select value={root} onChange={(e) => use(newest(e.target.value))}>{originals.map((m) => <option key={m.module_run_id} value={m.module_run_id}>{date(m.created)} · {m.counts.master_ec} EC</option>)}</select></label>}
      <Versions corrected={Boolean(current.parent)} has={newest(root) !== root} choose={(corrected) => use(corrected ? newest(root) : root)} />
    </>
  );
  const none = hoq.state && !current && <section className="card"><p className="muted">Belum ada hasil EC. <a href={`#/run/${run.id}/ec`}>Jalankan EC Discovery</a></p></section>;
  return { hoq, current, base, log, chooser, error: hoq.error, none: run.status !== "done" ? <NotYet /> : none };
}

export function MasterEc({ run }) {
  const { base, current, chooser, error, none } = useEc(run);
  const { data, error: failed } = useData(base);
  const [open, setOpen] = useState(null);
  const crs = Object.fromEntries((data?.cr ?? []).map((c) => [c.cr_id, c.cr_label]));
  const c = data?.run.counts;
  const show = { data, crs };
  return (
    <>
      <PageHead label="EC" title="Engineering characteristics" intro="Master EC, bukti, dan asalnya. Klik nama EC untuk membaca kutipannya.">
        {chooser}
        {data?.master_ec.length > 0 && <a className="button" download href={fileUrl(base + "/master_ec.csv")}>↓ CSV Master EC</a>}
        {data?.master_ec.length > 0 && <a className="button primary" href={`#/run/${run.id}/mapping`}>Lanjut ke HoQ</a>}
      </PageHead>
      <Alert>{error || failed}</Alert>
      {none}
      {data?.run.parent && <p className="notice warn">Versi terkoreksi dengan {number(data.run.correction.changes)} koreksi manusia.</p>}
      {data && (
        <>
          <dl className="tiles three">
            <div><dt>Kandidat HoQ</dt><dd>{number(c.cr)}</dd><small>CR {data.analysis.source.output_version}</small></div>
            <div><dt>Kandidat EC</dt><dd>{number(c.candidates)}</dd><small>{number(c.rejected)} ditolak pemeriksaan kode</small></div>
            <div className="accent"><dt>Master EC</dt><dd>{number(c.master_ec)}</dd><small>Setelah konsolidasi</small></div>
          </dl>
          <ol className="ladder" aria-label="Alur EC Discovery">
            {[["Dokumen", Object.keys(data.documents).length], ["Kandidat EC", c.candidates], ["Kutipan sah", c.candidates - c.rejected], ["Setelah yang identik digabung", c.unique], ["Pasangan dibandingkan", c.pairs], ["Master EC", c.master_ec]].map(([label, n]) => <li key={label}><b>{number(n)}</b>{label}</li>)}
          </ol>
          {!data.documents_here && <p className="notice warn">Hasil ini dari komputer lain. Kutipannya terbaca, tetapi isi dokumennya tidak ada di sini.</p>}
          <section className="card">
            <h2>Master EC</h2>
            {data.master_ec.length === 0 ? <p className="muted">Tidak ada EC yang didukung dokumen ini. Itu hasil yang sah: AI tidak boleh mengarang EC. Tambahkan dokumen yang membahas kebutuhan di bawah.</p> : (
              <div className="scroll">
                <table>
                  <thead><tr><th>ID</th><th>Engineering characteristic</th><th>Satuan</th><th>Untuk kebutuhan</th><th>Kandidat</th><th>Sumber</th></tr></thead>
                  <tbody>
                    {data.master_ec.map((m) => {
                      const shown = open === m.ec_id;
                      return [
                        <tr key={m.ec_id} className={shown ? "open" : ""}>
                          <td>{m.ec_id}</td>
                          <td><button className="link" aria-expanded={shown} onClick={() => setOpen(shown ? null : m.ec_id)}>{m.ec_name}</button><small className="muted id">{m.ec_definition}</small></td>
                          <td>{m.unit}</td>
                          <td>{m.origin_cr_ids.map((id) => crs[id] ?? id).join("; ")}</td>
                          <td>{m.candidate_ids.join(", ")}</td>
                          <td>{[...new Set(m.evidence.map((e) => e.doc_id))].join(", ")}</td>
                        </tr>,
                        shown && <tr key={m.ec_id + "+"} className="detail"><td colSpan={6}><EcDetail ec={m} {...show} /></td></tr>,
                      ];
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          <p className="note">Kode hanya memastikan kutipan benar-benar ada di dokumen. Apakah kutipan itu mendukung EC-nya masih perlu dinilai manusia.</p>
        </>
      )}
    </>
  );
}

export function PerCr({ data, crs }) {
  return (
    <section className="card">
      <h2>Hasil per kebutuhan</h2>
      <ul className="crs">
        {data.cr_status.map((s) => (
          <li key={s.cr_id}>
            <b>{crs[s.cr_id]}</b>
            <span className={"pill " + (s.accepted ? "pos" : "limited")}>{s.accepted ? `${number(s.accepted)} kandidat EC` : "Tidak ada bukti"}</span>
            {s.unknown_reason && <span className="muted">Alasan AI: {s.unknown_reason}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function EcDetail({ ec, data, crs }) {
  const unique = Object.fromEntries(data.unique.map((u) => [u.unique_id, u]));
  const labels = data.pair_labels.filter((l) => l.relation === "equivalent" && ec.member_ids.includes(l.ec_a) && ec.member_ids.includes(l.ec_b));
  return (
    <>
      <dl className="facts prompt-facts">
        <div><dt>Objek ukur</dt><dd>{ec.measurement_object}</dd></div>
        <div><dt>Kondisi ukur</dt><dd>{ec.measurement_condition || "Tidak disebutkan"}</dd></div>
        <div><dt>Nilai lebih besar berarti</dt><dd>{ec.scale_orientation === "searah" ? "Karakteristik lebih kuat" : "Karakteristik lebih lemah"}</dd></div>
      </dl>
      {[].concat(ec.human ?? []).map((h, i) => <p key={i} className="fix-note"><strong>Koreksi {h.by.role}</strong> (semula: {h.before}). {h.why}</p>)}
      {ec.flags.map((f) => <p key={f} className="notice warn">Perlu diperiksa: {f}.</p>)}
      {ec.member_ids.length > 1 && (
        <>
          <p>Gabungan dari: {ec.member_ids.map((m) => `“${unique[m].ec_name}”`).join(", ")}.</p>
          <ul>{labels.map((l) => <li key={l.pair_id}>{unique[l.ec_a].ec_name} = {unique[l.ec_b].ec_name}: {l.reason}</li>)}</ul>
        </>
      )}
      <ul className="evidence">{ec.evidence.map((e) => <Quote key={e.ec_candidate_id} e={e} data={data} note={`${e.ec_candidate_id}, dicari untuk “${crs[e.origin_cr_id]}”`} />)}</ul>
    </>
  );
}

export const place = (e) => (e.page ? `halaman ${e.page}` : [e.section, e.paragraphs && `paragraf ${e.paragraphs.join("–")}`].filter(Boolean).join(", "));

export function Quote({ e, data, note }) {
  const [text, setText] = useState(null);
  const [error, setError] = useState("");
  const doc = data.documents[e.doc_id];
  const show = () => (text ? setText(null) : get(`/hoq/products/${data.analysis.product_id}/passage/${e.chunk_id}`).then((c) => setText(c.text), (x) => setError(x.message)));
  return (
    <li>
      {text ? <blockquote><Marked text={text} quotes={e.quotes} /></blockquote> : e.quotes.map((q) => <blockquote key={q}><mark>{q}</mark></blockquote>)}
      {e.evidence_type && <span className={"pill " + (e.evidence_type === "mendukung" ? "pos" : "limited")}>{EVIDENCE[e.evidence_type] ?? e.evidence_type}</span>}{" "}
      <span className="muted">{doc?.title ?? e.doc_id}, {place(e)} · {typeName(doc?.source_type)}{note && ` · ${note}`}</span>{" "}
      {data.documents_here && <button className="small-button" onClick={show}>{text ? "Tutup" : "Lihat sumber"}</button>}
      <Alert>{error}</Alert>
    </li>
  );
}

/** Potongan dokumen dengan kutipan disorot. Kutipan yang bedanya hanya tanda baca tidak disorot, tetapi teksnya tetap tampil. */
function Marked({ text, quotes }) {
  const spans = quotes.map((q) => [text.toLowerCase().indexOf(q.toLowerCase()), q.length]).filter(([at]) => at >= 0).sort((a, b) => a[0] - b[0]);
  const out = [];
  let end = 0;
  for (const [at, length] of spans) {
    if (at < end) continue;
    out.push(text.slice(end, at), <mark key={at}>{text.slice(at, at + length)}</mark>);
    end = at + length;
  }
  return <>{out}{text.slice(end)}</>;
}

const PROMPT_NAMES = { ekstraksi_ec: "Ekstraksi EC", relasi_ec: "Relasi antar-EC", wakil_ec: "Rumusan wakil", joint: "Hubungan dan arah", usulan_nol: "Usulan 0", atap: "Atap" };

export function EcPrompts({ run }) {
  const { hoq, log, chooser, error } = useEc(run);
  return (
    <>
      <PageHead label="EC" title="Prompt EC" intro="Hanya untuk dibaca. Isinya dikunci setelah Anda setujui.">{chooser}</PageHead>
      <Alert>{error}</Alert>
      {run.status !== "done" ? <Templates module="ec" /> : hoq.state && (log ? <ModulePrompts key={log} path={log} /> : <Templates module="ec" />)}
    </>
  );
}

/** Prompt yang akan dipakai, sebelum modulnya pernah dijalankan. */
export function Templates({ module }) {
  const { data, error } = useData(`/hoq/templates/${module}`);
  return <><Alert>{error}</Alert><p className="notice">Belum dijalankan. Ini prompt yang akan dipakai; bagian hijau diisi aplikasi saat run.</p>{data && <Stages data={data} names={PROMPT_NAMES} />}</>;
}

/** Prompt satu run modul HoQ. */
export function ModulePrompts({ path }) {
  const { data, error } = useData(path + "/prompts");
  return <><Alert>{error}</Alert>{data && <Stages key={path} data={data} names={PROMPT_NAMES} />}</>;
}

const amount = (value, show = number) => (value == null ? <span className="muted">tidak berlaku</span> : show(value));
const LOG = [
  ["ended", "Waktu", (r) => date(r.ended)], ["substage", "Subtahap", (r) => SUBSTAGE[r.substage] ?? r.substage], ["item", "Item", (r) => r.item ?? ""],
  ["model", "Model", (r) => amount(r.model, (x) => `${x}${r.provider ? ` · ${r.provider}` : ""}`), "wide"], ["cache", "Cache", (r) => (r.cache === "hit" ? "Dipakai lagi" : r.cache === "miss" ? "Baru" : <span className="muted">tidak berlaku</span>)],
  ["total_tokens", "Token", (r) => amount(r.total_tokens), "num"], ["cost_usd", "Biaya", (r) => amount(r.cost_usd, usd), "num"], ["seconds", "Detik", (r) => number(r.seconds, 1), "num"],
  ["status", "Status", (r) => <span className={"pill " + (r.status === "ok" ? "pos" : "neg")}>{r.status === "ok" ? "Berhasil" : `Gagal: ${r.error}`}</span>],
];
const LOG_FILTER = { all: "Semua jenis proses", options: [...Object.entries(KIND), ["failed", "Hanya yang gagal"]], test: (r, v) => (v === "failed" ? r.status === "failed" : r.kind === v) };

export function EcLog({ run }) {
  const { log, chooser, error, none } = useEc(run);
  return (
    <>
      <PageHead label="EC" title="Execution log EC" intro="Setiap proses, panggilan AI, token, dan biaya di EC Discovery.">
        {chooser}
        {log && <a className="button" download href={fileUrl(log + "/log.csv")}>↓ CSV log</a>}
      </PageHead>
      <Alert>{error}</Alert>
      {none}
      {log && <ModuleLog key={log} path={log} />}
    </>
  );
}

/** Ringkasan dan catatan satu run modul. */
export function ModuleLog({ path }) {
  const { data, error } = useData(path + "/log");
  const sum = (key) => (data?.summary ?? []).reduce((n, s) => n + (s[key] ?? 0), 0);
  return (
    <>
      <Alert>{error}</Alert>
      {data && (
        <>
          <section className="card">
            <h2>Ringkasan per subtahap</h2>
            <div className="scroll">
              <table className="dense usage">
                <thead><tr><th>Subtahap</th><th>Jenis proses</th><th className="num">Panggilan</th><th className="num">Dari cache</th><th className="num">Gagal</th><th className="num">Token masuk</th><th className="num">Token keluar</th><th className="num">Detik</th><th className="num">Biaya</th></tr></thead>
                <tbody>
                  {data.summary.map((s) => (
                    <tr key={s.substage}>
                      <td>{SUBSTAGE[s.substage] ?? s.substage}</td><td>{KIND[s.kind]}</td><td className="num">{amount(s.calls)}</td><td className="num">{amount(s.cached)}</td><td className="num">{number(s.failed)}</td>
                      <td className="num">{amount(s.input_tokens)}</td><td className="num">{amount(s.output_tokens)}</td><td className="num">{number(s.seconds, 1)}</td><td className="num">{amount(s.cost_usd, usd)}</td>
                    </tr>
                  ))}
                  <tr><td>Total</td><td /><td className="num">{number(sum("calls"))}</td><td className="num">{number(sum("cached"))}</td><td className="num">{number(sum("failed"))}</td><td className="num">{number(sum("input_tokens"))}</td><td className="num">{number(sum("output_tokens"))}</td><td className="num">{number(sum("seconds"), 1)}</td><td className="num">{usd(sum("cost_usd"))}</td></tr>
                </tbody>
              </table>
            </div>
            <p className="muted small">Token cache dan reasoning sudah termasuk di token masuk dan keluar. Panggilan berjalan paralel, jadi jumlah detik lebih besar daripada waktu tunggu.</p>
          </section>
          <DataTable dense rows={data.rows} columns={LOG} search={["substage", "item", "model", "error"]} placeholder="Cari subtahap, item, atau model..." filter={LOG_FILTER} empty="Belum ada catatan." />
        </>
      )}
    </>
  );
}
