import { DEMO, fileUrl } from "./api.js";
import { number } from "./format.js";
import { Alert, PageHead, useData } from "./ui.jsx";

const STAGES = [["ekstraksi", "Ekstraksi"], ["polaritas", "Polaritas"], ["konsolidasi", "Konsolidasi"]];
export const VERDICTS = [["ok", "Setuju"], ["no", "Tidak setuju"], ["hm", "Tinjau ulang"]];
const LEVELS = ["-1", "-0,5", "0", "0,5", "1", "tidak dinilai"];
export const percent = (v, digits = 0) => (v == null ? "–" : `${number(100 * v, digits)}%`);
export const range = (r) => (r ? `rentang 95%: ${number(100 * r[0], 0)}–${number(100 * r[1], 0)}%` : "belum ada yang diputuskan");

export default function Evaluation({ run }) {
  const done = run.status === "done";
  const { data, error } = useData(done ? `/runs/${run.id}/evaluation` : null, run.status);
  const file = (path) => fileUrl(`/runs/${run.id}/${path}`);
  const link = (page) => `#/run/${run.id}/${page}`;
  const images = (name) => <span className="row"><a className="button small" download href={file(`figure/${name}.png`)}>↓ PNG</a><a className="button small" download href={file(`figure/${name}.svg`)}>↓ SVG</a></span>;
  return (
    <>
      <PageHead label="EVALUASI" title="Evaluasi hasil AI" intro="Ringkasan penilaian peneliti atas ekstraksi, polaritas, dan konsolidasi.">
        {data?.any && <a className="button primary" download href={file("evaluation-excel")}>↓ Excel evaluasi</a>}
      </PageHead>
      <Alert>{error}</Alert>
      {!done && <p className="notice warn">Evaluasi tersedia setelah run selesai.</p>}
      {done && !data && !error && <p className="muted">Memuat...</p>}
      {run.parent && <p className="notice warn">Ini versi terkoreksi, jadi hanya penilaian baru yang dihitung. {!DEMO && <>Evaluasi hasil asli AI ada di <a href={`#/run/${run.parent}/evaluasi`}>run asal</a>.</>}</p>}
      {data && !data.any && <p className="notice">Belum ada yang diperiksa. {!DEMO && <>Mulai dari <a href={link("ekstraksi")}>Ekstraksi CR</a>.</>}</p>}
      {data?.any && (
        <>
          <p className="notice warn"><strong>Persetujuan, bukan akurasi.</strong> Penilainya satu peneliti yang melihat jawaban AI. Rentang 95% menganggap setiap item independen, padahal CR dari ulasan yang sama saling terkait.</p>
          <dl className="tiles">
            {STAGES.map(([key, label]) => {
              const { agreement } = data.stages[key];
              return <div key={key}><dt>{label} disetujui</dt><dd>{percent(agreement.value)}</dd><small>{number(agreement.k)} dari {number(agreement.n)}; {range(agreement.range)}</small></div>;
            })}
            <div className="accent"><dt>Kebutuhan ditemukan AI</dt><dd>{percent(data.coverage.value)}</dd><small>{data.coverage.n ? `${number(data.coverage.k)} dari ${number(data.coverage.n)}; ${range(data.coverage.range)}. ` : ""}Dari {number(data.coverage.reviews)} ulasan yang selesai diperiksa</small></div>
          </dl>
          <section className="card">
            <div className="row spread"><h2>Persetujuan di setiap tahap</h2>{images("eval_persetujuan")}</div>
            <p className="muted small">Persen di sini termasuk Tinjau ulang, jadi bisa lebih kecil daripada kotak di atas yang hanya menghitung Setuju dan Tidak setuju.</p>
            {STAGES.map(([key, label]) => <StageBar key={key} label={label} stage={data.stages[key]} />)}
            <p className="key">{VERDICTS.map(([v, label]) => <span key={v}><i className={v} />{label}</span>)}</p>
          </section>
          <div className="split">
            <section className="card">
              <div className="row spread"><h2>Skor polaritas AI dan peneliti</h2>{images("eval_polaritas")}</div>
              <p className="muted small">Baris = skor AI, kolom = skor peneliti. Hijau berarti sama.</p>
              <Matrix rows={data.matrix} />
            </section>
            <section className="card">
              <div className="row spread"><h2>Jenis koreksi</h2>{images("eval_kesalahan")}</div>
              {data.errors.length === 0 && <p className="muted">Belum ada koreksi.</p>}
              <ul className="counts">
                {data.errors.map((e) => <li key={e.key}><span className="row spread"><span>{STAGES.find(([k]) => k === e.stage)[1]}: {e.label.toLowerCase().replace(/\bcr\b/, "CR")}</span><strong>{number(e.n)}</strong></span><i style={{ width: `${(100 * e.n) / data.errors[0].n}%` }} /></li>)}
              </ul>
              <p className="muted small">Satu item dapat memiliki lebih dari satu jenis koreksi.</p>
            </section>
          </div>
        </>
      )}
    </>
  );
}

export function StageBar({ label, stage }) {
  const n = stage.ok + stage.no + stage.hm;
  return (
    <div className="stage-bar">
      <p><strong>{label}</strong> <span className="muted small">{number(n)} dari {number(stage.total)} ditandai</span></p>
      <div className="stack">
        {VERDICTS.filter(([v]) => stage[v] > 0).map(([v, name]) => {
          const share = stage[v] / n;
          return <span key={v} className={v} style={{ flex: `${stage[v]} 1 0` }} title={`${name}: ${stage[v]}`}>{share >= 0.06 && percent(share)}</span>;
        })}
      </div>
    </div>
  );
}

function Matrix({ rows }) {
  return (
    <div className="scroll">
      <table className="matrix dense">
        <thead><tr><th>AI \ Peneliti</th>{LEVELS.map((l) => <th key={l}>{l}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={i}><th>{LEVELS[i]}</th>{row.map((n, j) => <td key={j} className={n ? (i === j ? "same" : "differ") : ""}>{n || "·"}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
