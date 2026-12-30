import { useEffect, useState } from "react";
import { upload } from "./api.js";
import { number } from "./format.js";
import { Alert, CleaningFacts, PageHead } from "./ui.jsx";

const EMPTY = { product: "", note: "", text_column: "", follow_up_column: "", days_column: "", id_column: "", strip_template: true, extra_labels: "" };
const RUN_INFO = /ulasan|teks|bersih|_|\b(?:uji|tes|run|data)\b/i; // tanda nama produk memuat keterangan run
const CLEANED = /clean|bebas/i; // kolom yang sudah disusun; ulasan lanjutannya sudah ada di dalamnya

function guess(table) {
  const names = table.columns.map((c) => c.name);
  const find = (pattern) => names.find((n) => pattern.test(n) && !CLEANED.test(n)) ?? "";
  const text = find(/^review_text$/i) || find(/^(comment|ulasan|review|teks|text|isi)$/i) || (names.find((n) => /review_text|ulasan|teks|text/i.test(n)) ?? "");
  const raw = text && !CLEANED.test(text);
  return {
    text_column: text,
    follow_up_column: raw ? find(/^follow_?up(_text)?$|lanjutan/i) : "",
    days_column: raw ? find(/after_?days|jumlah_hari/i) : "",
    id_column: table.columns.find((c) => c.id_like && /^(review_)?id$/i.test(c.name))?.name ?? "",
  };
}

export default function NewRun() {
  const [file, setFile] = useState(null);
  const [table, setTable] = useState(null);
  const [form, setForm] = useState(EMPTY);
  const [info, setInfo] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function choose(event) {
    const chosen = event.target.files[0];
    if (!chosen) return;
    setError("");
    setTable(null);
    setInfo(null);
    setFile(chosen);
    try {
      const t = await upload("/preview", { file: chosen });
      setTable(t);
      setForm((f) => ({ ...f, ...guess(t) }));
    } catch (e) {
      setError(e.message);
    }
  }

  // Pratinjau pembersihan mengikuti pilihan di formulir
  const { product, note, ...options } = form;
  const key = JSON.stringify(options);
  useEffect(() => {
    if (!table || !form.text_column) return setInfo(null);
    let current = true;
    const timer = setTimeout(() => {
      upload("/clean-preview", { file, ...options }).then(
        (x) => { if (current) { setInfo(x); setError(""); } },
        (e) => { if (current) { setInfo(null); setError(e.message); } });
    }, 300);
    return () => { current = false; clearTimeout(timer); };
  }, [table, file, key]);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      location.hash = `/run/${(await upload("/runs", { file, ...form })).id}/pembersihan`;
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  const set = (name) => (event) => setForm({ ...form, [name]: event.target.value });
  const column = (name, label, none, filter = () => true) => (
    <label>
      {label}
      <select value={form[name]} onChange={set(name)} required={name === "text_column"}>
        <option value="">{none}</option>
        {table.columns.filter(filter).map((c) => <option key={c.name}>{c.name}</option>)}
      </select>
    </label>
  );
  const text = table?.columns.find((c) => c.name === form.text_column);
  const follow = table?.columns.find((c) => c.name === form.follow_up_column);

  return (
    <>
      <PageHead label="DATASET" title="Dataset baru" intro="Hanya ID dan teks ulasan yang disimpan. Kolom lain tidak disimpan dan tidak dikirim." />
      <form className="card" onSubmit={submit}>
        <label>
          File ulasan (.csv atau .xlsx)
          <input type="file" accept=".csv,.xlsx" onChange={choose} required />
        </label>
        {table && (
          <>
            <label>
              Nama produk
              <input value={form.product} onChange={set("product")} placeholder="misalnya Aerostreet Hoops Low 2.0" required />
              <small className="muted">Ikut dikirim ke AI. Tulis sama persis di setiap run yang akan dibandingkan.</small>
            </label>
            {RUN_INFO.test(product) && <p className="notice warn">Nama ini tampaknya memuat keterangan run. Pindahkan ke Catatan run, supaya tidak ikut dibaca AI.</p>}
            <label>
              Catatan run (opsional)
              <input value={form.note} onChange={set("note")} maxLength={300} placeholder="misalnya 30 ulasan, teks bersih, uji E1" />
              <small className="muted">Hanya untuk Anda; tidak dikirim ke AI.</small>
            </label>
            <fieldset>
              <legend>Kolom</legend>
              <div className="columns">
                {column("text_column", "Teks ulasan utama", "Pilih kolom")}
                {column("follow_up_column", "Teks ulasan lanjutan (follow-up)", "Tidak ada", (c) => c.name !== form.text_column)}
                {column("days_column", "Jumlah hari sampai ulasan lanjutan", "Tidak ada")}
                {column("id_column", "ID ulasan", "Buat ID otomatis", (c) => c.id_like)}
              </div>
              {text && (
                <p className="muted small">
                  {number(text.filled)} dari {number(table.rows)} baris berisi ulasan utama{follow ? `, dan ${number(follow.filled)} baris berisi ulasan lanjutan` : ""}. Contoh: “{text.sample}”
                </p>
              )}
              {CLEANED.test(form.text_column) && form.follow_up_column && (
                <p className="notice warn">Kolom {form.text_column} tampaknya sudah memuat ulasan lanjutan. Pilih “Tidak ada” untuk ulasan lanjutan supaya teksnya tidak dobel.</p>
              )}
            </fieldset>
            <fieldset>
              <legend>Pembersihan data</legend>
              <label className="check">
                <input type="checkbox" checked={form.strip_template} onChange={(e) => setForm({ ...form, strip_template: e.target.checked })} />
                Buang isian template Shopee, misalnya “Kualitas:bagus”
              </label>
              {form.strip_template && (
                <label>
                  Label lain yang ikut dibuang (opsional, pisahkan dengan koma)
                  <input value={form.extra_labels} onChange={set("extra_labels")} placeholder="misalnya Aroma, Kemasan" />
                </label>
              )}
              <p className="muted small">
                Selalu dikerjakan: teks kosong dan ID ganda dikeluarkan, spasi dirapikan, dan ulasan lanjutan digabung setelah ulasan utama. Keluhan yang hanya ditulis di isian template ikut hilang.
              </p>
              {info?.flattened ? (
                <p className="notice bad" role="alert">Isian template di kolom ini menyatu dalam satu baris, jadi tidak dapat dipisahkan dari tulisan pembeli. Pilih kolom teks asli, misalnya review_text.</p>
              ) : info && <CleaningFacts info={info} />}
            </fieldset>
          </>
        )}
        <Alert>{error}</Alert>
        <button className="primary" disabled={!info || info.flattened || !info.used || busy}>Lanjut</button>
      </form>
    </>
  );
}
