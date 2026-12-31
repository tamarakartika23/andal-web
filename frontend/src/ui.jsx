import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { get } from "./api.js";
import { number } from "./format.js";

export const Alert = ({ children }) => (children ? <p className="notice bad" role="alert">{children}</p> : null);

/** Judul halaman dengan label kecil di atasnya dan tombol di kanan. */
/** Letak halaman yang sedang dibuka: "produk / kelompok". Diisi main.jsx. */
export const Place = createContext("");

export function PageHead({ label, title, intro, children }) {
  const place = useContext(Place);
  return (
    <div className="head">
      <div>
        <p className="place">{place ? `${place} / ${title}` : `ANDAL / ${label}`}</p>
        <h1>{title}</h1>
        {intro && <p className="intro">{intro}</p>}
      </div>
      {children && <div className="row">{children}</div>}
    </div>
  );
}

/** Data satu alamat API; dimuat ulang bila `key` berubah. */
export function useData(path, key) {
  const [state, setState] = useState({ data: null, error: "" });
  useEffect(() => {
    let current = true;
    if (path) get(path).then((data) => current && setState({ data, error: "" }), (e) => current && setState({ data: null, error: e.message }));
    return () => { current = false; };
  }, [path, key]);
  return state;
}

export function Score({ rated, value }) {
  const kind = !rated || value === 0 ? "" : value < 0 ? "neg" : "pos";
  return <span className={"pill " + kind}>{rated ? number(value, value % 1 ? 1 : 0) : "tidak dinilai"}</span>;
}

const PAGE = 200;

/** Tabel dengan pencarian dan satu saringan. columns: [kunci, judul, tampilan(row)?, kelas?] */
export function DataTable({ rows, columns, search, placeholder, filter, empty, dense }) {
  const [text, setText] = useState("");
  const [choice, setChoice] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const found = useMemo(() => {
    const q = text.trim().toLowerCase();
    return rows.filter((r) => (!choice || filter.test(r, choice)) && (!q || search.some((k) => String(r[k] ?? "").toLowerCase().includes(q))));
  }, [rows, text, choice, filter, search]);

  return (
    <section className="card">
      <div className="row spread filters">
        <input type="search" placeholder={placeholder} aria-label={placeholder} value={text} onChange={(e) => { setText(e.target.value); setLimit(PAGE); }} />
        {filter && (
          <select aria-label={filter.all} value={choice} onChange={(e) => { setChoice(e.target.value); setLimit(PAGE); }}>
            <option value="">{filter.all}</option>
            {filter.options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        )}
      </div>
      <div className="scroll">
        <table className={dense ? "dense" : ""}>
          <thead><tr>{columns.map(([key, label, , kind]) => <th key={key} className={kind}>{label}</th>)}</tr></thead>
          <tbody>
            {found.slice(0, limit).map((r, i) => (
              <tr key={i}>{columns.map(([key, , show, kind]) => <td key={key} className={kind}>{show ? show(r) : r[key]}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
      {found.length === 0 && <p className="muted">{rows.length ? "Tidak ada baris yang cocok." : empty}</p>}
      <div className="row spread foot">
        <span className="muted">{number(Math.min(limit, found.length))} dari {number(found.length)} baris</span>
        {found.length > limit && <button onClick={() => setLimit(limit + PAGE)}>Tampilkan lebih banyak</button>}
      </div>
    </section>
  );
}

/** Ringkasan pembersihan; dipakai di formulir unggah dan halaman Pembersihan data. */
export function CleaningFacts({ info }) {
  const out = [[info.empty, "teks kosong"], [info.duplicate, "ID ganda"], [info.only_template, "hanya isian template"]].filter(([n]) => n > 0);
  return (
    <>
      <dl className="facts">
        <div><dt>Baris di file</dt><dd>{number(info.rows)}</dd></div>
        <div><dt>Dianalisis</dt><dd>{number(info.used)}</dd></div>
        <div><dt>Dikeluarkan</dt><dd>{number(info.rows - info.used)}</dd></div>
        <div><dt>Isian template dibuang</dt><dd>{number(info.template_lines)}</dd></div>
      </dl>
      {out.length > 0 && <p className="muted">Dikeluarkan karena: {out.map(([n, why]) => `${why} (${number(n)})`).join(", ")}.</p>}
      {info.unknown_labels.length > 0 && (
        <p className="muted">Baris “label:isi” yang tetap disimpan: {info.unknown_labels.map((x) => `${x.label} (${x.count})`).join(", ")}.</p>
      )}
    </>
  );
}

/** Sakelar jawaban AI asli atau versi terkoreksi. has = versi terkoreksinya sudah ada. */
export const Versions = ({ corrected, has, choose }) => (
  <div className="tabs versions" role="group" aria-label="Versi hasil">
    <button aria-pressed={!corrected} onClick={() => choose(false)}>Automatic</button>
    <button aria-pressed={corrected} disabled={!has} title={has ? undefined : "Belum ada versi terkoreksi"} onClick={() => choose(true)}>Corrected</button>
  </div>
);
