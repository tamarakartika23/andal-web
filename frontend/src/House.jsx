import { useState } from "react";
import { fileUrl, post } from "./api.js";
import { date, number, usd } from "./format.js";
import { Job, Quote, RunStatus, useEc } from "./Hoq.jsx";
import { percent as share, range, StageBar, VERDICTS } from "./Evaluation.jsx";
import KeyForm from "./KeyForm.jsx";
import { Alert, PageHead, useData, Versions } from "./ui.jsx";

const percent = (value, digits = 0) => (value == null ? "–" : number(value * 100, digits) + "%");
const RELATED = ["9", "3", "1"];
export const STRENGTH = { 9: "Hubungan kuat", 3: "Hubungan sedang", 1: "Hubungan lemah", 0: "Tidak ada hubungan, menurut dokumen", "N/A": "Belum diketahui: tidak ada bukti" };
export const DIRECTION = { "↑": "Dinaikkan", "↓": "Diturunkan", "◇": "Ada nilai optimum", "?": "Belum diketahui", conflict: "Berlawanan antar-CR" };
export const INTERACTION = { synergy: "Sinergi", trade_off: "Trade-off", no_interaction: "Tidak saling memengaruhi", unknown: "Belum diketahui" };
const isProxy = (cell) => RELATED.includes(cell.score) && cell.outcome_type === "proksi";

const picked = {}; // hasil EC -> mapping yang dipilih untuk dilihat

/** Isi rumah untuk hasil EC yang dipilih. */
export function useHouse(run) {
  const ec = useEc(run);
  const [tick, setTick] = useState(0);
  const id = ec.current?.module_run_id;
  const base = ec.current ? `/hoq/analysis/${ec.current.analysis_id}/hoq/${id}` : null;
  const view = picked[id] ?? {}; // {mapping, automatic}
  const query = `?mapping=${view.mapping ?? ""}&roof=${view.automatic ? "otomatis" : ""}`;
  const job = ec.hoq.state?.job;
  const { data, error } = useData(base && base + query, `${tick} ${job?.status} ${job?.module}`);
  const maps = data?.steps.mapping?.runs.filter((m) => m.status === "done") ?? [];
  const parents = Object.fromEntries(maps.map((m) => [m.module_run_id, m.parent]));
  const rootOf = (m) => (parents[m] ? rootOf(parents[m]) : m);
  const root = data?.mapping_run && rootOf(data.mapping_run);
  const newest = (of) => maps.find((m) => rootOf(m.module_run_id) === of)?.module_run_id;
  const use = (value) => { picked[id] = value; setTick((n) => n + 1); };
  const originals = maps.filter((m) => !m.parent);
  const has = Boolean(root) && (newest(root) !== root || data.roof_corrected);
  const chooser = ec.current && (
    <>
      {originals.length > 1 && <label className="row">Mapping<select value={root} onChange={(e) => use({ mapping: newest(e.target.value) })}>{originals.map((m) => <option key={m.module_run_id} value={m.module_run_id}>{date(m.created)} · {[...new Set(Object.values(m.models))].join(", ")}</option>)}</select></label>}
      {root && <Versions corrected={has && !view.automatic} has={has} choose={(corrected) => use({ mapping: corrected ? newest(root) : root, automatic: !corrected })} />}
    </>
  );
  return { ec, base, query, data, error: ec.error || error, chooser, job, choose: (m) => { picked[id] = { mapping: m }; }, showNewest: () => { delete picked[id]; setTick((n) => n + 1); }, reload: () => setTick((n) => n + 1) };
}

export const NoEc = ({ run }) => <section className="card"><p className="muted">Hasil EC ini kosong, jadi tidak ada yang dapat dipetakan. <a href={`#/run/${run.id}/dokumen`}>Tambah dokumen</a></p></section>;

/* ---------- menjalankan ---------- */

/** Halaman satu modul: jalankan di atas, periksa hasilnya di bawah. */
function ModulePage({ run, status, setStatus, module, title, intro, stepTitle, text, waiting }) {
  const { ec, data, error, chooser, job, showNewest, reload } = useHouse(run);
  const [failed, setFailed] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (path, body, after) => {
    setBusy(true);
    setFailed("");
    try {
      await post(path, body);
      after?.();
      await ec.hoq.load();
    } catch (e) {
      setFailed(e.message);
    }
    setBusy(false);
  };
  const running = job?.status === "running";
  const base = data && `/hoq/analysis/${data.analysis.analysis_id}`;
  const step = data?.steps[module];
  const done = data?.[module + "_run"];
  const shown = step?.runs.find((m) => m.module_run_id === done);
  return (
    <>
      <PageHead label="HOQ" title={title} intro={intro}>
        {chooser}
        {data?.priority && <a className="button primary" href={`#/run/${run.id}/hoq`}>Lihat House of Quality</a>}
      </PageHead>
      <Alert>{failed || error}</Alert>
      {ec.none}
      {data && !data.ec.length && <NoEc run={run} />}
      {data?.ec.length > 0 && (
        <>
          {!status?.key_set && status && <KeyForm status={status} setStatus={setStatus} />}
          {!data.documents_here && <p className="notice warn">Hasil ini dari komputer lain. Untuk menjalankan modul di sini, unggah dokumennya dan jalankan EC Discovery lagi. Memeriksa hasilnya tetap bisa.</p>}
          <Job job={job} except={module} disabled={busy} cancel={() => send(`/hoq/run/${run.id}/cancel`, {})} />
          <RunStatus module={module} job={job} last={shown ?? step?.runs[0]} disabled={busy} cancel={() => send(`/hoq/run/${run.id}/cancel`, {})}>
            <p className="row">
              <a className="button primary" href={`#/run/${run.id}/${module === "mapping" ? "joint" : "korelasi"}`}>Baca dan periksa hasil</a>
            </p>
          </RunStatus>
          <Step data={data} status={status} disabled={busy || running || !data.documents_here} module={module} step={step} done={done} title={stepTitle} text={step ? text(data) : waiting}
            corrected={ec.current.parent} run={(body) => send(`${base}/start/${module}`, body, module === "mapping" ? showNewest : reload)} />
          {module === "mapping" && done && !data.priority && !running && (
            <section className="card">
              <h2>Prioritas teknis belum dihitung</h2>
              <p className="muted">Dihitung kode dari mapping ini, tanpa panggilan AI.</p>
              <button className="primary" disabled={busy} onClick={() => send(`${base}/priority/${data.mapping_run}`, {}, reload)}>Hitung prioritas</button>
            </section>
          )}
        </>
      )}
    </>
  );
}

export const Mapping = (props) => (
  <ModulePage {...props} module="mapping" title="Jalankan mapping" intro="Kekuatan hubungan setiap kebutuhan pelanggan dengan setiap EC, dan arah perbaikannya." stepTitle="Mapping CR–EC"
    text={(d) => `${number(d.cr.length)} CR × ${number(d.ec.length)} EC. Satu panggilan menilai skor (9/3/1/0/N/A) dan arah dari dokumen. Untuk sel yang tidak dibahas dokumen, AI lalu mencari mekanismenya; bila tidak ada, ia mengusulkan 0. Prioritas teknis dihitung otomatis setelahnya, tanpa AI.`} />
);

export const Roof = (props) => (
  <ModulePage {...props} module="roof" title="Jalankan atap" intro="Korelasi teknis antar-EC, serta sinergi dan trade-off-nya." stepTitle="Atap HoQ"
    text={() => "Setiap pasangan EC dinilai sekali. Sinergi dan trade-off dihitung kode dari korelasi dan arah."} waiting="Selesaikan mapping dulu, karena sinergi dan trade-off memerlukan arah setiap EC." />
);

function Step({ module, step, done, title, text, status, data, disabled, corrected, run }) {
  const [model, setModel] = useState(data.default_model);
  const [fresh, setFresh] = useState(false);
  const old = step?.runs.find((m) => m.module_run_id === done);
  const outdated = old && !old.current_prompts;
  const unchecked = module === "mapping" && outdated ? data.cells.filter((c) => c.score === "N/A" && !c.proposal).length : 0;
  const average = step?.average_usd[model];
  return (
    <section className={"card" + (step ? "" : " waiting-card")}>
      <div className="row spread"><h2>{done ? "Jalankan ulang" : title}</h2></div>
      <p className="muted">{text}</p>
      {step && step.calls === 0 && !done && <p className="muted">Hanya ada satu EC, jadi tidak ada pasangan yang perlu dinilai.</p>}
      {step && (
        <>
          <div className="row bottom">
            <label className="short">
              Model
              <select value={model} disabled={disabled} onChange={(e) => setModel(e.target.value)}>
                {Object.entries(status?.models ?? {}).map(([key, m]) => <option key={key} value={key}>{m.name}</option>)}
              </select>
            </label>
            <button className={done && !outdated && !fresh ? "" : "primary"} disabled={disabled || !status?.key_set} onClick={() => run({ approved_calls: step.calls, refs: step.refs, fresh, models: Object.fromEntries(step.stages.map((s) => [s, model])) })}>
              {done ? "Jalankan ulang" : `Setujui ${number(step.calls)} panggilan dan jalankan`}
            </button>
          </div>
          {done && <label className="check"><input type="checkbox" checked={fresh} disabled={disabled} onChange={(e) => setFresh(e.target.checked)} />Tanya AI dari awal, tanpa memakai jawaban lama (biaya penuh; berguna untuk melihat apakah jawabannya konsisten)</label>}
          <p className="muted small">
            {number(step.calls)} panggilan{module === "mapping" && ", ditambah satu untuk setiap sel yang tidak dibahas dokumen"}. {average != null ? `Perkiraan ${usd(average * step.calls)}, dari rata-rata log di komputer ini.` : "Biaya dengan model ini belum pernah tercatat di komputer ini."}
            {done && !fresh && (unchecked > 0 ? ` Bila modelnya sama, jawaban lama dipakai lagi; yang ditanyakan ke AI hanya ${number(unchecked)} sel N/A, untuk usulan 0.` : outdated ? " Bila modelnya sama, jawaban yang promptnya tidak berubah dipakai lagi tanpa biaya." : " Bila model dan inputnya sama, hasil yang ada dipakai lagi tanpa biaya.")}
            {!done && corrected && " Pasangan yang EC-nya tidak berubah memakai jawaban lama, jadi biayanya lebih kecil dari perkiraan."}
          </p>
        </>
      )}
    </section>
  );
}

/* ---------- rumah ---------- */

export function House({ run }) {
  const { ec, base, query, data, error, chooser } = useHouse(run);
  const [open, setOpen] = useState(null);
  const ready = data?.priority;
  const known = data?.cells.filter((c) => c.score !== "N/A").length;
  const human = data?.cells.filter((c) => c.human).length;
  const unsupported = data?.cells.filter((c) => c.source === "human").length;
  const file = (name) => fileUrl(`${base}/${name}${query}`);
  return (
    <>
      <PageHead label="HOQ" title="House of Quality" intro={data ? `${data.analysis.product_name}. Klik sel, atap, atau nama EC untuk membaca buktinya.` : "Matriks hubungan, atap, dan prioritas teknis."}>{chooser}</PageHead>
      <Alert>{error}</Alert>
      {ec.none}
      {data && !data.ec.length && <NoEc run={run} />}
      {data?.ec.length > 0 && !ready && <section className="card"><p className="muted">Matriksnya belum ada. <a href={`#/run/${run.id}/mapping`}>Jalankan mapping</a></p></section>}
      {ready && (
        <>
          <dl className="tiles three">
            <div><dt>Kandidat CR</dt><dd>{number(data.cr.length)}</dd><small>CR {data.analysis.source.output_version}, berbobot Opportunity</small></div>
            <div><dt>Master EC</dt><dd>{number(data.ec.length)}</dd><small>{number(data.priority.complete)} lengkap, {number(data.priority.incomplete)} belum</small></div>
            <div className="accent"><dt>Sel yang diketahui</dt><dd>{percent(known / data.cells.length)}</dd><small>{number(known)} dari {number(data.cells.length)} pasangan CR–EC{unsupported > 0 && `; ${number(unsupported)} dari penilaian manusia tanpa dokumen`}</small></div>
          </dl>
          <section className="card">
            <div className="row spread">
              <h2>Matriks HoQ</h2>
              <p className="row small get"><span className="muted">Unduh:</span>
                <a download href={file("figure.png")}>PNG</a><a download href={file("figure.svg")}>SVG</a><a download href={file("hubungan_cr_ec.csv")}>CSV hubungan</a>
                {data.pairs && <a download href={file("atap.csv")}>CSV atap</a>}<a download href={file("prioritas_teknis.csv")}>CSV prioritas</a>
              </p>
            </div>
            {data.unreviewed_zero > 0 && <p className="notice warn"><strong>Peringkat sementara:</strong> {number(data.unreviewed_zero)} usulan 0 dari AI (0*) belum diperiksa. Usulan itu dari penalaran, bukan dokumen. <a href={`#/run/${run.id}/joint`}>Periksa</a></p>}
            {human > 0 && <p className="notice warn">{number(human)} sel dikoreksi manusia, ditandai M. Klik selnya untuk melihat jawaban AI semula dan alasannya.</p>}
            {!data.pairs && <p className="notice warn">Atap belum dinilai. <a href={`#/run/${run.id}/atap`}>Jalankan atap</a></p>}
            <div className="scroll"><Matrix data={data} open={open} pick={(x) => setOpen(open?.key === x.key ? null : x)} /></div>
            <dl className="hoq-key">
              <div><dt>Hubungan</dt><dd>9 kuat · 3 sedang · 1 lemah · 0 tidak ada · N/A belum ada bukti · <b>0*</b> usulan AI, belum diperiksa · <b>P</b> bukti proksi · <b>M</b> penilaian manusia</dd></div>
              <div><dt>Arah</dt><dd>↑ naikkan · ↓ turunkan · ◇ optimum · ? belum diketahui · ⇅ berlawanan antar-CR</dd></div>
              <div><dt>Atap</dt><dd>+ ikut naik · − turun · 0 tidak terkait · ? belum diketahui · <b>S</b> sinergi · <b>T</b> trade-off</dd></div>
            </dl>
            <div aria-live="polite">{open && <Detail key={open.key} open={open} data={data} close={() => setOpen(null)} />}</div>
          </section>
          <p className="note">Hasil eksploratif dari AI dan belum divalidasi pakar. Kode memastikan kutipannya ada di dokumen, bukan bahwa penilaiannya tepat.</p>
        </>
      )}
    </>
  );
}

const LEFT = 250, OPP = 64, W = 132, H = 58, HEAD = 122, FOOT = 38, STEP = 40;

/** Pecah teks menjadi beberapa baris untuk SVG. */
function wrap(text, width, most) {
  const lines = [];
  for (const word of text.split(/\s+/)) {
    if (lines.length && (lines.at(-1) + " " + word).length <= width) lines[lines.length - 1] += " " + word;
    else lines.push(word);
  }
  return lines.length > most ? [...lines.slice(0, most - 1), lines[most - 1] + "…"] : lines;
}
const Lines = ({ lines, x, y, gap = 15, ...rest }) => <text x={x} y={y} {...rest}>{lines.map((l, i) => <tspan key={i} x={x} dy={i ? gap : 0}>{l}</tspan>)}</text>;

function Matrix({ data, open, pick }) {
  const { cr, ec, cells, directions, pairs, priority } = data;
  const peak = pairs?.length ? STEP * ec.length + 6 : 0;
  const width = LEFT + OPP + W * ec.length;
  const top = peak + HEAD;
  const height = top + H * cr.length + FOOT * 4;
  const left = (j) => LEFT + OPP + W * j;
  const at = Object.fromEntries(ec.map((e, j) => [e.ec_id, j]));
  const arrow = Object.fromEntries(directions.map((d) => [d.ec_id, d.direction]));
  const cell = Object.fromEntries(cells.map((c) => [c.cr_id + c.ec_id, c]));
  const row = Object.fromEntries(priority.rows.map((r) => [r.ec_id, r]));
  const button = (key, label, value) => ({
    role: "button", tabIndex: 0, "aria-label": label, "aria-pressed": open?.key === key, className: open?.key === key ? "hot on" : "hot", onClick: () => pick({ key, ...value }),
    onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick({ key, ...value }); } },
  });
  const foot = [
    ["Prioritas teknis", (r) => (r.absolute == null ? "–" : r.rankable ? number(r.absolute, 2) : `(${number(r.absolute, 2)})`), "strong"],
    ["Persentase", (r) => percent(r.relative, 1), "strong"],
    ["Peringkat", (r) => r.rank ?? "–", "strong"],
    ["Coverage berbobot Opportunity", (r) => percent(r.coverage), ""],
  ];
  return (
    <svg className="house" viewBox={`0 0 ${width} ${height}`} style={{ width: Math.max(width, 560), maxWidth: width < 900 ? "none" : undefined }} role="group" aria-label="House of Quality">
      {(pairs ?? []).map((p) => {
        const [i, j] = [at[p.ec_a], at[p.ec_b]].sort((a, b) => a - b);
        const x = (left(i) + left(j) + W) / 2, y = peak - STEP * (j - i);
        const mark = { synergy: "S", trade_off: "T" }[p.design_interaction];
        return (
          <g key={p.ec_a + p.ec_b} {...button(p.ec_a + p.ec_b, `${p.ec_a} dan ${p.ec_b}: ${p.technical_correlation}, ${INTERACTION[p.design_interaction]}`, { pair: p })}>
            <polygon className={"roof " + p.design_interaction} points={`${x - W / 2 + 2},${y} ${x},${y - STEP + 2} ${x + W / 2 - 2},${y} ${x},${y + STEP - 2}`} />
            <text className={"sign " + p.design_interaction} x={x} y={y + (mark ? 1 : 6)}>{p.technical_correlation.replace("-", "−")}</text>
            {mark && <text className={"mark " + p.design_interaction} x={x} y={y + 18}>{mark}</text>}
          </g>
        );
      })}
      <rect className="hoq-head" x={0} y={peak} width={width} height={HEAD} />
      <text className="strong start" x={12} y={top - 16}>Customer requirement</text>
      <text className="strong" x={LEFT + OPP / 2} y={top - 16}>Opp.</text>
      {ec.map((e, j) => (
        <g key={e.ec_id} {...button(e.ec_id, `${e.ec_name}, arah ${DIRECTION[arrow[e.ec_id]]}`, { ec: e })}>
          <rect className="hit" x={left(j)} y={peak} width={W} height={HEAD} />
          <text className="code" x={left(j) + W / 2} y={peak + 22}>{e.ec_id} {arrow[e.ec_id] === "conflict" ? "⇅" : arrow[e.ec_id]}</text>
          <Lines className="ec-name" lines={wrap(e.ec_name, 17, 4)} x={left(j) + W / 2} y={peak + 43} />
          <text className="unit" x={left(j) + W / 2} y={top - 10}>{wrap(e.unit, 20, 1)[0]}</text>
        </g>
      ))}
      {cr.map((c, i) => {
        const y = top + H * i;
        const lines = wrap(c.cr_label, 30, 2);
        return (
          <g key={c.cr_id}>
            <line className="rule" x1={0} x2={width} y1={y} y2={y} />
            <text className="unit start" x={12} y={y + (lines.length > 1 ? 16 : 23)}>{c.cr_id}</text>
            <Lines className="strong start" lines={lines} x={12} y={y + (lines.length > 1 ? 32 : 40)} />
            <text x={LEFT + OPP / 2} y={y + H / 2 + 5}>{number(c.opportunity_score, 2)}</text>
            {ec.map((e, j) => {
              const v = cell[c.cr_id + e.ec_id];
              return (
                <g key={e.ec_id} {...button(c.cr_id + e.ec_id, `${c.cr_label} dan ${e.ec_name}: ${v.score}`, { cell: v })}>
                  <rect className={"cell s" + v.score.replace("/", "")} x={left(j) + 4} y={y + 5} width={W - 8} height={H - 10} rx={5} />
                  <text className="score" x={left(j) + W / 2} y={y + H / 2 + 6}>{v.zero === "proposed" ? "0*" : v.score}</text>
                  {(v.human || v.zero === "confirmed") && <text className="by-human" x={left(j) + 15} y={y + 20}>M</text>}
                  {isProxy(v) && <text className="proxy" x={left(j) + W - 15} y={y + 20}>P</text>}
                </g>
              );
            })}
          </g>
        );
      })}
      {foot.map(([label, value, kind], k) => {
        const y = top + H * cr.length + FOOT * k;
        return (
          <g key={label}>
            <line className="rule" x1={0} x2={width} y1={y} y2={y} />
            <text className="strong start" x={12} y={y + 24}>{label}</text>
            {ec.map((e, j) => <text key={e.ec_id} className={kind && row[e.ec_id].rankable ? "strong green" : ""} x={left(j) + W / 2} y={y + 24}>{value(row[e.ec_id])}</text>)}
          </g>
        );
      })}
    </svg>
  );
}

/** Mekanisme yang dipertimbangkan AI pada sel tanpa bukti dokumen. */
export const Proposal = ({ value }) => (
  <dl className="proposal">
    <div><dt>Mekanisme langsung</dt><dd>{value.direct_path}</dd></div>
    <div><dt>Tidak langsung</dt><dd>{value.indirect_path}</dd></div>
    <div><dt>Kesimpulan</dt><dd>{value.reason}</dd></div>
  </dl>
);

function Detail({ open, data, close }) {
  const cr = Object.fromEntries(data.cr.map((c) => [c.cr_id, c.cr_label]));
  const ec = Object.fromEntries(data.ec.map((e) => [e.ec_id, e]));
  const head = (title) => <div className="row spread"><h3>{title}</h3><button className="small-button" onClick={close}>Tutup</button></div>;
  if (open.cell) {
    const c = open.cell;
    return (
      <div className="hoq-detail">
        {head(`${cr[c.cr_id]} × ${ec[c.ec_id].ec_name}`)}
        <p><b>{c.score}</b> · {c.source === "reasoning" ? "Tidak ada mekanisme, menurut penalaran AI" : c.source === "human" && c.score === "0" ? "Tidak ada hubungan, menurut penilaian manusia" : STRENGTH[c.score]}{c.direction && <> · Arah <b>{c.direction}</b> {DIRECTION[c.direction].toLowerCase()}</>}</p>
        {Object.entries(c.human ?? {}).map(([k, h]) => <p key={k} className="fix-note"><strong>{k === "score" ? "Skor" : "Arah"} dari {h.by.role}{h.by.info && ` (${h.by.info})`}</strong>, semula {h.before}. {h.why}</p>)}
        {c.zero && <p className="fix-note">{c.zero === "confirmed" ? "Usulan 0 ini sudah disahkan manusia." : "Usulan 0 ini belum diperiksa manusia."}</p>}
        {c.flags.map((f) => <p key={f} className="notice warn">{f[0].toUpperCase() + f.slice(1)}.</p>)}
        {c.mechanism && <p>Mekanisme: {c.mechanism}</p>}
        {c.proposal && <Proposal value={c.proposal} />}
        <p>Alasan skor dari AI: {c.relationship_rationale}</p>
        {c.score_llm !== c.score && c.relationship_issues.length > 0 && <p className="notice warn">AI memberi {c.score_llm}, tetapi kode menolaknya: {c.relationship_issues.join(", ")}.</p>}
        {c.relationship_evidence && <ul className="evidence"><Quote e={{ ...c.relationship_evidence, evidence_type: c.evidence_type }} data={data} note="bukti skor" /></ul>}
        {c.direction && <p>Alasan arah dari AI: {c.direction_rationale}{c.range_condition && ` Rentang atau kondisi: ${c.range_condition}`}</p>}
        {c.direction_issues.length > 0 && c.direction_llm !== "?" && <p className="notice warn">AI memberi arah {c.direction_llm}, tetapi kode menolaknya: {c.direction_issues.join(", ")}.</p>}
        {c.direction_evidence && <ul className="evidence"><Quote e={c.direction_evidence} data={data} note="bukti arah" /></ul>}
      </div>
    );
  }
  if (open.pair) {
    const p = open.pair;
    return (
      <div className="hoq-detail">
        {head(`${ec[p.ec_a].ec_name} ↔ ${ec[p.ec_b].ec_name}`)}
        <p>Korelasi teknis <b>{p.technical_correlation.replace("-", "−")}</b> · {INTERACTION[p.design_interaction]} <span className="muted">(dihitung kode: {p.interaction_basis})</span></p>
        {p.human && <p className="fix-note"><strong>Korelasi dari {p.human.by.role}{p.human.by.info && ` (${p.human.by.info})`}</strong>, semula {p.human.before.replace("-", "−")}. {p.human.why}</p>}
        <p>Alasan AI: {p.rationale}{p.condition && ` Kondisi: ${p.condition}`}</p>
        {p.issues.length > 0 && <p className="notice warn">AI memberi {p.technical_correlation_llm}, tetapi kode menolaknya: {p.issues.join(", ")}.</p>}
        {p.evidence && <ul className="evidence"><Quote e={p.evidence} data={data} /></ul>}
      </div>
    );
  }
  const e = open.ec;
  const d = data.directions.find((x) => x.ec_id === e.ec_id);
  return (
    <div className="hoq-detail">
      {head(`${e.ec_id} · ${e.ec_name}`)}
      <p>{e.ec_definition} Satuan: {e.unit}.</p>
      <p>Arah perbaikan: <b>{DIRECTION[d.direction]}</b>{Object.keys(d.by_cr).length > 0 && ` (${Object.entries(d.by_cr).map(([id, v]) => `${cr[id]}: ${v}`).join("; ")})`}</p>
    </div>
  );
}

export function Ranking({ data }) {
  const names = Object.fromEntries(data.ec.map((e) => [e.ec_id, e.ec_name]));
  const cr = Object.fromEntries(data.cr.map((c) => [c.cr_id, c.cr_label]));
  const ranked = data.priority.rows.filter((r) => r.rank != null);
  const open = data.priority.rows.filter((r) => !r.rankable);
  const peak = Math.max(...ranked.map((r) => r.relative), 0.0001);
  return (
    <section className="card">
      <h2>Peringkat prioritas teknis{data.unreviewed_zero > 0 && " (sementara)"}</h2>
      <p className="muted">Jumlah Opportunity × skor hubungan. Hanya EC yang semua selnya diketahui yang diperingkat.</p>
      {data.priority.note && <p className="notice warn">{data.priority.note}</p>}
      {ranked.length > 0 && <ol className="ranking">{ranked.map((r) => <li key={r.ec_id}><span>{r.rank}. {names[r.ec_id]}</span><i><b style={{ width: `${(100 * r.relative) / peak}%` }} /></i><strong>{percent(r.relative, 1)}</strong></li>)}</ol>}
      {open.length > 0 && (
        <>
          <h3 className="apart">Belum dapat diperingkat</h3>
          <ul className="crs">
            {open.map((r) => <li key={r.ec_id}><b>{names[r.ec_id]}</b><span className="muted">{r.absolute == null ? "Semua hubungannya N/A" : `Nilai sementara ${number(r.absolute, 2)} dari ${percent(r.coverage)} bobot`} · belum diketahui: {r.missing_cr_ids.map((id) => cr[id]).join("; ")}</span></li>)}
          </ul>
        </>
      )}
    </section>
  );
}

/* ---------- evaluasi ---------- */

const PARTS = { ec: ["ec", "grup"], mapping: ["skor", "nol", "arah"], roof: ["atap"] };
const PART_TITLE = { ec: "Evaluasi EC", mapping: "Evaluasi mapping", roof: "Evaluasi roof" };
const WHERE = { ec: "ekstraksi_ec", grup: "konsolidasi_ec", skor: "joint", nol: "joint", arah: "joint", atap: "korelasi" };

/** Ringkasan pemeriksaan satu bagian besar: EC atau HoQ. Penilaiannya sendiri dilakukan di halaman tahapnya. */
function Summary({ run, part }) {
  const { ec, base, query, data: house, error, chooser } = useHouse(run);
  const path = base?.replace("/hoq/ec-", "/evaluation/ec-");
  const { data, error: failed } = useData(house?.ec.length ? path + query : null);
  const sections = data ? PARTS[part].map((k) => [k, data.sections[k]]).filter(([, s]) => s.total) : [];
  const labels = sections.map(([, s]) => s.label);
  const marked = sections.some(([, s]) => s.ok + s.no + s.hm + s.carried > 0);
  const reasons = data?.reasons.filter((r) => labels.includes(r.section)) ?? [];
  const link = (k) => `#/run/${run.id}/${WHERE[k]}`;
  return (
    <>
      <PageHead label={part.toUpperCase()} title={PART_TITLE[part]} intro="Ringkasan saja. Penilaiannya dilakukan langsung di halaman setiap tahap.">
        {chooser}
        {data?.any && <a className="button primary" download href={fileUrl(`${path}/excel${query}`)}>↓ Excel evaluasi</a>}
      </PageHead>
      <Alert>{error || failed}</Alert>
      {ec.none}
      {house && !house.ec.length && <NoEc run={run} />}
      {data && !sections.length && <section className="card"><p className="muted">Belum ada hasil untuk dievaluasi.</p></section>}
      {sections.length > 0 && !marked && <p className="notice">Belum ada yang diperiksa. Mulai dari <a href={link(sections[0][0])}>{sections[0][1].label}</a>.</p>}
      {marked && (
        <>
          <p className="notice warn"><strong>Persetujuan, bukan akurasi.</strong> Penilai melihat jawaban AI sebelum menilai. Yang dinilai: {Object.entries(data.roles).map(([r, n]) => `${r} ${number(n)} item`).join(", ") || "belum ada"}.</p>
          <dl className="tiles five">
            {sections.map(([key, s]) => <div key={key}><dt>{s.label}</dt><dd>{share(s.agreement.value)}</dd><small>{number(s.agreement.k)} dari {number(s.agreement.n)} disetujui; {range(s.agreement.range)}</small></div>)}
          </dl>
          <section className="card">
            <h2>Persetujuan di setiap bagian</h2>
            <p className="muted small">Persen di sini termasuk Tinjau ulang, jadi bisa lebih kecil daripada kotak di atas.</p>
            {sections.map(([key, s]) => <div key={key}><StageBar label={s.label} stage={s} />{key === "ec" && <p className="muted small">{number(data.finished)} dari {number(s.total)} EC selesai diperiksa.</p>}{s.ok + s.no + s.hm === 0 && <p className="muted small">Belum ditandai. <a href={link(key)}>Periksa</a></p>}{s.carried > 0 && <p className="muted small">{number(s.carried)} tanda terbawa dari pemeriksaan sebelumnya dan tidak dihitung lagi.</p>}</div>)}
            <p className="key">{VERDICTS.map(([v, label]) => <span key={v}><i className={v} />{label}</span>)}</p>
          </section>
          <div className={part === "mapping" ? "split" : ""}>
            {part === "mapping" && <section className="card">
              <h2>Skor menurut dokumen: AI dan manusia</h2>
              <p className="muted small">Baris = skor AI, kolom = skor manusia. Hijau berarti sama.</p>
              <div className="scroll">
                <table className="matrix dense">
                  <thead><tr><th>AI \ Manusia</th>{data.scores.map((l) => <th key={l}>{l}</th>)}</tr></thead>
                  <tbody>{data.matrix.map((row, i) => <tr key={i}><th>{data.scores[i]}</th>{row.map((n, j) => <td key={j} className={n ? (i === j ? "same" : "differ") : ""}>{n || "·"}</td>)}</tr>)}</tbody>
                </table>
              </div>
            </section>}
            <section className="card">
              <h2>Alasan tidak setuju</h2>
              {reasons.length === 0 && <p className="muted">Belum ada koreksi.</p>}
              <ul className="counts">{reasons.map((e) => <li key={e.section + e.label}><span className="row spread"><span>{e.section}: {e.label}</span><strong>{number(e.n)}</strong></span><i style={{ width: `${(100 * e.n) / reasons[0].n}%` }} /></li>)}</ul>
              {part === "ec" && data.added.length > 0 && <p className="muted">{number(data.added.length)} EC ditambahkan manusia: {data.added.map((x) => x.ec_name).join(", ")}.</p>}
            </section>
          </div>
        </>
      )}
    </>
  );
}

export const EcEvaluation = ({ run }) => <Summary run={run} part="ec" />;
export const MapEvaluation = ({ run }) => <Summary run={run} part="mapping" />;
export const RoofEvaluation = ({ run }) => <Summary run={run} part="roof" />;
