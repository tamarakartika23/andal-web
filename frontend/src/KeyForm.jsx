import { useState } from "react";
import { post } from "./api.js";

/** Mengisi, menguji, dan menghapus API key. Server tidak pernah mengirim key kembali ke halaman ini. */
export default function KeyForm({ status, setStatus }) {
  const [key, setKey] = useState("");
  const [remember, setRemember] = useState(true);
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);
  if (!status) return null;

  async function run(work) {
    setBusy(true);
    setMessage({ message: "Memeriksa..." });
    setMessage(await work().catch((e) => ({ ok: false, message: e.message })));
    setBusy(false);
  }
  const save = (event) => {
    event.preventDefault();
    run(async () => {
      setStatus(await post("/key", { key, remember }));
      setKey("");
      return post("/test-connection");
    });
  };
  const forget = () => run(async () => {
    const next = await post("/key", {});
    setStatus(next);
    return { ok: true, message: next.key_set ? `Key dari web dihapus. Sekarang memakai key dari ${next.key_source}.` : "Key dihapus." };
  });

  return (
    <section className="card">
      <h2>API key OpenRouter</h2>
      <p className={status.key_set ? "muted" : "notice warn"}>
        {status.key_set ? `Key sudah terisi, dari ${status.key_source}.` : "Belum ada API key, jadi run belum bisa dijalankan."} Teks ulasan dikirim ke model yang Anda pilih lewat OpenRouter.
      </p>
      <form onSubmit={save}>
        <label>
          {status.key_set ? "Ganti dengan key lain" : "Masukkan API key"}
          <input type="password" autoComplete="off" spellCheck="false" value={key} onChange={(e) => setKey(e.target.value)} placeholder="sk-or-v1-..." />
        </label>
        <label className="check">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          Simpan di komputer ini (file .env di folder ANDAL Web, tidak ikut ke Git)
        </label>
        <div className="row">
          <button className="primary" disabled={busy || !key.trim()}>Simpan dan tes</button>
          <button type="button" disabled={busy || !status.key_set} onClick={() => run(() => post("/test-connection"))}>Tes koneksi</button>
          <button type="button" disabled={busy || !/web|ANDAL Web/.test(status.key_source)} onClick={forget}>Hapus key</button>
          {message && <span className={message.ok === false ? "bad-text" : ""} role="status">{message.message}</span>}
        </div>
      </form>
    </section>
  );
}
