import { useState } from "react";
import { fileUrl } from "./api.js";
import { number } from "./format.js";
import { Alert, PageHead, useData } from "./ui.jsx";

const STAGES = { ekstraksi: "Ekstraksi CR", polaritas: "Polaritas", relasi: "Relasi antar-CR", wakil: "Rumusan wakil" };
const SLOT = /(\{(?:nama_produk|blok_ulasan|blok_cr|daftar_pasangan|daftar_kelompok|cr|ec|ec_a|ec_b|chunks|pairs|groups)\})/;
const HEADING = /^(?:#+ )?[A-Z][A-Z ()-]{3,}$/;

const settings = (params) => Object.entries(params).map(([k, v]) => (k === "reasoning" ? `reasoning ${v.enabled ? "aktif" : "mati"}` : `${k} ${v}`)).join(", ") || "bawaan penyedia";

export default function Prompts({ run }) {
  const { data, error } = useData(`/runs/${run.id}/prompts`, `${run.status} ${run.step}`);
  return (
    <>
      <PageHead label="PROMPT" title="Prompt yang dikirim ke AI" intro="Hanya untuk dibaca. Prompt yang sama dipakai di setiap run, supaya hasilnya dapat dibandingkan.">
        <a className="button" download href={fileUrl(`/runs/${run.id}/prompts-text`)}>↓ Unduh semua prompt</a>
      </PageHead>
      <Alert>{error}</Alert>
      {!data && !error && <p className="muted">Memuat...</p>}
      {data && <Stages data={data} names={STAGES} />}
    </>
  );
}

/** Prompt per tahap: template dan yang terisi. Dipakai juga oleh halaman Prompt EC. */
export function Stages({ data, names }) {
  const [stage, setStage] = useState(data.stages[0].stage);
  const [template, setTemplate] = useState(false);
  const [at, setAt] = useState(0);
  const x = data.stages.find((s) => s.stage === stage);
  const blank = template || !x.items.length;
  return (
    <>
      <div className="tabs stage-tabs" role="group" aria-label="Tahap">
        {data.stages.map((s) => <button key={s.stage} aria-pressed={s.stage === stage} onClick={() => { setStage(s.stage); setAt(0); }}>{names[s.stage]}</button>)}
      </div>
      <section className="card">
        <dl className="facts prompt-facts">
          <div><dt>Model</dt><dd>{x.model}</dd></div>
          <div><dt>Setelan</dt><dd>{settings(x.params)}</dd></div>
          <div><dt>Panggilan di run ini</dt><dd>{number(x.calls)}</dd></div>
          <div><dt>Kode versi prompt</dt><dd>{x.version}</dd></div>
        </dl>
        {!x.same_version && <p className="notice warn">Run ini memakai versi prompt lain. Template di bawah adalah versi aplikasi saat ini, bukan yang dikirim di run ini.</p>}
        <div className="row spread">
          <div className="tabs" role="group" aria-label="Isi prompt">
            <button aria-pressed={!blank} disabled={!x.items.length} onClick={() => setTemplate(false)}>{x.sent === false ? "Yang akan dikirim" : "Yang dikirim"}</button>
            <button aria-pressed={blank} onClick={() => setTemplate(true)}>Template kosong</button>
          </div>
          {!blank && (
            <label className="row">Contoh
              <select value={at} onChange={(e) => setAt(Number(e.target.value))}>{x.items.map((i, n) => <option key={n} value={n}>{i.label}</option>)}</select>
            </label>
          )}
        </div>
        <p className="muted small">
          {blank ? <><span className="slot">{"{hijau}"}</span> = tempat yang diisi aplikasi untuk setiap panggilan</> : <><mark>Kuning</mark> = nama produk yang Anda ketik</>}
          . Latar biru = bagian INPUT; instruksi di luarnya sama untuk setiap panggilan
          {!blank && x.calls > x.items.length && `. Ditampilkan ${number(x.items.length)} contoh pertama dari ${number(x.calls)} panggilan`}
          {!x.items.length && ". Belum ada prompt terisi untuk tahap ini"}.
        </p>
        <Text value={blank ? x.template : x.items[at].text} product={blank ? "" : data.product} />
      </section>
    </>
  );
}

function Text({ value, product }) {
  const lines = value.split("\n");
  const from = lines.indexOf("INPUT"); // instruksi di atasnya selalu sama; bagian ini diisi aplikasi untuk setiap panggilan
  const after = lines.indexOf("FORMAT OUTPUT", from);
  const to = after < 0 ? lines.length : after;
  return (
    <div className="prompt" tabIndex={0}>
      {lines.map((line, i) => {
        let parts = line;
        if (HEADING.test(line)) parts = <b>{line}</b>;
        else if (product) parts = line.split(product).map((x, n) => <span key={n}>{n > 0 && <mark>{product}</mark>}{x}</span>);
        else parts = line.split(SLOT).map((x, n) => (SLOT.test(x) ? <span key={n} className="slot">{x}</span> : x));
        return <span key={i} className={from >= 0 && i >= from && i < to ? "input-part" : undefined}>{parts}{"\n"}</span>;
      })}
    </div>
  );
}
