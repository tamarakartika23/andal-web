import { useState } from "react";
import { fileUrl } from "./api.js";
import { number } from "./format.js";
import { ModuleLog, ModulePrompts, NotYet, PerCr, place, Quote, remember, Templates, typeName, useEc, useHoq } from "./Hoq.jsx";
import Check from "./HoqReview.jsx";
import { DIRECTION, INTERACTION, NoEc, Proposal, Ranking, STRENGTH, useHouse } from "./House.jsx";
import { Alert, PageHead, useData } from "./ui.jsx";

/* Halaman antara setiap modul, menurut urutan prosesnya. Semuanya hanya membaca keluaran yang tersimpan. */

const sign = (v) => v.replace("-", "−");
const byDocument = (c) => (c.proposal ? "N/A" : c.score);
const Table = ({ head, children }) => <div className="scroll"><table><thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead><tbody>{children}</tbody></table></div>;

/* ---------- EC Discovery ---------- */

export function Indexing({ run }) {
  const { state, error } = useHoq(run);
  const docs = state?.product?.documents.filter((d) => d.active ?? true).map((d) => ({ ...d.versions.at(-1), doc_id: d.doc_id })) ?? [];
  const c = state?.chunking;
  return (
    <>
      <PageHead label="EC DISCOVERY" title="Document indexing" intro="Setiap dokumen dipotong menjadi bagian pendek, lalu diubah menjadi vektor supaya dapat dicari menurut maknanya." />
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

function EcPage({ run, title, intro, table, children }) {
  const { base, chooser, error, none } = useEc(run);
  const { data, error: failed } = useData(base);
  return (
    <>
      <PageHead label="EC DISCOVERY" title={title} intro={intro}>{chooser}{table && base && <a className="button" download href={fileUrl(`${base}/${table}.csv`)}>↓ CSV</a>}</PageHead>
      <Alert>{error || failed}</Alert>
      {none}
      {data && children(data, Object.fromEntries(data.cr.map((c) => [c.cr_id, c.cr_label])))}
    </>
  );
}

export const Extraction = ({ run }) => (
  <EcPage run={run} title="Ekstraksi EC" intro="Semua EC yang diusulkan AI dari potongan dokumen, sebelum digabungkan." table="kandidat_ec">
    {(d, crs) => (
      <>
        <PerCr data={d} crs={crs} />
        {d.candidates.map((x) => (
          <section className="card" key={x.ec_candidate_id}>
            <div className="row spread"><h2>{x.ec_name} <span className="muted">[{x.unit}]</span></h2><span className={"pill " + (x.status === "diterima" ? "pos" : "neg")}>{x.status === "diterima" ? "Kutipan ditemukan" : `Ditolak: ${x.issues.join(", ")}`}</span></div>
            <p>{x.ec_definition} Objek ukur: {x.measurement_object}.{x.measurement_condition && ` Kondisi: ${x.measurement_condition}.`}</p>
            <p className="muted">Alasan AI: {x.rationale}{x.abstraction_note && ` ${x.abstraction_note}`}</p>
            {x.evidence ? <ul className="evidence"><Quote e={{ ...x.evidence, evidence_type: x.evidence_type }} data={d} note={`${x.ec_candidate_id}, untuk “${crs[x.origin_cr_id]}”`} /></ul> : <p className="muted">{x.ec_candidate_id}, untuk “{crs[x.origin_cr_id]}”</p>}
          </section>
        ))}
      </>
    )}
  </EcPage>
);

export const Deduplication = ({ run }) => (
  <EcPage run={run} title="Exact deduplication" intro="Dikerjakan kode. EC digabung hanya bila nama, definisi, objek ukur, kondisi, dan satuannya sama persis.">
    {(d) => {
      const accepted = d.candidates.filter((c) => c.status === "diterima").length;
      return (
        <section className="card">
          <h2>{number(accepted)} kandidat menjadi {number(d.unique.length)} EC unik</h2>
          {d.unique.length === accepted && <p className="muted">Tidak ada kandidat yang identik.</p>}
          {d.unique.length > 0 && <Table head={["ID", "EC", "Satuan", "Dari kandidat"]}>{d.unique.map((u) => <tr key={u.unique_id}><td>{u.unique_id}</td><td>{u.ec_name}</td><td>{u.unit}</td><td>{u.candidate_ids.join(", ")}</td></tr>)}</Table>}
        </section>
      );
    }}
  </EcPage>
);

export const Consolidation = ({ run }) => (
  <EcPage run={run} title="Semantic consolidation" intro="AI membandingkan setiap pasangan EC: apakah mengukur hal yang sama? Yang setara digabung menjadi satu Master EC.">
    {(d) => <Pairs data={d} />}
  </EcPage>
);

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
      {rows.length === 0 ? <p className="muted">Tidak ada EC yang digabung, jadi setiap EC unik menjadi Master EC sendiri.</p> : (
        <Table head={["EC A", "EC B", "Hasil", "Alasan AI"]}>{rows.map((l) => <tr key={l.pair_id}><td>{name[l.ec_a]}</td><td>{name[l.ec_b]}</td><td><span className={"pill " + (l.relation === "equivalent" ? "pos" : "")}>{l.relation === "equivalent" ? "Setara" : "Berbeda"}</span></td><td>{l.reason}</td></tr>)}</Table>
      )}
    </section>
  );
}

export function EcReview({ run }) {
  const { current, chooser, error, none } = useEc(run);
  return (
    <>
      <PageHead label="EC DISCOVERY" title="Evaluasi EC" intro="Setujui, perbaiki, atau tandai setiap EC untuk ditinjau ulang.">{chooser}{current?.counts.master_ec > 0 && <a className="button primary" href={`#/run/${run.id}/mapping`}>Lanjut ke mapping</a>}</PageHead>
      <Alert>{error}</Alert>
      {none}
      {current?.parent && <Corrected n={current.correction.changes} />}
      {current && (current.counts.master_ec ? <Check key={current.module_run_id} analysis={current.analysis_id} runId={current.module_run_id} evaluation={`#/run/${run.id}/evaluasi_hoq`} onCorrected={(id) => { remember(run.id, id); location.hash = `/run/${run.id}/mapping`; }} /> : <NoEc run={run} />)}
    </>
  );
}

const Corrected = ({ n }) => <p className="notice warn">Yang dipakai sekarang versi terkoreksi ({number(n)} koreksi). Yang diperiksa di bawah tetap jawaban AI asli; versi baru dibuat dari semua tanda Anda.</p>;

/* ---------- evidence retrieval, prompt, log, dan evaluasi: sama untuk setiap modul ---------- */

const LABEL = { ec: "EC DISCOVERY", mapping: "CR–EC MAPPING", roof: "HOQ ROOF", priority: "HOQ OUTPUT" };
const START = { mapping: ["mapping", "Jalankan mapping"], roof: ["atap", "Jalankan atap"], priority: ["mapping", "Jalankan mapping"] };

/** Isi rumah dan alamat run satu modul, atau penjelasan mengapa belum ada. */
function useStage(run, module) {
  const x = useHouse(run);
  const id = x.data?.[module + "_run"];
  const none = x.ec.none || (x.data && (!x.data.ec.length ? <NoEc run={run} /> : !id && <section className="card"><p className="muted">Belum ada hasil. <a href={`#/run/${run.id}/${START[module][0]}`}>{START[module][1]}</a></p></section>));
  return { ...x, id, none, ready: Boolean(id && x.data.ec.length), path: id && `/hoq/analysis/${x.data.analysis.analysis_id}/run/${id}` };
}

const Page = ({ stage, module, title, intro, children, csv }) => (
  <>
    <PageHead label={LABEL[module]} title={title} intro={intro}>{stage.chooser}{csv && stage.ready && <a className="button" download href={fileUrl(csv)}>↓ CSV</a>}</PageHead>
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
  return <><PageHead label={LABEL.ec} title="Evidence retrieval" intro={HOW.ec}>{chooser}</PageHead><Alert>{error}</Alert>{none}{log && <Retrieved key={log} path={log} />}</>;
}
const retrievalOf = (module) => function Retrieval({ run }) {
  const stage = useStage(run, module);
  return <Page stage={stage} module={module} title="Evidence retrieval" intro={HOW[module]}><Retrieved key={stage.path} path={stage.path} /></Page>;
};
const promptOf = (module, title) => function Prompt({ run }) {
  const stage = useStage(run, module);
  return (
    <>
      <PageHead label={LABEL[module]} title={title} intro="Hanya untuk dibaca. Isinya dikunci setelah Anda setujui.">{stage.chooser}</PageHead>
      <Alert>{stage.error}</Alert>
      {stage.ready ? <ModulePrompts key={stage.path} path={stage.path} /> : (stage.none || run.status !== "done") && <Templates module={module} />}
    </>
  );
};
const logOf = (module, title) => function Log({ run }) {
  const stage = useStage(run, module);
  return <Page stage={stage} module={module} title={title} intro="Setiap proses, panggilan AI, token, dan biaya di modul ini." csv={stage.path + "/log.csv"}><ModuleLog key={stage.path} path={stage.path} /></Page>;
};
const reviewOf = (module, title) => function Review({ run }) {
  const stage = useStage(run, module);
  const correction = stage.data?.steps[module]?.runs.find((m) => m.module_run_id === stage.id)?.correction;
  return (
    <Page stage={stage} module={module} title={title} intro="Setujui, koreksi, atau tandai untuk ditinjau ulang.">
      {correction && <Corrected n={correction.changes} />}
      <Check key={stage.id} analysis={stage.data?.analysis.analysis_id} runId={stage.id} evaluation={`#/run/${run.id}/evaluasi_hoq`} onCorrected={() => { stage.showNewest(); location.hash = `/run/${run.id}/hoq`; }} />
    </Page>
  );
};
export const MapRetrieval = retrievalOf("mapping"), RoofRetrieval = retrievalOf("roof");
export const MapPrompt = promptOf("mapping", "Prompt mapping"), RoofPrompt = promptOf("roof", "Prompt roof");
export const MapLog = logOf("mapping", "Execution log mapping"), RoofLog = logOf("roof", "Execution log roof"), OutputLog = logOf("priority", "Execution log HoQ");
export const MapReview = reviewOf("mapping", "Evaluasi mapping"), RoofReview = reviewOf("roof", "Evaluasi roof");

const labels = (d) => [Object.fromEntries(d.cr.map((c) => [c.cr_id, c.cr_label])), Object.fromEntries(d.ec.map((e) => [e.ec_id, e.ec_name]))];

/* ---------- CR–EC mapping ---------- */

export function Joint({ run }) {
  const stage = useStage(run, "mapping");
  const [cr, ec] = stage.data ? labels(stage.data) : [];
  const empty = stage.data?.cells.filter((c) => c.proposal) ?? [];
  return (
    <Page stage={stage} module="mapping" title="Joint assessment" intro="Skor dan arah setiap pasangan CR–EC dinilai dalam satu panggilan, hanya dari dokumen." csv={`${stage.base}/hubungan_cr_ec.csv${stage.query}`}>
      {stage.data?.cells.map((c) => (
        <details className="card fold-card" key={c.cr_id + c.ec_id}>
          <summary><b className="value">{byDocument(c)}{c.direction && ` ${c.direction}`}</b> {cr[c.cr_id]} × {ec[c.ec_id]}</summary>
          {c.human && <p className="fix-note">Nilainya sudah dikoreksi manusia.</p>}
          {c.mechanism && <p>Mekanisme: {c.mechanism}</p>}
          <p>Alasan skor: {c.relationship_rationale}</p>
          {c.relationship_evidence && <ul className="evidence"><Quote e={{ ...c.relationship_evidence, evidence_type: c.evidence_type }} data={stage.data} note="bukti skor" /></ul>}
          {c.direction && <p>Alasan arah: {c.direction_rationale}</p>}
          {c.direction_evidence && <ul className="evidence"><Quote e={c.direction_evidence} data={stage.data} note="bukti arah" /></ul>}
        </details>
      ))}
      {empty.length > 0 && (
        <section className="card">
          <h2>Pemeriksaan sel tanpa bukti dokumen</h2>
          <p className="muted">Untuk sel N/A, AI ditanya sekali lagi dengan prompt lain: adakah mekanisme yang masuk akal? Bila tidak, ia mengusulkan 0. Ini penalaran, bukan bukti dokumen.</p>
          {empty.map((c) => <div className="to-check" key={c.cr_id + c.ec_id}><h3>{cr[c.cr_id]} × {ec[c.ec_id]} <span className={"pill " + (c.proposal.status === "mungkin_ada" ? "limited" : "")}>{c.proposal.status === "mungkin_ada" ? "Tetap N/A" : "Usulan 0"}</span></h3><Proposal value={c.proposal} /></div>)}
        </section>
      )}
    </Page>
  );
}

export function RelationshipMatrix({ run }) {
  const stage = useStage(run, "mapping");
  const d = stage.data;
  const cell = Object.fromEntries((d?.cells ?? []).map((c) => [c.cr_id + c.ec_id, c]));
  const count = (v) => d.cells.filter((c) => c.score === v).length;
  return (
    <Page stage={stage} module="mapping" title="Relationship matrix" intro="Kekuatan hubungan setiap kebutuhan pelanggan dengan setiap EC." csv={`${stage.base}/hubungan_cr_ec.csv${stage.query}`}>
      {d && (
        <section className="card">
          <div className="scroll">
            <table className="matrix relation">
              <thead><tr><th>Customer requirement</th><th>Opp.</th>{d.ec.map((e) => <th key={e.ec_id} title={e.ec_definition}>{e.ec_id}<small>{e.ec_name}</small></th>)}</tr></thead>
              <tbody>{d.cr.map((c) => <tr key={c.cr_id}><th>{c.cr_label}</th><td>{number(c.opportunity_score, 2)}</td>{d.ec.map((e) => { const v = cell[c.cr_id + e.ec_id]; return <td key={e.ec_id} className={"r" + v.score.replace("/", "")} title={v.source === "reasoning" ? "Tidak ada mekanisme, menurut penalaran AI" : STRENGTH[v.score]}>{v.zero === "proposed" ? "0*" : v.score}</td>; })}</tr>)}</tbody>
            </table>
          </div>
          <p className="muted">{["9", "3", "1", "0", "N/A"].map((v) => `${v}: ${number(count(v))} sel`).join(" · ")}.{d.unreviewed_zero > 0 && ` 0* = usulan AI yang belum diperiksa (${number(d.unreviewed_zero)}).`}</p>
        </section>
      )}
    </Page>
  );
}

export function Directions({ run }) {
  const stage = useStage(run, "mapping");
  const [cr, ec] = stage.data ? labels(stage.data) : [];
  return (
    <Page stage={stage} module="mapping" title="Direction of improvement" intro="Arah setiap EC dirangkum kode dari arah di setiap kebutuhan pelanggan. Bila berlawanan, ditulis ⇅ dan tidak dipaksakan.">
      <section className="card">
        <Table head={["ID", "EC", "Arah", "Arti", "Arah menurut setiap kebutuhan"]}>
          {stage.data?.directions.map((d) => <tr key={d.ec_id}><td>{d.ec_id}</td><td>{ec[d.ec_id]}</td><td><b className="value">{d.direction === "conflict" ? "⇅" : d.direction}</b></td><td>{DIRECTION[d.direction]}</td><td>{Object.entries(d.by_cr).map(([id, v]) => `${cr[id]}: ${v}`).join("; ") || <span className="muted">Tidak ada hubungan yang diketahui</span>}</td></tr>)}
        </Table>
      </section>
    </Page>
  );
}

/* ---------- HoQ roof ---------- */

export function Correlation({ run }) {
  const stage = useStage(run, "roof");
  const [, ec] = stage.data ? labels(stage.data) : [];
  return (
    <Page stage={stage} module="roof" title="Technical correlation" intro="Bila nilai EC pertama naik, apakah EC kedua ikut naik (+), turun (−), atau tidak berubah (0)? Dinilai AI dari dokumen." csv={`${stage.base}/atap.csv${stage.query}`}>
      {stage.data?.pairs?.map((p) => (
        <details className="card fold-card" key={p.ec_a + p.ec_b}>
          <summary><b className="value">{sign(p.technical_correlation)}</b> {ec[p.ec_a]} ↔ {ec[p.ec_b]}</summary>
          {p.human && <p className="fix-note">Korelasi dari {p.human.by.role}, semula {sign(p.human.before)}. {p.human.why}</p>}
          <p>Alasan AI: {p.rationale}{p.condition && ` Kondisi: ${p.condition}`}</p>
          {p.evidence && <ul className="evidence"><Quote e={p.evidence} data={stage.data} /></ul>}
        </details>
      ))}
    </Page>
  );
}

export function Interaction({ run }) {
  const stage = useStage(run, "roof");
  const [, ec] = stage.data ? labels(stage.data) : [];
  const pairs = stage.data?.pairs ?? [];
  return (
    <Page stage={stage} module="roof" title="Design interaction" intro="Dihitung kode dari korelasi teknis dan arah kedua EC, tanpa AI.">
      <dl className="tiles">{Object.entries(INTERACTION).map(([k, label]) => <div key={k}><dt>{label}</dt><dd>{number(pairs.filter((p) => p.design_interaction === k).length)}</dd><small>pasangan EC</small></div>)}</dl>
      <section className="card">
        <Table head={["EC A", "EC B", "Interaksi", "Dasar perhitungan"]}>{pairs.map((p) => <tr key={p.ec_a + p.ec_b}><td>{ec[p.ec_a]}</td><td>{ec[p.ec_b]}</td><td><span className={"pill " + ({ synergy: "pos", trade_off: "neg" }[p.design_interaction] ?? "")}>{INTERACTION[p.design_interaction]}</span></td><td>{p.interaction_basis}</td></tr>)}</Table>
      </section>
    </Page>
  );
}

/* ---------- HoQ output ---------- */

export const Rules = () => (
  <>
    <PageHead label="HOQ OUTPUT" title="Aturan perhitungan" intro="Semua di halaman ini dihitung kode, tanpa AI." />
    <section className="card">
      <h2>Prioritas teknis</h2>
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
  const [, ec] = d ? labels(d) : [];
  const cell = Object.fromEntries((d?.cells ?? []).map((c) => [c.cr_id + c.ec_id, c]));
  return (
    <Page stage={stage} module="priority" title="Technical prioritization" intro="Urutan EC menurut jumlah Opportunity × skor hubungan." csv={`${stage.base}/prioritas_teknis.csv${stage.query}`}>
      {d?.priority && (
        <>
          <Ranking data={d} />
          <section className="card">
            <h2>Rincian perhitungan</h2>
            <Table head={["EC", ...d.cr.map((c) => `${c.cr_label} (${number(c.opportunity_score, 2)})`), "Jumlah", "Coverage"]}>
              {d.priority.rows.map((r) => <tr key={r.ec_id}><td>{ec[r.ec_id]}</td>{d.cr.map((c) => { const v = r.contributions[c.cr_id]; return <td key={c.cr_id}>{v == null ? "N/A" : `× ${cell[c.cr_id + r.ec_id].score} = ${number(v, 2)}`}</td>; })}<td><b>{r.absolute == null ? "–" : number(r.absolute, 2)}</b></td><td>{r.coverage == null ? "–" : `${number(100 * r.coverage, 0)}%`}</td></tr>)}
            </Table>
          </section>
        </>
      )}
    </Page>
  );
}
