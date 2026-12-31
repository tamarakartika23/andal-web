import { useEffect, useRef, useState } from "react";
import { post } from "./api.js";
import { number } from "./format.js";
import { Quote } from "./Hoq.jsx";
import { INTERACTION, Proposal } from "./House.jsx";
import { Vote } from "./Review.jsx";
import { Alert, useData } from "./ui.jsx";

const FILTERS = [["all", "Semua"], ["none", "Belum ditandai"], ["no", "Tidak setuju"], ["hm", "Tinjau ulang"]];
const SCORES = [["9", "kuat"], ["3", "sedang"], ["1", "lemah"], ["0", "tidak ada"], ["N/A", "belum diketahui"]];
const DIRECTIONS = [["↑", "dinaikkan"], ["↓", "diturunkan"], ["◇", "nilai optimum"], ["?", "belum diketahui"]];
const CORRELATIONS = [["+", "ikut naik"], ["-", "turun"], ["0", "tidak terkait"], ["?", "belum diketahui"]];
const FIELDS = [["ec_name", "Nama EC"], ["ec_definition", "Definisi"], ["measurement_object", "Objek ukur"], ["unit", "Satuan"]];
const RELATED = ["9", "3", "1"];
const INTRO = {
  ec: "Periksa apakah setiap EC adalah besaran yang dapat diukur pada produk, dan apakah kutipannya mengaitkannya dengan kebutuhan pelanggan.",
  grup: "Periksa apakah anggota setiap Master EC memang mengukur hal yang sama, dan apakah ada EC lain yang seharusnya digabung.",
  skor: "Klik sel di matriks, baca kutipannya, lalu nilai skor dan arahnya secara terpisah. Untuk sel yang tidak dibahas dokumen ada dua pertanyaan: apakah AI benar bahwa dokumennya tidak membahas, dan berapa nilai yang dipakai di HoQ. Isi 0 hanya bila tidak ada mekanisme yang masuk akal, langsung maupun lewat karakteristik lain; kalau ragu, biarkan N/A.",
  atap: "Klik pasangan di atap, lalu nilai hanya korelasi teknisnya: bila nilai EC pertama naik, apakah yang kedua ikut naik (+), turun (−), atau tidak berubah (0)? Sinergi dan trade-off dihitung kode.",
};
/** Skor menurut dokumen saja. Sel dengan usulan 0 tetap N/A menurut dokumen. */
const byDocument = (c) => (c.proposal ? "N/A" : c.score);
const sign = (v) => (v === "-" ? "−" : v);

const KEY = "andal-penilai";
const savedReviewer = () => { try { return JSON.parse(localStorage.getItem(KEY)) ?? { role: "peneliti", info: "" }; } catch { return { role: "peneliti", info: "" }; } };

/** Pemeriksaan satu tahap. kinds = jenis tanda yang dinilai di halaman ini. Yang diperiksa selalu jawaban AI asli, juga ketika versi terkoreksinya yang dibuka. */
export default function Check({ analysis, runId, kinds, evaluation, corrected, next, picture }) {
  const base = `/hoq/analysis/${analysis}/review/${runId}`;
  const { data: loaded, error: loadError } = useData(base);
  const [saved, setSaved] = useState(null);
  const [by, setBy] = useState(savedReviewer);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("all");
  const [focus, setFocus] = useState(null); // satu item yang diklik di gambar
  const list = useRef(null);
  const [dialog, setDialog] = useState(null);
  if (!loaded) return loadError ? <Alert>{loadError}</Alert> : <p className="muted">Memuat...</p>;
  const data = { ...loaded, ...saved };
  const { marks, added, finished } = data;
  const stage = kinds[0];
  const keys = data.keys.filter((k) => kinds.includes(k.split(":")[0]));
  const allDone = stage === "ec" && finished.length === data.unique.length;
  const count = (v) => keys.filter((k) => marks[k]?.v === v).length;
  const [ok, no, hm] = ["ok", "no", "hm"].map(count);
  const changes = Object.values(marks).filter((m) => m.v === "no").length + added.length; // seluruh modul, karena versi terkoreksi memuat semuanya
  const show = (list) => focus ? list.some((k) => k.endsWith(":" + focus)) : filter === "all" || list.some((k) => keys.includes(k) && (filter === "none" ? !marks[k] : marks[k]?.v === filter));
  const ec = Object.fromEntries(data.ec.map((e) => [e.ec_id, e]));
  const cr = Object.fromEntries(data.cr.map((c) => [c.cr_id, c.cr_label]));

  const send = async (path, body) => {
    try {
      const { marks, added, finished } = await post(`${base}/${path}`, { ...body, by });
      setSaved({ marks, added, finished });
      setError("");
      return "";
    } catch (e) {
      return e.message;
    }
  };
  const mark = (key, value) => send("mark", { key, mark: value });
  /** Nilai dari penilaian sendiri untuk sel yang tidak dibahas dokumen: AI tetap benar menurut dokumen, yang berubah hanya nilai untuk HoQ. */
  const ownValue = async ({ key, item }, { own, ...x }) => {
    const id = key.split(":")[1];
    return (await mark(`nol:${id}`, x.score === item.score ? { v: "ok" } : { v: "no", ...x })) || mark(`skor:${id}`, { v: "ok" });
  };
  const reviewer = (value) => { setBy(value); localStorage.setItem(KEY, JSON.stringify(value)); };
  const vote = (key, label, open, note) => (
    <div className="hoq-vote">
      <span>{label}</span>
      <Vote mark={marks[key]} choose={async (v) => (v === "no" ? setDialog({ key, ...open }) : setError(await mark(key, marks[key]?.v === v ? null : { v })))} />
      <Note mark={marks[key]} reasons={data.reasons[key.split(":")[0]]}>{note}</Note>
    </div>
  );
  let items;
  if (stage === "ec") {
    const proposed = Object.fromEntries(data.candidates.map((c) => [c.ec_candidate_id, c]));
    items = data.unique.filter((u) => show([`ec:${u.unique_id}`])).map((u) => {
      const from = u.candidate_ids.map((id) => proposed[id]);
      return (
        <section className="card" key={u.unique_id}>
          <p className="eyebrow">{u.unique_id} · UNTUK {u.origin_cr_ids.map((id) => cr[id]).join("; ").toUpperCase()}</p>
          <h2>{u.ec_name} <span className="muted">[{u.unit}]</span></h2>
          <p>{u.ec_definition} Objek ukur: {u.measurement_object}.{u.measurement_condition && ` Kondisi ukur: ${u.measurement_condition}.`}</p>
          <p className="muted">Alasan AI: {from[0].rationale}{from[0].abstraction_note && ` ${from[0].abstraction_note}`}</p>
          <ul className="evidence">{from.map((c) => <Quote key={c.ec_candidate_id} e={{ ...c.evidence, evidence_type: c.evidence_type }} data={data} />)}</ul>
          {vote(`ec:${u.unique_id}`, "EC ini", { kind: "ec", item: u }, (m) => ({ keluarkan: "Dikeluarkan.", ubah: `Menjadi “${m.ec_name}” [${m.unit}].` })[m.action])}
          <label className="check finish">
            <input type="checkbox" checked={finished.includes(u.unique_id)} disabled={!marks[`ec:${u.unique_id}`]} onChange={async (x) => setError(await send("finished", { ec_id: u.unique_id, value: x.target.checked }))} />
            EC ini selesai diperiksa
          </label>
        </section>
      );
    });
  } else if (stage === "grup") {
    const unique = Object.fromEntries(data.unique.map((u) => [u.unique_id, u]));
    items = data.ec.filter((e) => show([`grup:${e.ec_id}`])).map((e) => (
      <section className="card" key={e.ec_id}>
        <p className="eyebrow">{e.ec_id}</p>
        <h2>{e.ec_name} <span className="muted">[{e.unit}]</span></h2>
        <p className="muted">{e.member_ids.length > 1 ? `Gabungan dari ${number(e.member_ids.length)} EC:` : "Berdiri sendiri; tidak ada EC lain yang dinilai setara oleh AI."}</p>
        {e.member_ids.length > 1 && <ul className="members">{e.member_ids.map((u) => <li key={u}><strong>{unique[u].ec_name}</strong>{u === e.representative_id && <small className="muted"> · wakil</small>} <span className="muted">[{unique[u].unit}] {unique[u].ec_definition}</span></li>)}</ul>}
        {keys.includes(`grup:${e.ec_id}`) && vote(`grup:${e.ec_id}`, e.member_ids.length > 1 ? "Penggabungan ini" : "Tetap sendiri", { kind: "grup", item: e, unique }, (m) => [m.out.length > 0 && `Dipisah: ${m.out.map((u) => `“${unique[u].ec_name}”`).join(", ")}.`, m.into && `Digabung ke “${ec[m.into].ec_name}”.`].filter(Boolean).join(" "))}
      </section>
    ));
  } else if (stage === "skor") {
    items = data.cells.map((c) => [`${c.cr_id}_${c.ec_id}`, c]).filter(([id]) => show([`skor:${id}`, `nol:${id}`, `arah:${id}`])).map(([id, c]) => (
      <section className="card" key={id}>
        <p className="eyebrow">{c.cr_id} × {c.ec_id}</p>
        <h2>{cr[c.cr_id]} × {ec[c.ec_id].ec_name}</h2>
        {c.mechanism && <p className="muted">Mekanisme: {c.mechanism}</p>}
        {c.flags.map((f) => <p key={f} className="fix-note">{f[0].toUpperCase() + f.slice(1)}.</p>)}
        <Answer label="Skor AI menurut dokumen" value={byDocument(c)} text={c.relationship_rationale} evidence={c.relationship_evidence && { ...c.relationship_evidence, evidence_type: c.evidence_type }} data={data} />
        {vote(`skor:${id}`, byDocument(c) === "N/A" ? "Benar tidak dibahas dokumen?" : "Skor", { kind: "skor", item: c }, (m) => `${byDocument(c)} menjadi ${m.score}${m.direction ? `, arah ${m.direction}` : ""}.`)}
        {byDocument(c) === "N/A" && (
          <div className="answer">
            <p><span className="muted">Nilai untuk HoQ</span> <b className="value">{c.score}</b> {c.source === "reasoning" ? "Usulan AI dari penalaran, bukan dari dokumen." : c.proposal ? "AI menemukan mekanisme yang mungkin, jadi sel ini tetap N/A." : "Run ini dibuat sebelum ada usulan 0. Jalankan ulang mapping untuk mendapatkannya."}</p>
            {c.proposal && <Proposal value={c.proposal} />}
            {c.score === "N/A" && marks[`nol:${id}`]?.v !== "no" && <button className="add" onClick={() => setDialog({ key: `nol:${id}`, kind: "nol", item: c, preset: { score: "0", reason: "tidak_ada_mekanisme" } })}>Isi 0: tidak berhubungan</button>}
            {vote(`nol:${id}`, c.score === "N/A" ? "Biarkan N/A?" : `Pakai ${c.score}?`, { kind: "nol", item: c }, (m) => `${c.score} menjadi ${m.score}${m.direction ? `, arah ${m.direction}` : ""}.`)}
          </div>
        )}
        {c.direction !== null && (
          <>
            <Answer label="Arah AI" value={c.direction} text={c.direction_rationale + (c.range_condition ? ` Rentang atau kondisi: ${c.range_condition}` : "")} evidence={c.direction_evidence} data={data} same={JSON.stringify(c.direction_evidence?.quotes) === JSON.stringify(c.relationship_evidence?.quotes)} />
            {vote(`arah:${id}`, "Arah", { kind: "arah", item: c }, (m) => `${c.direction} menjadi ${m.direction}.`)}
          </>
        )}
      </section>
    ));
  } else {
    items = data.pairs.map((p) => [`${p.ec_a}_${p.ec_b}`, p]).filter(([id]) => show([`atap:${id}`])).map(([id, p]) => (
      <section className="card" key={id}>
        <p className="eyebrow">{p.ec_a} ↔ {p.ec_b}</p>
        <h2>{ec[p.ec_a].ec_name} ↔ {ec[p.ec_b].ec_name}</h2>
        <Answer label="Korelasi AI" value={sign(p.technical_correlation)} text={p.rationale + (p.condition ? ` Kondisi: ${p.condition}` : "")} evidence={p.evidence} data={data} />
        <p className="muted">Interaksi desain: <b>{INTERACTION[p.design_interaction]}</b> ({p.interaction_basis}).</p>
        {vote(`atap:${id}`, "Korelasi", { kind: "atap", item: p }, (m) => `${sign(p.technical_correlation)} menjadi ${sign(m.correlation)}.`)}
      </section>
    ));
  }

  const width = (n) => ({ width: `${keys.length ? (100 * n) / keys.length : 0}%` });
  return (
    <>
      {picture?.({ marks, focus, pick: (id) => { setFocus(id === focus ? null : id); if (id !== focus) requestAnimationFrame(() => list.current?.scrollIntoView({ behavior: "smooth", block: "start" })); } })}
      <h2 className="section-title">Periksa</h2>
      <p className="muted">{INTRO[stage]} Pemeriksaan ini tidak wajib.</p>
      <section className="card">
        <div className="row spread">
          <h2>{number(ok + no + hm)} dari {number(keys.length)} sudah ditandai</h2>
          <label className="row">Tampilkan<select style={{ width: "auto" }} value={filter} onChange={(e) => setFilter(e.target.value)}>{FILTERS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>
        </div>
        <div className="meter" aria-hidden="true"><i className="ok" style={width(ok)} /><i className="no" style={width(no)} /><i className="hm" style={width(hm)} /></div>
        <p className="muted small">{number(ok)} setuju · {number(no)} tidak setuju · {number(hm)} tinjau ulang{stage === "ec" && added.length > 0 && ` · ${number(added.length)} EC ditambahkan`}{stage === "ec" && ` · ${number(finished.length)} dari ${number(data.unique.length)} EC selesai diperiksa`} · <a href={evaluation}>Lihat ringkasan evaluasi</a></p>
        {allDone && <p className="notice good" role="status">✓ Semua EC selesai diperiksa.</p>}
        <div className="row bottom">
          <label>Penilai<select className="role" value={by.role} onChange={(e) => reviewer({ ...by, role: e.target.value })}>{Object.entries(data.roles).map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>
          <label className="grow">{by.role === "pakar" ? "Bidang dan pengalaman" : "Keterangan (opsional)"}<input value={by.info} maxLength={200} onChange={(e) => reviewer({ ...by, info: e.target.value })} placeholder={by.role === "pakar" ? "misalnya produksi alas kaki, 10 tahun" : ""} /></label>
        </div>
        <p className="muted small">Pilih Pakar hanya bila yang menilai memang ahli di bidangnya. Peran ini tercatat di setiap tanda dan di Excel evaluasi.</p>
        {changes > 0 && <p className="note">{number(changes)} koreksi di modul ini. Setelah selesai memeriksa, pakai lewat <a href={corrected}>Run versi terkoreksi</a>.</p>}
        {next && ok + no + hm === keys.length && <p className="notice good">✓ Semua sudah ditandai. {next}</p>}
      </section>
      <Alert>{error}</Alert>
      <div ref={list} className="anchor" />
      {focus && <p className="row"><b>Menampilkan satu item yang dipilih.</b> <button className="small-button" onClick={() => setFocus(null)}>Tampilkan semua</button></p>}
      {items}
      {items.length === 0 && <p className="muted">Tidak ada yang cocok dengan pilihan ini.</p>}
      {stage === "ec" && (
        <section className="card">
          <h2>EC yang terlewat</h2>
          {added.length === 0 && <p className="muted">Belum ada yang ditambahkan.</p>}
          {added.map((x, i) => (
            <article className="to-check" key={i}>
              <h3>{x.ec_name} <span className="muted">[{x.unit}]</span></h3>
              <p className="meta">Untuk {x.origin_cr_ids.map((id) => cr[id]).join("; ")} · dasar: {x.why}</p>
              <button onClick={async () => setError(await send("added", { items: added.filter((_, n) => n !== i) }))}>Hapus</button>
            </article>
          ))}
          <button className="add" onClick={() => setDialog({ kind: "add" })}>+ Tambah EC</button>
        </section>
      )}
      {dialog && <Dialog {...dialog} data={data} cr={cr} mark={marks[dialog.key]} close={() => setDialog(null)} save={(x) => (dialog.kind === "add" ? send("added", { items: [...added, x] }) : x.own ? ownValue(dialog, x) : mark(dialog.key, { v: "no", ...x }))} />}
    </>
  );
}

function Answer({ label, value, text, evidence, data, same }) {
  return (
    <div className="answer">
      <p><span className="muted">{label}</span> <b className="value">{value}</b> {text}</p>
      {evidence && (same ? <p className="muted small">Kutipannya sama dengan kutipan skor.</p> : <ul className="evidence"><Quote e={evidence} data={data} /></ul>)}
    </div>
  );
}

function Note({ mark, reasons, children }) {
  if (!mark) return null;
  return (
    <>
      {mark.v === "no" && <p className="fix-note"><strong>Koreksi: </strong>{children(mark)} {reasons[mark.reason]}.{mark.why && ` ${mark.why}`}</p>}
      {mark.carried && <p className="fix-note">Terbawa dari pemeriksaan sebelumnya karena jawabannya sama persis.</p>}
    </>
  );
}

const Choices = ({ legend, name, options, value, set, skip }) => (
  <fieldset>
    <legend>{legend}</legend>
    <div className="scores">{options.filter(([v]) => v !== skip).map(([v, label]) => <label key={v}><input type="radio" name={name} checked={value === v} onChange={() => set(v)} />{sign(v)}<small>{label}</small></label>)}</div>
  </fieldset>
);

const TITLE = { ec: "Koreksi EC", grup: "Koreksi konsolidasi", skor: "Koreksi skor menurut dokumen", nol: "Nilai lain untuk HoQ", arah: "Koreksi arah", atap: "Koreksi korelasi atap", add: "Tambah EC yang terlewat" };

function Dialog({ kind, item, unique, data, cr, mark, preset, close, save }) {
  const ref = useRef(null);
  const old = mark?.v === "no" ? mark : {};
  const [form, setForm] = useState(() => ({
    action: old.action ?? "ubah", into: old.into ?? "", out: old.out ?? [], score: old.score, direction: old.direction, correlation: old.correlation, reason: old.reason ?? "", why: old.why ?? "", origin_cr_ids: [],
    ...Object.fromEntries(FIELDS.map(([k]) => [k, old[k] ?? (kind === "ec" ? item[k] : "")])),
    ...preset,
  }));
  const [own, setOwn] = useState(mark?.v !== "no"); // sel N/A: penilaian sendiri, atau AI melewatkan isi dokumen
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { ref.current.showModal(); }, []);
  const set = (name) => (value) => { setForm((f) => ({ ...f, [name]: value })); setError(""); };
  const toggle = (name, id) => set(name)(form[name].includes(id) ? form[name].filter((x) => x !== id) : [...form[name], id]);
  const before = kind === "skor" ? byDocument(item) : item?.score;
  const empty = kind === "skor" && before === "N/A";
  const cited = empty && !own; // AI melewatkan isi dokumen: minta letaknya
  const judged = kind === "nol" || (empty && own); // penilaian sendiri, tanpa dokumen
  const unsupported = kind === "add" || judged || { arah: item?.direction === "?", atap: item?.technical_correlation === "?" }[kind];
  const newLink = (kind === "skor" || kind === "nol") && item.direction === null && RELATED.includes(form.score);
  const heading = { ec: () => item.ec_name, grup: () => item.ec_name, skor: () => `${cr[item.cr_id]} × ${data.ec.find((e) => e.ec_id === item.ec_id).ec_name}`, atap: () => [item.ec_a, item.ec_b].map((id) => data.ec.find((e) => e.ec_id === id).ec_name).join(" ↔ "), add: () => "" };
  heading.arah = heading.nol = heading.skor;

  async function submit(event) {
    event.preventDefault();
    const fields = Object.fromEntries(FIELDS.map(([k]) => [k, form[k]]));
    const value = {
      ec: () => ({ action: form.action, ...(form.action === "ubah" ? fields : {}) }), grup: () => ({ out: form.out, into: form.into }),
      skor: () => ({ score: form.score, ...(newLink ? { direction: form.direction } : {}) }), arah: () => ({ direction: form.direction }), atap: () => ({ correlation: form.correlation }), add: () => ({ ...fields, origin_cr_ids: form.origin_cr_ids }),
    };
    value.nol = value.skor;
    setBusy(true);
    const problem = await save({ ...value[kind](), why: form.why, ...(kind === "add" ? {} : { reason: form.reason }), ...(empty && own ? { own: true } : {}) });
    setBusy(false);
    if (problem) setError(problem);
    else close();
  }
  return (
    <dialog ref={ref} onClose={close} aria-label={TITLE[kind]}>
      <form onSubmit={submit}>
        <h2>{TITLE[kind]}</h2>
        {heading[kind]() && <h3>{heading[kind]()}</h3>}
        {kind === "ec" && (
          <fieldset>
            <legend>Apa yang harus dilakukan?</legend>
            <div className="options">
              {[["ubah", "Perbaiki rumusannya"], ["keluarkan", "Keluarkan dari HoQ"]].map(([v, label]) => <label key={v}><input type="radio" name="action" checked={form.action === v} onChange={() => set("action")(v)} />{label}</label>)}
            </div>
          </fieldset>
        )}
        {(kind === "add" || (kind === "ec" && form.action === "ubah")) && FIELDS.map(([k, label]) => <label key={k}>{label}<input name={k} value={form[k]} onChange={(e) => set(k)(e.target.value)} /></label>)}
        {kind === "add" && <fieldset><legend>Untuk kebutuhan</legend><div className="options">{data.cr.map((c) => <label key={c.cr_id}><input type="checkbox" checked={form.origin_cr_ids.includes(c.cr_id)} onChange={() => toggle("origin_cr_ids", c.cr_id)} />{c.cr_label}</label>)}</div></fieldset>}
        {kind === "grup" && item.member_ids.length > 1 && <fieldset><legend>Yang harus dipisah menjadi EC sendiri</legend><div className="options">{item.member_ids.map((u) => <label key={u}><input type="checkbox" checked={form.out.includes(u)} onChange={() => toggle("out", u)} />{unique[u].ec_name}</label>)}</div></fieldset>}
        {kind === "grup" && <label>Seharusnya digabung ke<select name="into" value={form.into} onChange={(e) => set("into")(e.target.value)}><option value="">Tidak ada</option>{data.ec.filter((e) => e.ec_id !== item.ec_id).map((e) => <option key={e.ec_id} value={e.ec_id}>{e.ec_name}</option>)}</select></label>}
        {empty && (
          <fieldset>
            <legend>Dari mana nilainya?</legend>
            <div className="options">
              <label><input type="radio" name="basis" checked={own} onChange={() => { setOwn(true); set("reason")(""); }} />Penilaian saya; dokumennya memang tidak membahas</label>
              <label><input type="radio" name="basis" checked={!own} onChange={() => { setOwn(false); set("reason")("terlewat"); }} />Dari dokumen; AI melewatkan kutipannya</label>
            </div>
          </fieldset>
        )}
        {(kind === "skor" || kind === "nol") && <Choices legend={judged ? `Nilai yang dipakai (sekarang: ${before})` : `Skor yang tepat (AI: ${before})`} name="score" options={SCORES} value={form.score} set={set("score")} skip={before} />}
        {(kind === "arah" || newLink) && <Choices legend={kind === "arah" ? `Arah yang tepat (AI: ${item.direction})` : "Arah perbaikannya"} name="direction" options={DIRECTIONS} value={form.direction} set={set("direction")} skip={kind === "arah" ? item.direction : undefined} />}
        {kind === "atap" && <Choices legend={`Bila EC pertama naik, EC kedua (AI: ${sign(item.technical_correlation)})`} name="correlation" options={CORRELATIONS} value={form.correlation} set={set("correlation")} skip={item.technical_correlation} />}
        {kind !== "add" && !cited && <label>{judged ? "Atas dasar apa?" : "Mengapa jawaban AI tidak tepat?"}<select value={form.reason} onChange={(e) => set("reason")(e.target.value)}><option value="" disabled>Pilih alasan</option>{Object.entries(data.reasons[judged ? "nol" : kind]).map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>}
        <label>{cited ? "Kutipan dan halamannya (wajib)" : unsupported ? "Dasar penilaian Anda (wajib, karena tidak ada dokumennya)" : "Penjelasan (opsional)"}<textarea name="why" rows={2} value={form.why} onChange={(e) => set("why")(e.target.value)} /></label>
        <Alert>{error}</Alert>
        <div className="row"><button className="primary" disabled={busy}>Simpan</button><button type="button" onClick={close}>Batal</button></div>
      </form>
    </dialog>
  );
}
