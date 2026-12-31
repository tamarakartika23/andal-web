import { useEffect, useRef, useState } from "react";
import { post } from "./api.js";
import { number } from "./format.js";
import { Alert, Score, useData } from "./ui.jsx";

const ASPECTS = ["product", "non_product", "uncertain"];
// Nama skor mengikuti SKALA pada prompt polaritas
const SCORES = [["-1", "keluhan kuat"], ["-0.5", "keluhan ringan"], ["0", "moderat"], ["0.5", "pujian biasa"], ["1", "pujian kuat"], ["", "tidak dinilai"]];
const FILTERS = [["all", "Semua"], ["none", "Belum ditandai"], ["no", "Tidak setuju"], ["hm", "Tinjau ulang"]];
const PAGE = 20;
const scoreText = (v) => (v == null ? "tidak dinilai" : number(v, v % 1 ? 1 : 0));
const corrected = (mark) => mark?.v === "no";

const KEYS = {
  ekstraksi: (d) => d.reviews.flatMap((r) => r.cr.map((c) => "e:" + c.id)),
  polaritas: (d) => d.reviews.flatMap((r) => rated(r, d.marks).map(([c, e]) => `p:${c.id}@${e.id}`)),
  konsolidasi: (d) => d.masters.map((m) => "k:" + m.id),
};
const INTRO = {
  ekstraksi: "Baca ulasannya, lalu periksa setiap CR. Kalau ada kebutuhan yang tidak muncul di kanan, tambahkan. Setelah seluruh ulasan dibaca dan semua CR-nya ditandai, centang “Ulasan ini selesai diperiksa”.",
  polaritas: "Nilai seberapa terpenuhi CR itu menurut ulasan, bukan nada seluruh ulasan. CR yang Anda koreksi tidak muncul di sini, karena polaritasnya dinilai ulang di versi terkoreksi.",
  konsolidasi: "Periksa apakah semua anggota menyatakan kebutuhan yang sama, dan apakah ada Master CR lain yang seharusnya digabung.",
};

/** Pasangan [CR, evidence] yang polaritasnya dapat diperiksa. */
const rated = (review, marks) => review.cr.filter((c) => !corrected(marks["e:" + c.id])).flatMap((c) => c.evidence.filter((e) => "dinilai" in e).map((e) => [c, e]));

export default function Review({ page, run }) {
  const { data: loaded, error: loadError } = useData(`/runs/${run.id}/review`, page);
  const [saved, setSaved] = useState(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("all");
  const [limit, setLimit] = useState(PAGE);
  const [dialog, setDialog] = useState(null);

  if (!loaded) return loadError ? <Alert>{loadError}</Alert> : <p className="muted">Memuat...</p>;
  const data = { ...loaded, ...saved };
  const { marks, added, finished } = data;
  const keys = KEYS[page](data);
  const count = (v) => keys.filter((k) => marks[k]?.v === v).length;
  const [ok, no, hm] = ["ok", "no", "hm"].map(count);
  const extra = Object.values(added).flat().length;
  const show = (key) => filter === "all" || (filter === "none" ? !marks[key] : marks[key]?.v === filter);

  /** Simpan ke server. Mengembalikan pesan galat, atau "" bila berhasil. */
  const send = async (path, body) => {
    try {
      const { marks, added, finished } = await post(`/runs/${run.id}/review/${path}`, body);
      setSaved({ marks, added, finished });
      setError("");
      return "";
    } catch (e) {
      return e.message;
    }
  };
  const mark = (key, value) => send("mark", { key, mark: value });
  const vote = (key, open) => <Vote mark={marks[key]} choose={async (v) => (v === "no" ? open() : setError(await mark(key, marks[key]?.v === v ? null : { v })))} />;
  const setAdded = (review, items) => send("added", { review_id: review.id, items });

  let items;
  if (page === "konsolidasi") {
    const names = Object.fromEntries(data.masters.map((m) => [m.id, m.cr]));
    items = data.masters.filter((m) => show("k:" + m.id)).map((m) => {
      const key = "k:" + m.id;
      return (
        <section className="card" key={m.id}>
          <div className="row spread"><div><p className="eyebrow">{m.id}</p><h2>{m.cr}</h2></div><span className="pill">{number(m.reviews)} ulasan</span></div>
          <ul className="members">
            {m.members.map((x) => (
              <li key={x.id}>
                <strong>{x.cr}</strong>{x.id === m.rep && m.members.length > 1 && <small className="muted"> · wakil</small>}
                {x.quotes.map(([id, q], i) => <div key={i} className="muted small">“{q}” · {id}</div>)}
              </li>
            ))}
          </ul>
          {vote(key, () => setDialog({ kind: "master", key, master: m, names }))}
          <Note mark={marks[key]}>{(x) => masterNote(x, m, names)}</Note>
        </section>
      );
    });
  } else {
    items = data.reviews.map((r) => {
      const polarity = page === "polaritas";
      const list = polarity ? rated(r, marks).filter(([c, e]) => show(`p:${c.id}@${e.id}`)) : r.cr.filter((c) => show("e:" + c.id)).map((c) => [c, null]);
      if (!list.length && (polarity || filter !== "all")) return null;
      const mine = polarity ? [] : added[r.id] ?? [];
      const quotes = polarity ? list.map(([, e]) => e.quote) : [...list.flatMap(([c]) => c.evidence.map((e) => e.quote)), ...mine.map((x) => x.quote)];
      return (
        <section className="card review" key={r.id}>
          <div className="review-text"><p className="eyebrow">ULASAN {r.id}</p><Highlight text={r.text || "(kosong)"} quotes={quotes} /></div>
          <div className="review-items">
            {list.map(([c, e]) => {
              const key = polarity ? `p:${c.id}@${e.id}` : "e:" + c.id;
              return (
                <article className="to-check" key={key}>
                  <div className="row spread"><h3>{c.cr}</h3>{polarity ? <Score rated={e.dinilai} value={e.skor} /> : <Aspect value={c.aspect} />}</div>
                  <p className="meta">{c.id.split("#")[1]} · {(polarity ? [e] : c.evidence).map((x) => `“${x.quote}”`).join(", ")}</p>
                  {polarity && <details className="meta"><summary>Alasan AI</summary>{e.alasan}</details>}
                  {vote(key, () => setDialog(polarity ? { kind: "score", key, review: r, cr: c, evidence: e } : { kind: "cr", key, review: r, cr: c }))}
                  <Note mark={marks[key]}>{(x) => (polarity ? `${scoreText(e.dinilai ? e.skor : null)} menjadi ${scoreText(x.skor)}.` : crNote(x, c))}</Note>
                </article>
              );
            })}
            {!polarity && r.cr.length === 0 && mine.length === 0 && <p className="muted">AI tidak menemukan CR di ulasan ini.</p>}
            {mine.map((x, i) => (
              <article className="to-check" key={"new" + i}>
                <div className="row spread"><h3>{x.cr}</h3><Aspect value={x.aspect} /></div>
                <p className="meta">Ditambahkan peneliti · “{x.quote}”</p>
                <button onClick={async () => setError(await setAdded(r, mine.filter((_, n) => n !== i)))}>Hapus</button>
              </article>
            ))}
            {!polarity && <button className="add" onClick={() => setDialog({ kind: "add", review: r })}>+ Tambah CR yang terlewat</button>}
            {!polarity && !run.parent && (
              <label className="check finish">
                <input type="checkbox" checked={finished.includes(r.id)} onChange={async (e) => setError(await send("finished", { review_id: r.id, value: e.target.checked }))} disabled={r.cr.some((c) => !marks["e:" + c.id])} />
                Ulasan ini selesai diperiksa
              </label>
            )}
          </div>
        </section>
      );
    }).filter(Boolean);
  }

  const width = (n) => ({ width: `${keys.length ? (100 * n) / keys.length : 0}%` });
  return (
    <>
      <p className="muted">{INTRO[page]}</p>
      <section className="card">
        <div className="row spread">
          <h2>{number(ok + no + hm)} dari {number(keys.length)} sudah ditandai</h2>
          <label className="row">Tampilkan
            <select style={{ width: "auto" }} value={filter} onChange={(e) => { setFilter(e.target.value); setLimit(PAGE); }}>
              {FILTERS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
            </select>
          </label>
        </div>
        <div className="meter" aria-hidden="true"><i className="ok" style={width(ok)} /><i className="no" style={width(no)} /><i className="hm" style={width(hm)} /></div>
        <p className="muted small">
          {number(ok)} setuju · {number(no)} tidak setuju · {number(hm)} tinjau ulang
          {page === "ekstraksi" && extra > 0 && ` · ${number(extra)} CR ditambahkan`}
          {page === "ekstraksi" && !run.parent && ` · ${number(finished.length)} dari ${number(data.reviews.length)} ulasan selesai`}
          {!run.parent && ok + no > 0 && ` · tingkat persetujuan ${number((100 * ok) / (ok + no), 0)}% dari yang sudah diputuskan`}
        </p>
        {!run.parent && ok + no > 0 && <p className="muted small">Ini persetujuan satu peneliti yang melihat jawaban AI, bukan akurasi. CR yang terlewat tidak ikut dihitung. <a href={`#/run/${run.id}/evaluasi`}>Lihat halaman Evaluasi</a></p>}
        <Corrected run={run} marks={marks} added={added} />
      </section>
      <Alert>{error}</Alert>
      {items.slice(0, limit)}
      {items.length === 0 && <p className="muted">Tidak ada yang cocok dengan pilihan ini.</p>}
      {items.length > limit && <button onClick={() => setLimit(limit + PAGE)}>Tampilkan {number(Math.min(PAGE, items.length - limit))} berikutnya ({number(items.length - limit)} tersisa)</button>}
      {dialog && <Dialog {...dialog} mark={marks[dialog.key]} close={() => setDialog(null)} save={(value) => (dialog.kind === "add" ? setAdded(dialog.review, [...(added[dialog.review.id] ?? []), value]) : mark(dialog.key, { v: "no", ...value }))} />}
    </>
  );
}

const Aspect = ({ value }) => <span className={"pill " + (value === "product" ? "pos" : "")}>{value}</span>;

export function Vote({ mark, choose }) {
  return (
    <div className="vote" role="group" aria-label="Penilaian">
      {[["ok", "Setuju"], ["no", "Tidak setuju"], ["hm", "Tinjau ulang"]].map(([v, label]) => (
        <button key={v} className={v} aria-pressed={mark?.v === v} onClick={() => choose(v)}>{label}</button>
      ))}
    </div>
  );
}

function Note({ mark, children }) {
  if (mark?.carried) return <p className="fix-note">Sudah diputuskan di run asal.</p>;
  return corrected(mark) ? <p className="fix-note"><strong>Koreksi: </strong>{children(mark)}{mark.why && ` Alasan: ${mark.why}`}</p> : null;
}

function crNote(x, c) {
  if (x.drop) return "CR dibuang.";
  return [x.cr !== c.cr && `“${c.cr}” menjadi “${x.cr}”.`, x.aspect !== c.aspect && `${c.aspect} menjadi ${x.aspect}.`].filter(Boolean).join(" ");
}

function masterNote(x, m, names) {
  const name = (id) => `“${m.members.find((y) => y.id === id).cr}”`;
  const out = m.members.filter((y) => !x.keep.includes(y.id));
  return [out.length > 0 && `Dikeluarkan: ${out.map((y) => name(y.id)).join(", ")}.`, x.rep !== m.rep && `Wakil: ${name(x.rep)}.`,
    x.join.length > 0 && `Digabung dengan: ${x.join.map((id) => `“${names[id]}”`).join(", ")}.`].filter(Boolean).join(" ");
}

/** Teks ulasan dengan semua kutipan disorot, termasuk yang tumpang tindih. */
function Highlight({ text, quotes }) {
  const on = new Array(text.length).fill(false);
  for (const q of quotes) {
    const at = q ? text.indexOf(q) : -1;
    if (at >= 0) on.fill(true, at, at + q.length);
  }
  const parts = [];
  for (let i = 0; i < text.length;) {
    let end = i;
    while (end < text.length && on[end] === on[i]) end++;
    parts.push(on[i] ? <mark key={i}>{text.slice(i, end)}</mark> : text.slice(i, end));
    i = end;
  }
  return <blockquote>{parts}</blockquote>;
}

/** Membuat run baru dari koreksi; hasil asli AI tidak diubah. */
export function Corrected({ run, marks, added }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const all = Object.values(marks);
  const changes = all.filter(corrected).length + Object.values(added).flat().length;
  const unsure = all.filter((m) => m.v === "hm").length;
  if (!changes) return null;
  const create = async () => {
    setBusy(true);
    try {
      location.hash = `/run/${(await post(`/runs/${run.id}/corrected`)).id}/run`;
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };
  return (
    <>
      <p className="note">
        {number(changes)} koreksi dari ketiga tahap siap dipakai. Versi terkoreksi menjadi run baru; hasil asli AI tetap ada. Yang belum ditandai{unsure > 0 && ` dan ${number(unsure)} yang perlu ditinjau ulang`} memakai jawaban AI, jadi selesaikan pemeriksaan dulu bila hasilnya akan dibandingkan.
      </p>
      <Alert>{error}</Alert>
      <p><button className="primary" disabled={busy} onClick={create}>Buat versi terkoreksi</button></p>
    </>
  );
}

const TITLE = { cr: "Koreksi CR", add: "Tambah CR yang terlewat", score: "Koreksi polaritas", master: "Koreksi Master CR" };

function Dialog({ kind, review, cr, evidence, master, names, mark, close, save }) {
  const ref = useRef(null);
  const old = corrected(mark) && !mark.carried ? mark : null;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState(() => ({
    drop: old?.drop ?? false, cr: old?.cr ?? cr?.cr ?? "", aspect: old?.aspect ?? cr?.aspect ?? "product", quote: "", why: old?.why ?? "",
    score: old && kind === "score" ? String(old.skor ?? "") : null, keep: old?.keep ?? master?.members.map((m) => m.id), rep: old?.rep ?? master?.rep, join: old?.join ?? [],
  }));
  const set = (name, value) => setForm((f) => ({ ...f, [name]: value }));
  const toggle = (name, id) => set(name, form[name].includes(id) ? form[name].filter((x) => x !== id) : [...form[name], id]);
  useEffect(() => { ref.current.showModal(); }, []);

  async function submit(event) {
    event.preventDefault();
    if (kind === "score" && form.score === null) return setError("Pilih skornya dulu.");
    const value = {
      cr: () => (form.drop ? { drop: true } : { cr: form.cr, aspect: form.aspect }),
      add: () => ({ quote: form.quote, cr: form.cr, aspect: form.aspect }),
      score: () => ({ skor: form.score === "" ? null : Number(form.score) }),
      master: () => ({ keep: form.keep, rep: form.rep, join: form.join }),
    }[kind]();
    setBusy(true);
    const problem = await save(kind === "add" ? value : { ...value, why: form.why });
    setBusy(false);
    if (problem) setError(problem);
    else close();
  }

  const several = master?.members.length > 1;
  return (
    <dialog ref={ref} onClose={close} aria-label={TITLE[kind]}>
      <form onSubmit={submit}>
        <h2>{TITLE[kind]}</h2>
        {kind === "score" && <h3>{cr.cr}</h3>}
        {review && <Highlight text={review.text} quotes={evidence ? [evidence.quote] : kind === "add" ? [form.quote.trim()] : cr.evidence.map((e) => e.quote)} />}
        {kind === "cr" && (
          <fieldset>
            <legend>Apa yang salah?</legend>
            <div className="options">
              <label><input type="radio" name="what" checked={!form.drop} onChange={() => set("drop", false)} />Rumusan atau jenis aspeknya perlu diganti</label>
              <label><input type="radio" name="what" checked={form.drop} onChange={() => set("drop", true)} />Ini bukan kebutuhan pelanggan; buang CR ini</label>
            </div>
          </fieldset>
        )}
        {kind === "add" && <label>Kutipan, disalin persis dari ulasan<textarea name="quote" rows={2} value={form.quote} onChange={(e) => set("quote", e.target.value)} /></label>}
        {(kind === "add" || (kind === "cr" && !form.drop)) && (
          <>
            <label>Rumusan CR<textarea name="cr" rows={2} value={form.cr} onChange={(e) => set("cr", e.target.value)} /></label>
            <label>Jenis aspek<select value={form.aspect} onChange={(e) => set("aspect", e.target.value)}>{ASPECTS.map((a) => <option key={a}>{a}</option>)}</select></label>
          </>
        )}
        {kind === "score" && (
          <fieldset>
            <legend>Skor yang tepat (AI: {scoreText(evidence.dinilai ? evidence.skor : null)})</legend>
            <div className="scores">
              {SCORES.map(([v, label]) => <label key={v}><input type="radio" name="score" checked={form.score === v} onChange={() => set("score", v)} />{v === "" ? "–" : scoreText(Number(v))}<small>{label}</small></label>)}
            </div>
          </fieldset>
        )}
        {kind === "master" && several && (
          <>
            <fieldset>
              <legend>Anggota yang memang bermakna sama</legend>
              <div className="options">{master.members.map((m) => <label key={m.id}><input type="checkbox" checked={form.keep.includes(m.id)} onChange={() => toggle("keep", m.id)} />{m.cr}</label>)}</div>
            </fieldset>
            <label>Rumusan wakil<select value={form.rep} onChange={(e) => set("rep", e.target.value)}>{master.members.map((m) => <option key={m.id} value={m.id}>{m.cr}</option>)}</select></label>
          </>
        )}
        {kind === "master" && (
          <fieldset>
            <legend>Seharusnya digabung dengan</legend>
            <div className="options">
              {master.near.map(([id, similarity]) => <label key={id}><input type="checkbox" name="join" checked={form.join.includes(id)} onChange={() => toggle("join", id)} /><span>{names[id]} <small className="muted">kemiripan {number(similarity, 2)}</small></span></label>)}
              {form.join.length > 0 && <p className="muted small">Kelompok gabungan memakai rumusan wakil yang didukung ulasan terbanyak, kecuali Anda mengganti wakilnya di atas.</p>}
              {master.near.length === 0 && <p className="muted">Tidak ada data kemiripan untuk Master CR ini.</p>}
            </div>
          </fieldset>
        )}
        {kind !== "add" && <label>Alasan (opsional)<textarea rows={2} value={form.why} onChange={(e) => set("why", e.target.value)} /></label>}
        <Alert>{error}</Alert>
        <div className="row"><button className="primary" disabled={busy}>Simpan</button><button type="button" onClick={close}>Batal</button></div>
      </form>
    </dialog>
  );
}
