import { useState } from "react";
import { fileUrl } from "./api.js";
import { number } from "./format.js";
import { ModuleLog, ModulePrompts, NotYet, PerCr, place, Templates, typeName, useEc, useHoq } from "./Hoq.jsx";
import Check from "./HoqReview.jsx";
import { DIRECTION, INTERACTION, NoEc, Ranking, STRENGTH, useHouse } from "./House.jsx";
import { Alert, PageHead, useData } from "./ui.jsx";

/* Halaman antara setiap modul, menurut urutan prosesnya. Semuanya hanya membaca keluaran yang tersimpan. */

const Table = ({ head, children }) => <div className="scroll"><table><thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead><tbody>{children}</tbody></table></div>;

/* ---------- EC Discovery ---------- */

export function Indexing({ run }) {
  const { state, error } = useHoq(run);
  const docs = state?.product?.documents.filter((d) => d.active ?? true).map((d) => ({ ...d.versions.at(-1), doc_id: d.doc_id })) ?? [];
  const c = state?.chunking;
  return (
    <>
      <PageHead label="EC" title="Indexing" intro="Setiap dokumen dipotong menjadi bagian pendek, lalu diubah menjadi vektor supaya dapat dicari menurut maknanya." />
      <Alert>{error}</Alert>
      {run.status !== "done" && <NotYet />}
      {state && !docs.length && <section className="card"><p className="muted">Belum ada dokumen yang dipakai. <a href={`#/run/${run.id}/dokumen`}>Unggah dokumen</a></p></section>}
      {docs.length > 0 && (
        <>
          <dl className="tiles three">
            <div><dt>Dokumen dipakai</dt><dd>{number(docs.length)}</dd><small>{state.product.name}</small></div>
            <div><dt>Potongan teks</dt><dd>{number(docs.reduce((n, d) => n + d.chunks, 0))}</dd><small>{number(c.chunk_words)} kata per potongan, tumpang tindih {number(c.overlap_words)} kata</small></div>
            <div className="accent"><dt>Belum punya vektor</dt><dd>{number(state.estimate?.embedding.chunks)}</dd><small>Dibuat saat EC Discovery dijalankan, dengan {state.embedding_model.split("/").pop()}</small></div>
          </dl>
          <section className="card">
            <h2>Potongan per dokumen</h2>
            <Table head={["ID", "Dokumen", "Jenis", "Potongan", "Daftar pustaka dikeluarkan", "Pembaca"]}>
              {docs.map((d) => <tr key={d.doc_id}><td>{d.doc_id}</td><td>{d.title}</td><td>{typeName(d.source_type)}</td><td>{number(d.chunks)}</td><td>{d.references ? `${d.references.place} (${number(d.references.words)} kata)` : "Tidak ditemukan"}</td><td>{d.reader}</td></tr>)}
            </Table>
          </section>
        </>
      )}
    </>
  );
}

function EcPage({ run, title, intro, kind, table, next, children }) {
  const { base, current, chooser, error, none } = useEc(run);
  const { data, error: failed } = useData(base);
  const link = (page) => `#/run/${run.id}/${page}`;
  return (
    <>
      <PageHead label="EC" title={title} intro={intro}>{chooser}{base && <a className="button" download href={fileUrl(`${base}/${table}.csv`)}>↓ CSV</a>}</PageHead>
      <Alert>{error || failed}</Alert>
      {none}
      {data && children(data, Object.fromEntries(data.cr.map((c) => [c.cr_id, c.cr_label])))}
      {current?.parent && <Corrected n={current.correction.changes} />}
      {data && (current.counts.unique > 0 ? <Check key={current.module_run_id} analysis={current.analysis_id} runId={current.module_run_id} kinds={[kind]} evaluation={link("evaluasi_ec")} corrected={link("terkoreksi_ec")} next={next(link)} /> : <NoEc run={run} />)}
    </>
  );
}

const Corrected = ({ n }) => <p className="notice warn">Yang dipakai sekarang versi terkoreksi ({number(n)} koreksi). Yang diperiksa di bawah tetap jawaban AI asli; versi baru dibuat dari semua tanda Anda.</p>;

export const Extraction = ({ run }) => (
  <EcPage run={run} title="Ekstraksi EC" intro="EC yang diusulkan AI dari potongan dokumen, sebelum digabungkan." kind="ec" table="kandidat_ec" next={(link) => <a href={link("konsolidasi_ec")}>Lanjut ke Semantic consolidation</a>}>
    {(d, crs) => {
      const rejected = d.candidates.filter((x) => x.status === "ditolak");
      return (
        <>
          <PerCr data={d} crs={crs} />
          {rejected.length > 0 && (
            <section className="card">
              <h2>Ditolak kode</h2>
              <p className="muted">Tidak ikut diproses, karena kutipannya tidak ditemukan di dokumen atau datanya tidak lengkap.</p>
              <ul className="crs">{rejected.map((x) => <li key={x.ec_candidate_id}><b>{x.ec_name}</b><span className="muted">{x.issues.join(", ")}</span></li>)}</ul>
            </section>
          )}
        </>
      );
    }}
  </EcPage>
);

export const Consolidation = ({ run }) => (
  <EcPage run={run} title="Semantic consolidation" intro="AI membandingkan setiap pasangan EC. Yang mengukur hal yang sama digabung menjadi satu Master EC." kind="grup" table="master_ec" next={(link) => <a href={link("master")}>Lihat Master EC</a>}>
    {(d) => <Pairs data={d} />}
  </EcPage>
);

export function Deduplication({ run }) {
  const { base, chooser, error, none } = useEc(run);
  const { data, error: failed } = useData(base);
  return <><PageHead label="EC" title="Exact deduplication" intro="Dikerjakan kode, tanpa AI, jadi tidak ada yang perlu diperiksa.">{chooser}</PageHead><Alert>{error || failed}</Alert>{none}{data && <Exact data={data} />}</>;
}

function Exact({ data }) {
  const accepted = data.candidates.filter((c) => c.status === "diterima").length;
  const merged = data.unique.filter((u) => u.candidate_ids.length > 1);
  return (
    <section className="card">
      <h2>{number(accepted)} kandidat menjadi {number(data.unique.length)} EC unik</h2>
      <p className="muted">Digabung hanya bila nama, definisi, objek ukur, kondisi, dan satuannya sama persis.{merged.length === 0 && " Tidak ada yang identik."}</p>
      {data.unique.length > 0 && <Table head={["EC", "Satuan", "Dari kandidat"]}>{data.unique.map((u) => <tr key={u.unique_id}><td>{u.ec_name}</td><td>{u.unit}</td><td>{u.candidate_ids.join(", ")}</td></tr>)}</Table>}
    </section>
  );
}

function Pairs({ data }) {
  const [all, setAll] = useState(false);
  const name = Object.fromEntries(data.unique.map((u) => [u.unique_id, u.ec_name]));
  const same = data.pair_labels.filter((l) => l.relation === "equivalent");
  const rows = all ? data.pair_labels : same;
  return (
    <section className="card">
      <div className="row spread">
        <h2>{number(same.length)} dari {number(data.pair_labels.length)} pasangan setara</h2>
        <div className="tabs" role="group" aria-label="Pasangan"><button aria-pressed={!all} onClick={() => setAll(false)}>Setara</button><button aria-pressed={all} onClick={() => setAll(true)}>Semua</button></div>
      </div>
      {data.conflicts.length > 0 && <p className="notice warn">{number(data.conflicts.length)} pasangan setara tidak digabung, karena anggota lain di kelompoknya dinilai tidak setara.</p>}
      {rows.length === 0 ? <p className="muted">Tidak ada yang setara, jadi setiap EC unik menjadi Master EC sendiri.</p> : (
        <Table head={["EC A", "EC B", "Hasil", "Alasan AI"]}>{rows.map((l) => <tr key={l.pair_id}><td>{name[l.ec_a]}</td><td>{name[l.ec_b]}</td><td><span className={"pill " + (l.relation === "equivalent" ? "pos" : "")}>{l.relation === "equivalent" ? "Setara" : "Berbeda"}</span></td><td>{l.reason}</td></tr>)}</Table>
      )}
    </section>
  );
}

/* ---------- HoQ: mapping dan atap ---------- */

const START = { mapping: ["mapping", "Jalankan mapping"], roof: ["atap", "Jalankan atap"], priority: ["mapping", "Jalankan mapping"] };

/** Isi rumah dan alamat run satu modul, atau penjelasan mengapa belum ada. */
function useStage(run, module) {
  const x = useHouse(run);
  const id = x.data?.[module + "_run"];
  const none = x.ec.none || (x.data && (!x.data.ec.length ? <NoEc run={run} /> : !id && <section className="card"><p className="muted">Belum ada hasil. <a href={`#/run/${run.id}/${START[module][0]}`}>{START[module][1]}</a></p></section>));
  return { ...x, id, none, ready: Boolean(id && x.data.ec.length), path: id && `/hoq/analysis/${x.data.analysis.analysis_id}/run/${id}` };
}

const Page = ({ stage, title, intro, children, csv }) => (
  <>
    <PageHead label="HOQ" title={title} intro={intro}>{stage.chooser}{csv && stage.ready && <a className="button" download href={fileUrl(csv)}>↓ CSV</a>}</PageHead>
    <Alert>{stage.error}</Alert>
    {stage.none}
    {stage.ready && children}
  </>
);

const HOW = {
  ec: "Untuk setiap kebutuhan pelanggan, kode memilih potongan yang mirip tetapi tidak saling mengulang (MMR). Hanya potongan ini yang dibaca AI saat mencari EC.",
  mapping: "Untuk setiap pasangan CR–EC, kode memilih potongan yang paling mirip, ditambah potongan asal EC-nya.",
  roof: "Untuk setiap pasangan EC, kode memilih potongan yang paling mirip dengan keduanya.",
};

function Retrieved({ path }) {
  const { data, error } = useData(path + "/retrieval");
  const [item, setItem] = useState("");
  const items = [...new Map((data?.rows ?? []).map((r) => [r.item, r.query])).entries()];
  const chosen = item || items[0]?.[0];
  const rows = data?.rows.filter((r) => r.item === chosen) ?? [];
  return (
    <>
      <Alert>{error}</Alert>
      {data && !items.length && <section className="card"><p className="muted">Tidak ada pencarian di run ini.</p></section>}
      {items.length > 0 && (
        <section className="card">
          <label>Yang dicari<select value={chosen} onChange={(e) => setItem(e.target.value)}>{items.map(([id, q]) => <option key={id} value={id}>{id} · {q.split("\n").map((x) => x.split(" [")[0]).join(" × ")}</option>)}</select></label>
          <p className="muted small">Setelan: {data.config.config}. Kemiripan dihitung dengan {data.config.embedding.split("/").pop()}; angkanya bukan ukuran benar atau salah.</p>
          {!Object.keys(data.chunks).length && <p className="notice warn">Isi dokumennya tidak ada di komputer ini, jadi hanya letaknya yang ditampilkan.</p>}
          <ol className="found">
            {rows.map((r) => {
              const c = data.chunks[r.chunk_id];
              const doc = data.documents[r.chunk_id.split("v")[0]];
              return (
                <li key={r.chunk_id}>
                  <p><b>{doc?.title}</b> <span className="muted">{c ? place(c) : r.chunk_id} · kemiripan {number(r.similarity, 2)} · peringkat {number(r.global_rank)} dari semua potongan</span></p>
                  {c && <details><summary>Baca potongannya</summary><blockquote>{c.text}</blockquote></details>}
                </li>
              );
            })}
          </ol>
        </section>
      )}
    </>
  );
}

export function EcRetrieval({ run }) {
  const { log, chooser, error, none } = useEc(run);
  return <><PageHead label="EC" title="Evidence retrieval" intro={HOW.ec}>{chooser}</PageHead><Alert>{error}</Alert>{none}{log && <Retrieved key={log} path={log} />}</>;
}

const retrievalOf = (module) => function Retrieval({ run }) {
  const stage = useStage(run, module);
  return <Page stage={stage} title="Evidence retrieval" intro={HOW[module]}><Retrieved key={stage.path} path={stage.path} /></Page>;
};
const promptOf = (module, title) => function Prompt({ run }) {
  const stage = useStage(run, module);
  return (
    <>
      <PageHead label="HOQ" title={title} intro="Hanya untuk dibaca. Isinya dikunci setelah Anda setujui.">{stage.chooser}</PageHead>
      <Alert>{stage.error}</Alert>
      {stage.ready ? <ModulePrompts key={stage.path} path={stage.path} /> : (stage.none || run.status !== "done") && <Templates module={module} />}
    </>
  );
};
const logOf = (module, title) => function Log({ run }) {
  const stage = useStage(run, module);
  return <Page stage={stage} title={title} intro="Setiap proses, panggilan AI, token, dan biaya." csv={stage.path + "/log.csv"}><ModuleLog key={stage.path} path={stage.path} /></Page>;
};
export const MapRetrieval = retrievalOf("mapping"), RoofRetrieval = retrievalOf("roof");
export const MapPrompt = promptOf("mapping", "Prompt mapping"), RoofPrompt = promptOf("roof", "Prompt roof");
export const MapLog = logOf("mapping", "Execution log mapping"), RoofLog = logOf("roof", "Execution log roof"), OutputLog = logOf("priority", "Execution log HoQ");

function StageCheck({ run, stage, module, kinds, next, picture }) {
  return (
    <>
      <Check key={stage.id + kinds[0]} analysis={stage.data.analysis.analysis_id} runId={stage.id} kinds={kinds} evaluation={`#/run/${run.id}/${module === "mapping" ? "evaluasi_map" : "evaluasi_atap"}`} corrected={`#/run/${run.id}/${module === "mapping" ? "terkoreksi_map" : "terkoreksi_atap"}`} next={next} picture={picture} />
    </>
  );
}


/** Total satu EC; dalam kurung bila masih ada sel N/A. */
const total = (r) => (r.absolute == null ? "–" : r.rankable ? number(r.absolute, 2) : `(${number(r.absolute, 2)})`);
/** Suku-suku penjumlahannya, misalnya "1,59 × 9 + 0,74 × 0". */
const terms = (d, r) => d.cr.filter((c) => r.contributions[c.cr_id] != null).map((c) => `${number(c.opportunity_score, 2)} × ${d.cells.find((x) => x.cr_id === c.cr_id && x.ec_id === r.ec_id).score}`).join(" + ") || "semua sel N/A";

/** Bobot CR × skor hubungan untuk setiap sel, dan jumlahnya per EC. Angkanya dari perhitungan prioritas, tidak dihitung ulang di sini. */
function Weighted({ data }) {
  const row = Object.fromEntries(data.priority.rows.map((r) => [r.ec_id, r]));
  const cell = Object.fromEntries(data.cells.map((c) => [c.cr_id + c.ec_id, c]));
  return (
    <section className="card">
      <h2>Bobot CR × skor hubungan</h2>
      <p className="muted">Bobot setiap CR adalah Opportunity score-nya, bukan importance saja. Jumlah ke bawah menjadi prioritas teknis EC.</p>
      <div className="scroll">
        <table className="matrix relation weighted">
          <thead><tr><th>Customer requirement</th><th>Bobot (Opp.)</th>{data.ec.map((e) => <th key={e.ec_id}>{e.ec_id}<small>{e.ec_name}</small></th>)}</tr></thead>
          <tbody>
            {data.cr.map((c) => (
              <tr key={c.cr_id}><th>{c.cr_label}</th><td>{number(c.opportunity_score, 2)}</td>
                {data.ec.map((e) => { const v = row[e.ec_id].contributions[c.cr_id], x = cell[c.cr_id + e.ec_id]; return <td key={e.ec_id} className={"r" + x.score.replace("/", "")}>{v == null ? "N/A" : <>{number(v, 2)}<small>{number(c.opportunity_score, 2)} × {x.score}</small></>}</td>; })}
              </tr>
            ))}
            <tr className="sum"><th>Jumlah (prioritas teknis)</th><td />{data.ec.map((e) => <td key={e.ec_id}>{total(row[e.ec_id])}</td>)}</tr>
            <tr className="sum"><th>Peringkat</th><td />{data.ec.map((e) => <td key={e.ec_id}>{row[e.ec_id].rank ?? "–"}</td>)}</tr>
          </tbody>
        </table>
      </div>
      {data.priority.incomplete > 0 && <p className="muted">Angka dalam kurung masih sementara, karena EC itu punya sel N/A. EC seperti itu belum diperingkat.</p>}
    </section>
  );
}

const VERDICT = { ok: ["✓", "Setuju"], no: ["✕", "Tidak setuju"], hm: ["!", "Tinjau ulang"] };
/** Tanda terpenting dari beberapa penilaian: tidak setuju, tinjau ulang, lalu setuju bila semuanya sudah ditandai. */
const verdict = (marks, keys) => { const v = keys.map((k) => marks[k]?.v); return v.includes("no") ? "no" : v.includes("hm") ? "hm" : v.every((x) => x === "ok") ? "ok" : null; };
const Verdict = ({ v }) => (v ? <i className={"verdict " + v} title={VERDICT[v][1]}>{VERDICT[v][0]}</i> : null);

export function Joint({ run }) {
  const stage = useStage(run, "mapping");
  const d = stage.data;
  return (
    <Page stage={stage} title="Joint assessment" intro="Skor hubungan dan arah setiap pasangan CR–EC dinilai dalam satu panggilan LLM." csv={`${stage.base}/hubungan_cr_ec.csv${stage.query}`}>
      {stage.ready && <StageCheck run={run} stage={stage} module="mapping" kinds={["skor", "nol", "arah"]} next={<a href={`#/run/${run.id}/atap`}>Lanjut ke Run roof</a>} picture={(x) => <JointMatrix d={d} {...x} />} />}
    </Page>
  );
}

function JointMatrix({ d, marks, focus, pick }) {
  const cell = Object.fromEntries(d.cells.map((c) => [`${c.cr_id}_${c.ec_id}`, c]));
  const row = Object.fromEntries((d.priority?.rows ?? []).map((r) => [r.ec_id, r]));
  const arrow = Object.fromEntries(d.directions.map((x) => [x.ec_id, x.direction]));
  const example = d.priority?.rows.find((r) => r.absolute > 0);
  const keysOf = (id) => [`skor:${id}`, ...(cell[id].proposal || cell[id].score === "N/A" ? [`nol:${id}`] : []), ...(cell[id].direction !== null ? [`arah:${id}`] : [])];
  return (
    <section className="card">
      <div className="row spread"><h2>Relationship &amp; direction matrix</h2><span className="tag done">Klik sel untuk memeriksa</span></div>
      <div className="scroll">
        <table className="joint">
          <thead><tr><th>Customer requirement</th><th>Opp.</th>{d.ec.map((e) => <th key={e.ec_id} title={e.ec_definition}>{e.ec_id}<span>{e.ec_name}</span><small>{e.unit}</small></th>)}</tr></thead>
          <tbody>
            {d.cr.map((c) => (
              <tr key={c.cr_id}>
                <th><small>{c.cr_id}</small>{c.cr_label}</th><td>{number(c.opportunity_score, 2)}</td>
                {d.ec.map((e) => {
                  const id = `${c.cr_id}_${e.ec_id}`, v = cell[id];
                  const text = v.zero === "proposed" ? "0*" : v.score;
                  return (
                    <td key={e.ec_id}>
                      <button className={`cell-button r${v.score.replace("/", "")}${v.human ? " human" : ""}`} aria-pressed={focus === id} title={v.source === "reasoning" ? "Usulan AI dari penalaran, bukan dari dokumen" : STRENGTH[v.score]} aria-label={`${c.cr_label} × ${e.ec_name}: ${text} ${v.direction ?? ""}`} onClick={() => pick(id)}>
                        {text}{v.direction && ` ${v.direction}`}<Verdict v={verdict(marks, keysOf(id))} />
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr><th>Direction of improvement</th><td />{d.ec.map((e) => <td key={e.ec_id} title={DIRECTION[arrow[e.ec_id]]}>{arrow[e.ec_id] === "conflict" ? "⇅" : arrow[e.ec_id]}</td>)}</tr>
            {d.priority && (
              <>
                <tr><th>Total = Σ (Opp. × skor)</th><td />{d.ec.map((e) => <td key={e.ec_id} title={terms(d, row[e.ec_id])}>{total(row[e.ec_id])}</td>)}</tr>
                <tr><th>Persentase</th><td />{d.ec.map((e) => <td key={e.ec_id}>{row[e.ec_id].relative == null ? "–" : `${number(100 * row[e.ec_id].relative, 1)}%`}</td>)}</tr>
                <tr><th>Peringkat</th><td />{d.ec.map((e) => <td key={e.ec_id}>{row[e.ec_id].rank ?? "–"}</td>)}</tr>
              </>
            )}
          </tfoot>
        </table>
      </div>
      <p className="joint-key">
        <span><i className="r9" />Kuat 9</span><span><i className="r3" />Sedang 3</span><span><i className="r1" />Lemah 1</span><span><i className="r0" />Tidak ada 0</span><span><i className="rNA" />N/A</span><span><i className="human" />Dikoreksi manusia</span>
        {d.unreviewed_zero > 0 && <span>0* usulan AI, belum diperiksa ({number(d.unreviewed_zero)})</span>}
        <span><Verdict v="ok" /> setuju</span><span><Verdict v="no" /> tidak setuju</span><span><Verdict v="hm" /> tinjau ulang</span>
      </p>
      {example && <p className="note">Total adalah perkalian matriks: bobot CR (Opportunity) dikali skor di kolom EC, lalu dijumlahkan ke bawah. Contoh {example.ec_id}: {terms(d, example)} = {total(example)}.{d.priority.incomplete > 0 && " Angka dalam kurung masih sementara, karena sel N/A belum ikut dihitung; EC itu belum diperingkat."}</p>}
    </section>
  );
}

const sign = (v) => v.replace("-", "−");
const facing = (d) => Object.fromEntries(d.directions.map((x) => [x.ec_id, x.direction === "conflict" ? "⇅" : x.direction]));
const names = (d) => Object.fromEntries(d.ec.map((e) => [e.ec_id, e.ec_name]));

export function Correlation({ run }) {
  const stage = useStage(run, "roof");
  const d = stage.data;
  return (
    <Page stage={stage} title="Technical correlation" intro="Bila nilai EC pertama naik, apakah yang kedua ikut naik (+), turun (−), atau tidak berubah (0)? Dinilai AI dari dokumen." csv={`${stage.base}/atap.csv${stage.query}`}>
      {stage.ready && d.pairs.length > 0 && <StageCheck run={run} stage={stage} module="roof" kinds={["atap"]} next={<a href={`#/run/${run.id}/interaksi`}>Lihat Design interaction</a>} picture={(x) => <CorrelationTable d={d} {...x} />} />}
    </Page>
  );
}

function CorrelationTable({ d, marks, focus, pick }) {
  const ec = names(d);
  const at = Object.fromEntries(d.pairs.flatMap((p) => [[p.ec_a + p.ec_b, p], [p.ec_b + p.ec_a, p]]));
  return (
    <section className="card">
      <div className="row spread"><h2>Korelasi antar-EC</h2><span className="tag done">Klik sel untuk memeriksa</span></div>
      <div className="scroll">
        <table className="joint">
          <thead><tr><th>EC</th>{d.ec.slice(1).map((e) => <th key={e.ec_id}>{e.ec_id}<span>{e.ec_name}</span></th>)}</tr></thead>
          <tbody>
            {d.ec.slice(0, -1).map((a, i) => (
              <tr key={a.ec_id}>
                <th><small>{a.ec_id}</small>{ec[a.ec_id]}</th>
                {d.ec.slice(1).map((b, j) => {
                  if (j < i) return <td key={b.ec_id} />;
                  const p = at[a.ec_id + b.ec_id], id = `${p.ec_a}_${p.ec_b}`;
                  return <td key={b.ec_id}><button className={`cell-button c${{ "+": "plus", "-": "minus", 0: "zero", "?": "unknown" }[p.technical_correlation]}${p.human ? " human" : ""}`} aria-pressed={focus === id} aria-label={`${ec[a.ec_id]} dan ${ec[b.ec_id]}: ${p.technical_correlation}`} onClick={() => pick(id)}>{sign(p.technical_correlation)}<Verdict v={verdict(marks, [`atap:${id}`])} /></button></td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function Interaction({ run }) {
  const stage = useStage(run, "roof");
  const d = stage.data;
  const ec = d ? names(d) : {}, arrow = d ? facing(d) : {};
  return (
    <Page stage={stage} title="Design interaction" intro="Dihitung kode dari korelasi teknis dan arah perbaikan kedua EC, tanpa AI." csv={`${stage.base}/atap.csv${stage.query}`}>
      <section className="card">
        <h2>Sinergi dan trade-off</h2>
        <Table head={["Pasangan EC", "Korelasi", "Arah", "Interaksi"]}>
          {d?.pairs?.map((p) => <tr key={p.ec_a + p.ec_b}><td>{ec[p.ec_a]} × {ec[p.ec_b]}</td><td>{sign(p.technical_correlation)}</td><td>{arrow[p.ec_a]} / {arrow[p.ec_b]}</td><td><span className={"pill " + ({ synergy: "pos", trade_off: "neg" }[p.design_interaction] ?? "")} title={p.interaction_basis}>{INTERACTION[p.design_interaction]}</span></td></tr>)}
        </Table>
      </section>
    </Page>
  );
}

/* ---------- HoQ output ---------- */

export const Rules = () => (
  <>
    <PageHead label="HOQ" title="Aturan perhitungan" intro="Semua di halaman ini dihitung kode, tanpa AI." />
    <section className="card">
      <h2>Prioritas teknis</h2>
      <p>Bobot CR yang dipakai adalah <b>Opportunity score</b>, yaitu importance ditambah selisihnya dengan satisfaction bila belum terpenuhi. Importance saja tidak dipakai sebagai bobot.</p>
      <p className="formula">P<sub>j</sub> = Σ (Opportunity CR<sub>i</sub> × skor hubungan<sub>ij</sub>)</p>
      <p>Setiap EC mendapat jumlah dari semua kebutuhan pelanggan yang dilayaninya. Makin penting kebutuhannya dan makin kuat hubungannya, makin tinggi prioritasnya.</p>
      <dl className="terms">
        <dt>N/A bukan 0</dt><dd>N/A berarti belum diketahui dan tidak dijumlahkan. 0 berarti tidak berhubungan, jadi termasuk diketahui.</dd>
        <dt>Peringkat</dt><dd>Hanya EC yang semua selnya diketahui yang diperingkat. EC lain ditampilkan terpisah dengan nilai sementara dalam kurung.</dd>
        <dt>0* (usulan AI)</dt><dd>Sel yang tidak dibahas dokumen dan menurut penalaran AI tidak memiliki mekanisme. Langsung dihitung, tetapi peringkatnya berlabel sementara sampai semuanya diperiksa.</dd>
        <dt>Persentase</dt><dd>P sebuah EC dibagi jumlah P semua EC yang lengkap.</dd>
        <dt>Coverage berbobot Opportunity</dt><dd>Bagian bobot Opportunity yang selnya sudah diketahui untuk EC itu.</dd>
      </dl>
    </section>
    <section className="card">
      <h2>Sinergi dan trade-off</h2>
      <p>Arah kedua EC dibandingkan dengan korelasinya.</p>
      <Table head={["Arah kedua EC", "Korelasi +", "Korelasi −"]}><tr><td>Sama (↑↑ atau ↓↓)</td><td>Sinergi</td><td>Trade-off</td></tr><tr><td>Berlawanan (↑↓)</td><td>Trade-off</td><td>Sinergi</td></tr><tr><td>Ada yang ◇, ⇅, atau ?</td><td>Belum diketahui</td><td>Belum diketahui</td></tr></Table>
      <p className="muted">Korelasi 0 berarti tidak saling memengaruhi; korelasi ? berarti belum diketahui.</p>
    </section>
  </>
);

export function Priority({ run }) {
  const stage = useStage(run, "priority");
  const d = stage.data;
  return (
    <Page stage={stage} title="Prioritas teknis" intro="Urutan EC menurut jumlah Opportunity × skor hubungan." csv={`${stage.base}/prioritas_teknis.csv${stage.query}`}>
      {d?.priority && (
        <>
          <Ranking data={d} />
          <Weighted data={d} />
        </>
      )}
    </Page>
  );
}
