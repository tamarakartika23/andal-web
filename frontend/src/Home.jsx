import { useEffect, useState } from "react";
import { get, upload } from "./api.js";
import { date, number, STATUS } from "./format.js";
import KeyForm from "./KeyForm.jsx";
import { Alert, PageHead } from "./ui.jsx";

export default function Home({ status, setStatus }) {
  const [runs, setRuns] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => { get("/runs").then(setRuns, (e) => setError(e.message)); }, []);

  async function importRun(event) {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    setError("");
    try {
      location.hash = "/run/" + (await upload("/import", { file })).id;
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <>
      <PageHead label="RIWAYAT" title="Riwayat run" intro="Kebutuhan pelanggan dari ulasan online, dari ekstraksi sampai kandidat HoQ.">
        <label className="button">Impor run<input type="file" accept=".zip" onChange={importRun} hidden /></label>
      </PageHead>
      <Alert>{error}</Alert>
      <section className="card">
        {runs?.length === 0 && <p className="muted">Belum ada run. Klik <a href="#/new">Dataset baru</a> untuk memulai.</p>}
        {runs?.length > 0 && (
          <ul className="runs">
            {runs.map((r) => (
              <li key={r.id}>
                <a href={`#/run/${r.id}/${r.status === "done" ? "overview" : "run"}`}>
                  <strong>{r.product}{r.parent && " · versi terkoreksi"}</strong>
                  {r.note && <span>{r.note}</span>}
                  <span className="muted">{number(r.reviews)} ulasan · {date(r.created)}{r.models && status && ` · ${models(r.models, status)}`}</span>
                  <span className={"tag " + r.status}>{STATUS[r.status]}</span>
                </a>
              </li>
            ))}
          </ul>
        )}
        <p className="muted small">Run yang selesai dicadangkan di folder <code>riwayat/</code>. Commit dan push folder itu supaya run tersedia di komputer lain setelah pull dan aplikasi dibuka ulang.</p>
      </section>
      <KeyForm status={status} setStatus={setStatus} />
    </>
  );
}

const models = (chosen, status) => [...new Set(Object.values(chosen).map((k) => status.models[k]?.name ?? k))].join(", ");
