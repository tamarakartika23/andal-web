import { fileUrl } from "./api.js";
import { useState } from "react";
import { number, REGION } from "./format.js";

const L = 52, R = 16, T = 24, B = 48;
const TICKS = [0, 0.2, 0.4, 0.6, 0.8, 1];

/** Importance (datar) dan satisfaction (tegak), sama dengan peta riset: underserved ada di kanan bawah. Garis batas diambil dari laporan perhitungan, bukan dihitung ulang di sini. */
function PriorityMap({ rows, report, view, wide }) {
  const [active, setActive] = useState(null);
  const [W, H] = wide ? [1100, 380] : [640, 460];
  const x = (i) => L + i * (W - L - R);
  const y = (s) => H - B - s * (H - T - B);
  const path = (points) => points.map(([i, s]) => `${x(i)},${y(s)}`).join(" ");
  const valid = rows.filter((r) => r.importance != null && r.satisfaction != null);
  if (!valid.length) return <p className="muted">Importance atau satisfaction belum dapat dihitung untuk run ini.</p>;

  // CR dengan koordinat yang sama digambar sebagai satu titik berangka
  const groups = new Map();
  for (const r of valid) {
    const key = `${r.satisfaction.toFixed(4)} ${r.importance.toFixed(4)}`;
    groups.set(key, [...(groups.get(key) ?? []), r]);
  }
  const points = [...groups].map(([key, list]) => ({ key, list, s: list[0].satisfaction, i: list[0].importance, selected: list.some((r) => r.selected) }));
  const shown = points.find((p) => p.key === active);
  const { batas_a_wilayah_jeong: a, batas_b_wilayah_jeong: b, garis_importance_ipa_kano: ib, garis_satisfaction_ipa_kano: sb } = report;
  const missing = rows.length - valid.length;
  const both = view === "both";

  return (
    <>
      <svg className="map" viewBox={`0 0 ${W} ${H}`} role="group" aria-label={{ kano: "Peta IPA-Kano", opportunity: "Peta opportunity", both: "Peta gabungan opportunity dan IPA-Kano" }[view]}>
        {TICKS.map((t) => (
          <g key={t}>
            <line className="grid" x1={x(t)} x2={x(t)} y1={y(0)} y2={y(1)} />
            <line className="grid" x1={x(0)} x2={x(1)} y1={y(t)} y2={y(t)} />
            <text x={x(t)} y={y(0) + 24} textAnchor="middle">{number(t, 1)}</text>
            <text x={x(0) - 14} y={y(t) + 4} textAnchor="end">{number(t, 1)}</text>
          </g>
        ))}
        <text x={x(0.5)} y={H - 4} textAnchor="middle">Importance (I)</text>
        <text transform={`translate(12 ${y(0.5)}) rotate(-90)`} textAnchor="middle">Satisfaction (S)</text>
        {view !== "kano" && a != null && b != null && (
          <>
            <polygon className="under" points={path([[a, 0], [1, 0], [1, 1]])} />
            <line className="edge red" x1={x(a)} y1={y(0)} x2={x(1)} y2={y(1)} />
            <line className="edge" x1={x(0)} y1={y(b)} x2={x(1)} y2={y(1)} />
            <text className="zone red" x={x(0.97)} y={y(both ? 0.13 : 0.05)} textAnchor="end">Underserved</text>
            <text className="zone" x={x(0.04)} y={y(both ? 0.86 : 0.94)}>Overserved</text>
          </>
        )}
        {view !== "opportunity" && ib != null && sb != null && (
          <g className={both ? "kano" : ""}>
            <line className="edge" x1={x(0)} x2={x(1)} y1={y(sb)} y2={y(sb)} />
            <line className="edge" x1={x(ib)} x2={x(ib)} y1={y(0)} y2={y(1)} />
            <text className="zone" x={x(0.97)} y={y(0.05)} textAnchor="end">One-dimensional</text>
            <text className="zone" x={x(0.97)} y={y(0.94)} textAnchor="end">Must-be</text>
            <text className="zone" x={x(0.04)} y={y(0.05)}>Indifferent</text>
            <text className="zone" x={x(0.04)} y={y(0.94)}>Attractive</text>
          </g>
        )}
        {points.map((p) => {
          const names = p.list.map((r) => `${r.id} ${r.cr}`).join("; ");
          const pick = () => setActive(active === p.key ? null : p.key);
          return (
            <g key={p.key} className={"point" + (p.selected ? " selected" : "") + (active === p.key ? " active" : "")} role="button" tabIndex={0} aria-pressed={active === p.key} aria-label={names}
              onClick={pick} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } }}>
              <title>{names}</title>
              <circle className="hit" cx={x(p.i)} cy={y(p.s)} r={18} />
              <circle cx={x(p.i)} cy={y(p.s)} r={p.list.length > 1 ? 10 : 7} />
              {p.list.length > 1 && <text className="count" x={x(p.i)} y={y(p.s) + 4} textAnchor="middle">{p.list.length}</text>}
              {p.selected && <text className="name" x={x(p.i) + (p.i > 0.8 ? -14 : 14)} y={y(p.s) - 10} textAnchor={p.i > 0.8 ? "end" : "start"}>{p.list.filter((r) => r.selected).map((r) => r.id).join(", ")}</text>}
            </g>
          );
        })}
      </svg>
      <p className="legend"><span className="dot red" />Underserved / kandidat HoQ <span className="dot" />CR lainnya{both && <><span className="blue-line" />Garis IPA-Kano</>}</p>
      <div className="picked" aria-live="polite">
        {shown ? (
          <>
            <p className="muted">I = {number(shown.i, 2)}, S = {number(shown.s, 2)}</p>
            <ul>{shown.list.map((r) => <li key={r.id}><b>{r.id}</b> {r.cr} <span className="muted">({{ kano: r.kano, opportunity: REGION[r.region], both: `${REGION[r.region]}, ${r.kano}` }[view]})</span></li>)}</ul>
          </>
        ) : (
          <p className="muted">
            Klik titik untuk melihat CR-nya. Angka di dalam titik adalah jumlah CR di posisi yang sama.
            {missing > 0 && ` ${missing} CR tidak digambar karena tidak punya skor.`}
          </p>
        )}
      </div>
    </>
  );
}

export function MapCard({ results, wide, runId }) {
  const [view, setView] = useState("opportunity");
  return (
    <section className="card">
      <div className="row spread">
        <div>
          <h2>Peta prioritas CR</h2>
          <p className="muted">Satisfaction terhadap importance</p>
        </div>
        <div className="tabs" role="group" aria-label="Pilih peta">
          {[["opportunity", "Opportunity"], ["kano", "IPA-Kano"], ["both", "Gabungan"]].map(([k, label]) => (
            <button key={k} aria-pressed={view === k} onClick={() => setView(k)}>{label}</button>
          ))}
        </div>
      </div>
      {results && (
        <p className="row small get">
          <span className="muted">Unduh gambar ini:</span>
          {["png", "svg"].map((kind) => <a key={kind} download href={fileUrl(`/runs/${runId}/figure/${{ kano: "ipa_kano", opportunity: "opportunity", both: "gabungan" }[view]}.${kind}`)}>{kind.toUpperCase()}</a>)}
        </p>
      )}
      {results ? <PriorityMap rows={results.rows} report={results.report} view={view} wide={wide} /> : <p className="muted">Peta muncul setelah run selesai.</p>}
    </section>
  );
}
