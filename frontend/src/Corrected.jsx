import { useState } from "react";
import { post } from "./api.js";
import { date, number, STATUS } from "./format.js";
import { remember, useEc } from "./Hoq.jsx";
import { useHouse } from "./House.jsx";
import { Corrected as CreateCr } from "./Review.jsx";
import { Alert, PageHead, useData } from "./ui.jsx";

/* Menu "Run versi terkoreksi" di setiap modul: apa yang dikoreksi, membuat versinya, dan versi yang sudah ada. */

const NONE = "Belum ada koreksi, jadi versi terkoreksi belum diperlukan: hasil yang Anda setujui sama dengan jawaban AI. Versi ini dapat dibuat setelah ada yang ditandai Tidak setuju";

const Versions = ({ list }) => (
  <section className="card">
    <h2>Versi terkoreksi yang sudah ada</h2>
    {list.length === 0 ? <p className="muted">Belum ada.</p> : <ul className="runs">{list.map((v) => <li key={v.id}><a href={v.href} onClick={v.open}><strong>{v.title}</strong><span className="muted">{v.note}</span><span className={"tag " + v.status}>{STATUS[v.status]}</span></a></li>)}</ul>}
  </section>
);

export function CorrectedCr({ run }) {
  const done = run.status === "done";
  const { data, error } = useData(done ? `/runs/${run.id}/review` : null);
  const { data: all } = useData("/runs");
  const origin = run.parent ?? run.id;
  const versions = (all ?? []).filter((r) => r.parent === origin).map((r) => ({ id: r.id, href: `#/run/${r.id}/run`, title: r.id === run.id ? "Yang sedang dibuka" : "Buka versi ini", note: `${date(r.created)} · ${r.id}`, status: r.status }));
  const changes = data ? Object.values(data.marks).filter((m) => m.v === "no" && !m.carried).length + Object.values(data.added).flat().length : 0;
  return (
    <>
      <PageHead label="ANDAL · CR" title="Run versi terkoreksi" intro="Menjalankan ulang hasil CR dengan koreksi Anda. Jawaban AI yang asli tidak pernah ditimpa." />
      <Alert>{error}</Alert>
      {run.parent && <p className="notice warn">Yang sedang dibuka sudah versi terkoreksi dari <a href={`#/run/${run.parent}/evaluasi`}>run {run.parent}</a>. Statusnya ada di <a href={`#/run/${run.id}/run`}>Run ANDAL</a>.</p>}
      {!done && <section className="card"><p className="muted">Run ini belum selesai. Lanjutkan di <a href={`#/run/${run.id}/run`}>Run ANDAL</a>.</p></section>}
      {data && (
        <section className="card">
          <h2>{changes ? `${number(changes)} koreksi siap dipakai` : "Buat versi terkoreksi"}</h2>
          {changes ? <CreateCr run={run} marks={data.marks} added={data.added} /> : <p className="muted">{NONE} di <a href={`#/run/${run.id}/ekstraksi`}>Ekstraksi CR</a>, <a href={`#/run/${run.id}/polaritas`}>Polaritas</a>, atau <a href={`#/run/${run.id}/konsolidasi`}>Konsolidasi</a>.</p>}
          {changes > 0 && <p className="muted small">Tombol ini membuat run baru. Setelah itu Anda diarahkan ke halaman Run ANDAL untuk melihat biayanya dan menekan Mulai run.</p>}
        </section>
      )}
      {all && <Versions list={versions} />}
    </>
  );
}

const KIND = { ec: "EC", grup: "Penggabungan", skor: "Skor menurut dokumen", nol: "Nilai untuk HoQ", arah: "Arah", atap: "Korelasi" };

function describe(key, m, data) {
  const [kind, id] = key.split(":");
  const ec = Object.fromEntries(data.ec.map((e) => [e.ec_id, e.ec_name]));
  const [a, b] = id.split("_");
  const name = kind === "ec" ? data.unique.find((u) => u.unique_id === id).ec_name : kind === "grup" ? ec[id] : `${data.cr.find((c) => c.cr_id === a)?.cr_label ?? ec[a]} ${kind === "atap" ? "↔" : "×"} ${ec[b]}`;
  const change = {
    ec: () => ({ keluarkan: "dikeluarkan", ubah: `menjadi ${m.ec_name} [${m.unit}]` })[m.action], grup: () => [m.out.length > 0 && `${m.out.length} anggota dipisah`, m.into && `digabung ke ${ec[m.into]}`].filter(Boolean).join(", "),
    atap: () => `menjadi ${m.correlation.replace("-", "−")}`, arah: () => `menjadi ${m.direction}`,
  }[kind] ?? (() => `menjadi ${m.score}${m.direction ? ` ${m.direction}` : ""}`);
  return { name, text: `${KIND[kind]} ${change()}. ${data.reasons[kind][m.reason] ?? ""}${m.why ? `. ${m.why}` : ""}` };
}

/** Daftar koreksi pada run yang dipakai sekarang, dan tombol untuk menjadikannya versi baru. */
function Create({ analysis, runId, review, after, onCreated }) {
  const base = `/hoq/analysis/${analysis}/review/${runId}`;
  const { data, error } = useData(base);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState("");
  const marks = Object.entries(data?.marks ?? {}).filter(([, m]) => m.v === "no");
  const n = marks.length + (data?.added.length ?? 0);
  const create = async () => {
    setBusy(true);
    setFailed("");
    try {
      onCreated((await post(`${base}/corrected`)).module_run_id);
    } catch (e) {
      setFailed(e.message);
    }
    setBusy(false);
  };
  return (
    <>
      <Alert>{error || failed}</Alert>
      {data && (
        <section className="card">
          <h2>{n ? `${number(n)} koreksi siap dipakai` : "Buat versi terkoreksi"}</h2>
          {n === 0 ? <p className="muted">{NONE} di {review.map(([href, label], i) => <span key={href}>{i > 0 && " atau "}<a href={href}>{label}</a></span>)}.</p> : (
            <>
              <ul className="crs">
                {marks.map(([k, m]) => { const x = describe(k, m, data); return <li key={k}><b>{x.name}</b><span className="muted">{x.text}</span></li>; })}
                {data.added.map((x, i) => <li key={i}><b>{x.ec_name}</b><span className="muted">EC ditambahkan. {x.why}</span></li>)}
              </ul>
              <p className="note">{after}</p>
              <button className="primary" disabled={busy} onClick={create}>Buat dan pakai versi terkoreksi</button>
            </>
          )}
        </section>
      )}
    </>
  );
}

const INTRO = "Memakai koreksi Anda sebagai versi baru. Jawaban AI yang asli tidak pernah ditimpa.";

export function CorrectedEc({ run }) {
  const { hoq, current, chooser, error, none } = useEc(run);
  const versions = (hoq.state?.analyses ?? []).flatMap((a) => a.runs).filter((m) => m.module === "ec" && m.parent).sort((a, b) => b.order - a.order)
    .map((m) => ({ id: m.module_run_id, href: `#/run/${run.id}/master`, open: () => remember(run.id, m.module_run_id), title: `${number(m.counts.master_ec)} Master EC`, note: `${date(m.created)} · ${number(m.correction.changes)} koreksi`, status: m.status }));
  return (
    <>
      <PageHead label="EC" title="Run versi terkoreksi" intro={INTRO}>{chooser}</PageHead>
      <Alert>{error}</Alert>
      {none}
      {current?.counts.master_ec > 0 && (
        <Create key={current.module_run_id} analysis={current.analysis_id} runId={current.module_run_id} review={[[`#/run/${run.id}/ekstraksi_ec`, "Ekstraksi EC"], [`#/run/${run.id}/konsolidasi_ec`, "Konsolidasi EC"]]}
          after="Master EC baru dibuat tanpa AI. Setelah itu mapping dan atap perlu dijalankan lagi; pasangan yang EC-nya tidak berubah memakai jawaban lama tanpa biaya."
          onCreated={(id) => { remember(run.id, id); location.hash = `/run/${run.id}/mapping`; }} />
      )}
      {current && <Versions list={versions} />}
    </>
  );
}

const MODULE = {
  mapping: { tab: "Mapping CR–EC", start: "mapping", review: [["matriks", "Relationship matrix"], ["arah", "Direction of improvement"]], after: "Dihitung kode, tanpa AI dan tanpa biaya. Prioritas teknis, sinergi, dan trade-off ikut dihitung ulang." },
  roof: { tab: "Atap", start: "atap", review: [["korelasi", "Technical correlation"]], after: "Dihitung kode, tanpa AI dan tanpa biaya. Sinergi dan trade-off ikut dihitung ulang." },
};

export function CorrectedHoq({ run }) {
  const house = useHouse(run);
  const [module, setModule] = useState("mapping");
  const { data } = house;
  const m = MODULE[module];
  const id = data?.[module + "_run"];
  const versions = (data?.steps[module]?.runs ?? []).filter((v) => v.parent && v.output_version === "terkoreksi")
    .map((v) => ({ id: v.module_run_id, href: `#/run/${run.id}/hoq`, open: () => module === "mapping" && house.choose(v.module_run_id), title: id === v.module_run_id ? "Yang sedang dipakai" : "Versi sebelumnya", note: `${date(v.created)} · ${number(v.correction.changes)} koreksi`, status: v.status }));
  return (
    <>
      <PageHead label="HOQ" title="Run versi terkoreksi" intro={INTRO}>{house.chooser}</PageHead>
      <Alert>{house.error}</Alert>
      <div className="tabs stage-tabs" role="group" aria-label="Bagian">{Object.entries(MODULE).map(([k, x]) => <button key={k} aria-pressed={k === module} onClick={() => setModule(k)}>{x.tab}</button>)}</div>
      {house.ec.none}
      {data && !id && <section className="card"><p className="muted">Belum ada hasil untuk dikoreksi. <a href={`#/run/${run.id}/${m.start}`}>Jalankan dulu</a></p></section>}
      {id && data.ec.length > 0 && <Create key={id} analysis={data.analysis.analysis_id} runId={id} review={m.review.map(([page, label]) => [`#/run/${run.id}/${page}`, label])} after={m.after} onCreated={() => { house.showNewest(); location.hash = `/run/${run.id}/hoq`; }} />}
      {id && <Versions list={versions} />}
    </>
  );
}
