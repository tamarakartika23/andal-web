import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { DEMO, get, post } from "./api.js";
import { STATUS } from "./format.js";
import { Alert } from "./ui.jsx";
import Home from "./Home.jsx";
import NewRun from "./NewRun.jsx";
import Evaluation from "./Evaluation.jsx";
import Overview from "./Overview.jsx";
import Prompts from "./Prompts.jsx";
import Run from "./Run.jsx";
import Stage from "./Stage.jsx";
import { Candidates, Priorities } from "./Results.jsx";
import { Documents, EcLog, EcPrompts, EcRun, MasterEc } from "./Hoq.jsx";
import { Consolidation, Correlation, Deduplication, Directions, EcRetrieval, EcReview, Extraction, Indexing, Interaction, Joint, MapLog, MapPrompt, MapRetrieval, MapReview, OutputLog, Priority, RelationshipMatrix, RoofLog, RoofPrompt, RoofRetrieval, RoofReview, Rules } from "./HoqStages.jsx";
import { CorrectedCr, CorrectedEc, CorrectedMapping, CorrectedRoof } from "./Corrected.jsx";
import { House, HouseEvaluation, Mapping, Roof } from "./House.jsx";
import "./style.css";

const CR_PAGES = [
  ["overview", "▦", "Overview", Overview],
  ["dataset", "⇧", "Dataset", Stage],
  ["pembersihan", "✦", "Pembersihan data", Stage],
  ["prompt", "❯", "Prompt", Prompts],
  ["run", "▶", "Run ANDAL · API", Run],
  ["ekstraksi", "☰", "Ekstraksi CR", Stage],
  ["polaritas", "◉", "Polaritas", Stage],
  ["konsolidasi", "▤", "Konsolidasi", Stage],
  ["prioritas", "◈", "Prioritas", Priorities],
  ["kandidat", "▥", "Kandidat HoQ", Candidates],
  ["evaluasi", "✓", "Evaluasi", Evaluation],
  ["terkoreksi", "↻", "Run versi terkoreksi", CorrectedCr],
  ["log", "◷", "Execution log", Stage],
];
const EC_PAGES = [
  ["dokumen", "⇪", "Dokumen teknis", Documents],
  ["indexing", "▦", "Document indexing", Indexing],
  ["prompt_ec", "❯", "Prompt EC", EcPrompts],
  ["ec", "▶", "Run EC", EcRun],
  ["retrieval_ec", "⌕", "Evidence retrieval", EcRetrieval],
  ["ekstraksi_ec", "☰", "Ekstraksi EC", Extraction],
  ["dedup_ec", "≡", "Exact deduplication", Deduplication],
  ["konsolidasi_ec", "▤", "Semantic consolidation", Consolidation],
  ["master", "◈", "Master EC", MasterEc],
  ["evaluasi_ec", "✓", "Evaluasi EC", EcReview],
  ["terkoreksi_ec", "↻", "Run versi terkoreksi", CorrectedEc],
  ["log_ec", "◷", "Execution log EC", EcLog],
];
const MAP_PAGES = [
  ["prompt_map", "❯", "Prompt mapping", MapPrompt],
  ["mapping", "▶", "Run mapping", Mapping],
  ["retrieval_map", "⌕", "Evidence retrieval", MapRetrieval],
  ["joint", "☰", "Joint assessment", Joint],
  ["matriks", "▦", "Relationship matrix", RelationshipMatrix],
  ["arah", "↕", "Direction of improvement", Directions],
  ["evaluasi_map", "✓", "Evaluasi mapping", MapReview],
  ["terkoreksi_map", "↻", "Run versi terkoreksi", CorrectedMapping],
  ["log_map", "◷", "Execution log mapping", MapLog],
];
const ROOF_PAGES = [
  ["prompt_atap", "❯", "Prompt roof", RoofPrompt],
  ["atap", "▶", "Run roof", Roof],
  ["retrieval_atap", "⌕", "Evidence retrieval", RoofRetrieval],
  ["korelasi", "±", "Technical correlation", Correlation],
  ["interaksi", "⇄", "Design interaction", Interaction],
  ["evaluasi_atap", "✓", "Evaluasi roof", RoofReview],
  ["terkoreksi_atap", "↻", "Run versi terkoreksi", CorrectedRoof],
  ["log_atap", "◷", "Execution log roof", RoofLog],
];
const OUTPUT_PAGES = [
  ["aturan", "Σ", "Aturan perhitungan", Rules],
  ["prioritas_teknis", "◈", "Technical prioritization", Priority],
  ["hoq", "⌂", "House of Quality", House],
  ["evaluasi_hoq", "✓", "Evaluasi HoQ", HouseEvaluation],
  ["log_hoq", "◷", "Execution log HoQ", OutputLog],
];
// Halaman demo hanya memuat hasil CR
const GROUPS = DEMO ? [["ANDAL · CR", CR_PAGES.filter(([key]) => key !== "run" && key !== "terkoreksi")]] : [["ANDAL · CR", CR_PAGES], ["EC DISCOVERY", EC_PAGES], ["CR–EC MAPPING", MAP_PAGES], ["HOQ ROOF", ROOF_PAGES], ["HOQ OUTPUT", OUTPUT_PAGES]];
const PAGES = GROUPS.flatMap(([, pages]) => pages);

// Alamat halaman: "#/" riwayat, "#/new" dataset baru, "#/run/<id>/<halaman>" isi satu run
function parse(hash) {
  if (DEMO && !hash.startsWith(`#/run/${DEMO.run}`)) return { id: DEMO.run, page: "overview" };
  const [, id, page] = hash.match(/^#\/run\/([\w-]+)(?:\/(\w+))?$/) ?? [];
  if (!id) return { page: hash === "#/new" ? "new" : "home" };
  return { id, page: PAGES.some(([key]) => key === page) ? page : "overview" };
}

/** Tanda kecil di menu: apakah modul ini sudah dijalankan. */
function RunMark({ status }) {
  const [text, title] = { done: ["✓", "Selesai"], running: ["●", "Sedang berjalan"], waiting: ["!", "Menunggu persetujuan"], stopped: ["!", "Dihentikan"], failed: ["!", "Gagal"], none: ["○", "Belum dijalankan"], created: ["○", "Belum dijalankan"] }[status] ?? [];
  return text ? <i className={"run-mark " + status} title={title} aria-label={title}>{text}</i> : null;
}

function App() {
  const [route, setRoute] = useState(() => parse(location.hash));
  const [status, setStatus] = useState(null);
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");
  const [hoq, setHoq] = useState({}); // status run EC, mapping, dan atap untuk tanda di menu
  const [folded, setFolded] = useState({}); // kelompok menu yang dibuka atau dilipat sendiri oleh pengguna

  useEffect(() => {
    const update = () => {
      setRoute(parse(location.hash));
      setFolded({});
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  useEffect(() => { if (!DEMO) get("/status").then(setStatus, (e) => setError(e.message)); }, []);

  // Menu samping selalu merujuk satu run: yang terakhir dibuka, atau run terbaru saat aplikasi baru dibuka
  useEffect(() => { if (!DEMO) get("/runs").then((all) => setRun((r) => r ?? all[0] ?? null), () => {}); }, []);
  const id = route.id;
  const refresh = useCallback(() => get("/runs/" + id).then((r) => { setRun(r); setError(""); }, (e) => setError(e.message)), [id]);
  useEffect(() => {
    if (!id) return;
    setError("");
    refresh();
  }, [id, refresh]);
  const running = Boolean(id) && run?.id === id && run.status === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(refresh, 1500);
    return () => clearInterval(timer);
  }, [running, refresh]);

  const opened = run?.status === "done" ? run.id : null;
  useEffect(() => {
    if (DEMO || !opened) return setHoq({});
    let timer;
    let current = true;
    const check = () => get(`/hoq/run/${opened}/status`).then((x) => {
      if (!current) return;
      setHoq(x);
      timer = setTimeout(check, 2500);
    }, () => {});
    check();
    return () => { current = false; clearTimeout(timer); };
  }, [opened, route.page]);
  const mark = (key) => ({ run: run?.status, ec: hoq.ec, mapping: hoq.mapping, atap: hoq.roof })[key];

  async function act(path, data) {
    setError("");
    try {
      setRun(await post(`/runs/${id}/${path}`, data));
    } catch (e) {
      setError(e.message);
    }
  }

  const current = PAGES.find(([key]) => key === route.page);
  const Page = current?.[3];
  const title = current?.[2] ?? (route.page === "new" ? "Dataset baru" : "Riwayat run");
  const loaded = run && run.id === id;

  return (
    <div className="shell">
      <nav className="side" aria-label="Menu utama">
        <a className="brand" href="#/"><span className="logo">A</span><span><b>ANDAL<i>.</i></b><small>WEB</small></span></a>
        <p className="group">WORKSPACE</p>
        {!DEMO && <a className="item" href="#/" aria-current={route.page === "home" ? "page" : undefined}><span aria-hidden="true">↺</span>Riwayat run</a>}
        <p className="active-run">{run ? <><small>{DEMO ? "Hasil yang ditampilkan" : "Run yang dibuka"}</small><b>{run.product}</b></> : "Belum ada run. Mulai dari + Dataset baru."}</p>
        {GROUPS.map(([name, pages], n) => {
          const inside = pages.some(([key]) => key === route.page);
          const open = folded[name] ?? (inside || (n === 0 && !current));
          return (
            <div key={name} className="menu">
              {GROUPS.length > 1 && <button className="fold" aria-expanded={open} onClick={() => setFolded({ ...folded, [name]: !open })}>{name}<span aria-hidden="true">{open ? "−" : "+"}</span></button>}
              {open && pages.map(([key, icon, label]) => run ? (
                <a key={key} className="item" href={`#/run/${run.id}/${key}`} aria-current={route.page === key ? "page" : undefined}><span aria-hidden="true">{icon}</span>{label}<RunMark status={mark(key)} /></a>
              ) : (
                <span key={key} className="item off" title="Pilih atau buat run dulu"><span aria-hidden="true">{icon}</span>{label}</span>
              ))}
            </div>
          );
        })}
        <p className="proto"><b>Prototype</b>Hasil eksploratif, belum divalidasi</p>
      </nav>
      <div className="body">
        <header className="bar">
          <span className="crumb">Workspace <span aria-hidden="true">/</span> <b>{title}</b></span>
          <span className="row">
            {loaded && <span className={"tag " + run.status}>{STATUS[run.status]}</span>}
            {DEMO && <span className="tag">Demo, hanya untuk dilihat</span>}
            {!DEMO && route.page !== "new" && <a className="button" href="#/new">+ Dataset baru</a>}
          </span>
        </header>
        <main>
          <Alert>{error}</Alert>
          {route.page === "home" && <Home status={status} setStatus={setStatus} />}
          {route.page === "new" && <NewRun />}
          {Page && loaded && <Page key={run.id + route.page} page={route.page} run={run} act={act} status={status} setStatus={setStatus} />}
          {Page && !loaded && !error && <p className="muted">Memuat...</p>}
        </main>
        <footer><span>ANDAL · Customer Requirement Discovery &amp; Prioritization</span><span>Research prototype</span></footer>
      </div>
    </div>
  );
}

createRoot(document.getElementById("root")).render(<App />);
