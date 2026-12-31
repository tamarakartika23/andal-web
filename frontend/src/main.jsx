import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { DEMO, get, post } from "./api.js";
import { STATUS } from "./format.js";
import { Alert, Place } from "./ui.jsx";
import Home from "./Home.jsx";
import NewRun from "./NewRun.jsx";
import Evaluation from "./Evaluation.jsx";
import Overview from "./Overview.jsx";
import Prompts from "./Prompts.jsx";
import Run from "./Run.jsx";
import Stage from "./Stage.jsx";
import { Candidates, Priorities } from "./Results.jsx";
import { Documents, EcLog, EcPrompts, EcRun, MasterEc } from "./Hoq.jsx";
import { Consolidation, Correlation, Deduplication, EcRetrieval, Extraction, Indexing, Interaction, Joint, MapLog, MapPrompt, MapRetrieval, OutputLog, Priority, RoofLog, RoofPrompt, RoofRetrieval, Rules } from "./HoqStages.jsx";
import { CorrectedCr, CorrectedEc, CorrectedMapping, CorrectedRoof } from "./Corrected.jsx";
import { EcEvaluation, House, MapEvaluation, Mapping, Roof, RoofEvaluation } from "./House.jsx";
import "./style.css";

const CR_PAGES = [
  ["overview", "Overview", Overview],
  ["dataset", "Dataset", Stage],
  ["pembersihan", "Pembersihan data", Stage],
  ["prompt", "Prompt", Prompts],
  ["run", "Run ANDAL · API", Run],
  ["ekstraksi", "Ekstraksi CR", Stage],
  ["polaritas", "Polaritas", Stage],
  ["konsolidasi", "Konsolidasi", Stage],
  ["prioritas", "Prioritas", Priorities],
  ["kandidat", "Kandidat HoQ", Candidates],
  ["evaluasi", "Evaluasi", Evaluation],
  ["terkoreksi", "Run versi terkoreksi", CorrectedCr],
  ["log", "Execution log", Stage],
];
const EC_PAGES = [
  ["dokumen", "Dokumen teknis", Documents], ["indexing", "Indexing", Indexing], ["prompt_ec", "Prompt EC", EcPrompts], ["ec", "Run EC", EcRun], ["retrieval_ec", "Evidence retrieval", EcRetrieval],
  ["ekstraksi_ec", "Ekstraksi EC", Extraction], ["dedup_ec", "Exact deduplication", Deduplication], ["konsolidasi_ec", "Semantic consolidation", Consolidation], ["master", "Master EC", MasterEc],
  ["evaluasi_ec", "Evaluasi EC", EcEvaluation], ["terkoreksi_ec", "Run versi terkoreksi", CorrectedEc], ["log_ec", "Execution log", EcLog],
];
const MAP_PAGES = [
  ["prompt_map", "Prompt mapping", MapPrompt], ["mapping", "Run mapping", Mapping], ["retrieval_map", "Evidence retrieval", MapRetrieval], ["joint", "Joint assessment", Joint],
  ["evaluasi_map", "Evaluasi mapping", MapEvaluation], ["terkoreksi_map", "Run versi terkoreksi", CorrectedMapping], ["log_map", "Execution log", MapLog],
];
const ROOF_PAGES = [
  ["prompt_atap", "Prompt roof", RoofPrompt], ["atap", "Run roof", Roof], ["retrieval_atap", "Evidence retrieval", RoofRetrieval], ["korelasi", "Technical correlation", Correlation], ["interaksi", "Design interaction", Interaction],
  ["evaluasi_atap", "Evaluasi roof", RoofEvaluation], ["terkoreksi_atap", "Run versi terkoreksi", CorrectedRoof], ["log_atap", "Execution log", RoofLog],
];
const OUTPUT_PAGES = [["aturan", "Aturan perhitungan", Rules], ["prioritas_teknis", "Prioritas teknis", Priority], ["hoq", "House of Quality", House], ["log_hoq", "Execution log", OutputLog]];
// Halaman demo hanya memuat hasil CR
const LINE = { cr: "M4 5h16v11H9l-4 3v-3H4zM8 9h8M8 12h5", ec: "M5 4v14h4M5 9h4M12 6h8M12 11h8M12 18h8", map: "M4 4h16v16H4zM4 9.3h16M4 14.6h16M9.3 4v16M14.6 4v16", roof: "M12 5 21 19H3z", out: "M4 4h7v9H4zM14 4h6v5h-6zM14 12h6v8h-6zM4 16h7v4H4z" };
const GROUPS = DEMO ? [["ANDAL · CR", "cr", CR_PAGES.filter(([key]) => key !== "run" && key !== "terkoreksi")]]
  : [["ANDAL · CR", "cr", CR_PAGES], ["EC DISCOVERY", "ec", EC_PAGES], ["CR–EC MAPPING", "map", MAP_PAGES], ["HOQ ROOF", "roof", ROOF_PAGES], ["HOQ OUTPUT", "out", OUTPUT_PAGES]];
const PAGES = GROUPS.flatMap(([, , pages]) => pages);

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
  const [folded, setFolded] = useState({}); // kelompok menu yang dilipat pengguna

  useEffect(() => {
    const update = () => {
      setRoute(parse(location.hash));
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
  const Page = current?.[2];
  const title = current?.[1] ?? (route.page === "new" ? "Dataset baru" : "Riwayat run");
  const loaded = run && run.id === id;
  const group = GROUPS.find(([, , pages]) => pages.some(([key]) => key === route.page))?.[0];
  const at = PAGES.findIndex(([key]) => key === route.page);
  const [before, after] = [PAGES[at - 1], PAGES[at + 1]];
  useEffect(() => { document.querySelector('.side [aria-current="page"]')?.scrollIntoView({ block: "nearest" }); }, [route.page, loaded]);

  return (
    <div className="shell">
      <nav className="side" aria-label="Menu utama">
        <a className="brand" href="#/"><span className="logo">A</span><span><b>ANDAL<i>.</i></b><small>WEB</small></span></a>
        <p className="group">WORKSPACE</p>
        {!DEMO && <a className="item" href="#/" aria-current={route.page === "home" ? "page" : undefined}><span aria-hidden="true">↺</span>Riwayat run</a>}
        <div className="project"><p className="group">PROYEK</p>{run ? <><b>{run.product}</b><small>{run.reviews} ulasan{run.parent ? " · versi terkoreksi" : ""}</small></> : <small>Belum ada run. Mulai dari + Dataset baru.</small>}</div>
        <p className="group">WORKFLOW</p>
        {GROUPS.map(([name, icon, pages]) => {
          const open = !folded[name];
          return (
            <div key={name} className="menu">
              <button className="fold" aria-expanded={open} title={open ? "Lipat" : "Buka"} onClick={() => setFolded({ ...folded, [name]: open })}>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d={LINE[icon]} /></svg>{name}
              </button>
              {open && <div className="branch">{pages.map(([key, label]) => run ? (
                <a key={key} className="item" href={`#/run/${run.id}/${key}`} aria-current={route.page === key ? "page" : undefined}>{label}<RunMark status={mark(key)} /></a>
              ) : (
                <span key={key} className="item off" title="Pilih atau buat run dulu">{label}</span>
              ))}</div>}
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
          {Page && loaded && (
            <Place.Provider value={`${run.product} / ${group}`}>
              <Page key={run.id + route.page} page={route.page} run={run} act={act} status={status} setStatus={setStatus} />
              <nav className="steps-nav" aria-label="Halaman sebelum dan sesudah">
                {before ? <a className="button" href={`#/run/${run.id}/${before[0]}`}>Kembali</a> : <span />}
                {after && <a className="button primary" href={`#/run/${run.id}/${after[0]}`}>Lanjut: {after[1]} →</a>}
              </nav>
            </Place.Provider>
          )}
          {Page && !loaded && !error && <p className="muted">Memuat...</p>}
        </main>
        <footer><span>ANDAL · Customer Requirement Discovery &amp; Prioritization</span><span>Research prototype</span></footer>
      </div>
    </div>
  );
}

createRoot(document.getElementById("root")).render(<App />);
