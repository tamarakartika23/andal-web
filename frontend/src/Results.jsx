import { DEMO, fileUrl } from "./api.js";
import { useMemo, useState } from "react";
import { number, REGION, SCORE } from "./format.js";
import { MapCard } from "./PriorityMap.jsx";
import { Alert, PageHead, Score, useData } from "./ui.jsx";

const COLUMNS = [
  ["rank", "Rank"],
  ["cr", "Customer requirement"],
  ["reviews", "Frek.", "Jumlah ulasan yang menyebut CR ini"],
  ["importance", "I", "Importance"],
  ["satisfaction", "S", "Satisfaction"],
  ["opportunity", "O", "Opportunity"],
  ["region", "Opportunity region"],
  ["kano", "IPA-Kano"],
  ["evidence_status", "Evidence"],
];
const NUMERIC = new Set(["rank", "reviews", "importance", "satisfaction", "opportunity"]);
const FILTERS = [
  ["underserved", "Underserved (kandidat HoQ)"], ["appropriately served", "Appropriately served"], ["overserved", "Overserved"],
  ["must-be", "IPA-Kano: must-be"], ["one-dimensional", "IPA-Kano: one-dimensional"], ["attractive", "IPA-Kano: attractive"], ["indifferent", "IPA-Kano: indifferent"],
];
const NOT_YET = <section className="card"><p className="muted">Hasil muncul setelah run selesai. Lihat halaman Run ANDAL.</p></section>;

const useResults = (run) => useData(run.status === "done" ? `/runs/${run.id}/results` : null, run.status);

/** Tabel prioritas yang barisnya dapat dibuka sampai kutipan. Dipakai di Overview dan Prioritas. */
export function PriorityTable({ rows, reviews }) {
  const [sort, setSort] = useState({ key: "rank", down: false });
  const [openId, setOpenId] = useState(null);
  const sorted = useMemo(() => [...rows].sort((a, b) => {
    const [x, y] = [a[sort.key], b[sort.key]];
    if (x == null || y == null) return (x == null) - (y == null); // yang kosong selalu di bawah
    const order = typeof x === "string" ? x.localeCompare(y, "id") : x - y;
    return sort.down ? -order : order;
  }), [rows, sort]);
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {COLUMNS.map(([key, label, title]) => (
              <th key={key} className={NUMERIC.has(key) ? "num" : ""} aria-sort={sort.key === key ? (sort.down ? "descending" : "ascending") : undefined}>
                <button title={title} onClick={() => setSort({ key, down: sort.key === key && !sort.down })}>
                  {label}{sort.key === key && (sort.down ? " ↓" : " ↑")}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => <Row key={r.id} row={r} reviews={reviews} open={openId === r.id} toggle={() => setOpenId(openId === r.id ? null : r.id)} />)}
        </tbody>
      </table>
    </div>
  );
}

export function Priorities({ run }) {
  const { data, error } = useResults(run);
  const [search, setSearch] = useState("");
  const [choice, setChoice] = useState("");
  const rows = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (data?.rows ?? []).filter((r) => (!choice || r.region === choice || r.kano === choice)
      && (!q || [r.id, r.cr, ...r.members, ...r.evidence.map((e) => e.kutipan)].some((t) => t.toLowerCase().includes(q))));
  }, [data, search, choice]);
  return (
    <>
      <PageHead label="PRIORITAS" title="Prioritas customer requirements" intro="Opportunity score dan klasifikasi IPA-Kano untuk setiap Master CR. Klik CR untuk membaca kutipannya.">
        {data && <a className="button" download href={fileUrl(`/runs/${run.id}/stage/prioritas/csv`)}>↓ Unduh CSV tahap ini</a>}
      </PageHead>
      <Alert>{error}</Alert>
      {run.status !== "done" && NOT_YET}
      {data && <>
      <MapCard results={data} runId={run.id} wide />
      <section className="card">
        <div className="row spread filters">
          <input type="search" placeholder="Cari CR, ID, atau evidence..." aria-label="Cari CR, ID, atau evidence" value={search} onChange={(e) => setSearch(e.target.value)} />
          <select aria-label="Saring kategori" value={choice} onChange={(e) => setChoice(e.target.value)}>
            <option value="">Semua kategori</option>
            {FILTERS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </div>
        <PriorityTable rows={rows} reviews={data.reviews} />
        {rows.length === 0 && <p className="muted">Tidak ada CR yang cocok.</p>}
        <p className="muted">{number(rows.length)} dari {number(data.rows.length)} Master CR</p>
      </section>
      <section className="card">
        <h2>Cara membaca angka</h2>
        <dl className="terms">
          <dt>Importance (0–1)</dt>
          <dd>Seberapa banyak ulasan yang menyebut kebutuhan ini, relatif terhadap yang lain. Bukan hasil survei. Kebutuhan yang paling jarang disebut selalu bernilai 0, betapapun keras keluhannya.</dd>
          <dt>Satisfaction (0–1)</dt>
          <dd>Seberapa puas pelanggan menurut kutipan, relatif terhadap kebutuhan lain. Tanda – berarti tidak ada kutipan yang bisa dinilai.</dd>
          <dt>Opportunity (0–2)</dt>
          <dd>Importance ditambah selisihnya dengan satisfaction. Makin tinggi, makin sering disebut dan kurang terpenuhi.</dd>
          <dt>Wilayah</dt>
          <dd>Hanya underserved yang menjadi kandidat HoQ. Kebutuhan yang paling sering disebut selalu masuk wilayah ini bila satisfaction-nya dapat dihitung, walaupun banyak dipuji.</dd>
        </dl>
        <p className="muted">
          {number(data.excluded_cr)} kebutuhan di luar produk (misalnya pengiriman) atau yang belum pasti tidak dihitung; daftarnya ada di file CSV.
        </p>
      </section>
      </>}
    </>
  );
}

export function Candidates({ run }) {
  const { data, error } = useResults(run);
  const rows = (data?.rows ?? []).filter((r) => r.selected);
  return (
    <>
      <PageHead label="KANDIDAT HOQ" title="Kandidat House of Quality" intro="Master CR di wilayah underserved, beserta seluruh kutipannya.">
        {!DEMO && rows.length > 0 && <a className="button primary" href={`#/run/${run.id}/dokumen`}>Lanjutkan ke EC Discovery</a>}
      </PageHead>
      <Alert>{error}</Alert>
      {run.status !== "done" && NOT_YET}
      {data && rows.length === 0 && <section className="card"><p className="muted">Tidak ada CR di wilayah underserved.</p></section>}
      {rows.map((r) => (
        <section className="card" key={r.id}>
          <p className="eyebrow">{r.id}</p>
          <h2>{r.cr}</h2>
          <dl className="facts">
            <div><dt>Importance</dt><dd>{number(r.importance, 2)}</dd></div>
            <div><dt>Satisfaction</dt><dd>{number(r.satisfaction, 2)}</dd></div>
            <div><dt>Opportunity</dt><dd>{number(r.opportunity, 2)}</dd></div>
            <div><dt>Ulasan</dt><dd>{number(r.reviews)}</dd></div>
          </dl>
          <Evidence row={r} reviews={data.reviews} />
        </section>
      ))}
    </>
  );
}

function Row({ row, reviews, open, toggle }) {
  return (
    <>
      <tr className={open ? "open" : ""}>
        <td className="num">{number(row.rank)}</td>
        <td><button className="link" aria-expanded={open} onClick={toggle}>{row.cr}</button><small className="muted id">{row.id}</small></td>
        <td className="num">{number(row.reviews)}</td>
        <td className="num">{number(row.importance, 2)}</td>
        <td className="num">{number(row.satisfaction, 2)}</td>
        <td className="num"><strong>{number(row.opportunity, 2)}</strong></td>
        <td><span className={"pill " + (row.selected ? "neg" : "")}>{REGION[row.region] ?? row.region}</span></td>
        <td className="fix">{row.kano}</td>
        <td><span className={"pill " + (row.evidence_status === "cukup" ? "pos" : "limited")}>{row.evidence_status}</span></td>
      </tr>
      {open && <tr className="detail"><td colSpan={COLUMNS.length}><Evidence row={row} reviews={reviews} /></td></tr>}
    </>
  );
}

function Evidence({ row, reviews }) {
  return (
    <>
      <p>{row.kano === "tidak terdefinisi" ? "Kategori IPA-Kano belum dapat ditentukan" : `Kategori IPA-Kano: ${row.kano}`}. Status bukti: {row.evidence_status} ({row.rated} ulasan dinilai).</p>
      {row.members.length > 1 && <p>Gabungan dari: {row.members.map((m) => `“${m}”`).join(", ")}</p>}
      <ul className="evidence">
        {row.evidence.map((e) => (
          <li key={e.id_asal + e.id_evidence}>
            <blockquote><Highlight text={reviews[e.review_id]} quote={e.kutipan} /></blockquote>
            <Score rated={e.dinilai} value={e.skor} /> {e.dinilai && <strong>{SCORE[e.skor]}.</strong>}{" "}
            <span className="muted">{e.alasan} Ulasan {e.review_id}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

function Highlight({ text, quote }) {
  const at = text.indexOf(quote);
  return (
    <>
      {text.slice(0, at)}<mark>{quote}</mark>{text.slice(at + quote.length)}
    </>
  );
}
