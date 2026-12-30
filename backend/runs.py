"""Menyimpan dan menjalankan run. Satu folder per run di data/, jadi run dapat dilanjutkan, diekspor, dan diimpor."""
import base64
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import numpy as np

from . import config as cfg
from . import cleaning, figures, llm, stages

STEPS = ["ekstraksi", "polaritas", "embedding", "relasi", "wakil", "hasil"]
RUN_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$")
# File yang boleh ada di arsip run; nama lain ditolak saat impor.
ARCHIVE = re.compile(r"^(?:[a-z_]+\.json|log\.jsonl|llm/[a-z]+/[0-9a-f]{64}\.json|run_results/[a-z_]+\.(?:csv|json))$")
MAX_IMPORT = 2 * 1024**3

_lock = threading.RLock()
_active = {}      # run_id -> Event penghenti


class UserError(Exception):
    """Kesalahan yang dapat diperbaiki pengguna; pesannya ditampilkan di layar."""


def sha(value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def folder(run_id):
    path = cfg.DATA / run_id
    if not RUN_ID.match(run_id) or not (path / "run.json").is_file():
        raise UserError("Run tidak ditemukan.")
    return path


def get(run_id):
    with _lock:
        return read_json(folder(run_id) / "run.json")


def models_of(state):
    """{tahap: kunci model}. Run dari versi sebelum ada pilihan model memakai model bawaan."""
    chosen = cfg.DEFAULTS | state.get("models", {})
    if not all(chosen[s] in cfg.CATALOG for s in cfg.CHOOSABLE):
        raise UserError("Run ini memakai model yang tidak dikenal versi ANDAL Web ini.")
    return {s: chosen[s] for s in cfg.CHOOSABLE} | {"wakil": chosen["relasi"]}


def pairing_of(state):
    """"embedding" = hanya pasangan yang mirip; "semua" = semua pasangan, termasuk run dari versi sebelum ada embedding."""
    return state.get("pairing", "semua")


def choose_pairing(run_id, pairing):
    if pairing not in cfg.PAIRINGS:
        raise UserError("Pilihan pasangan tidak dikenal.")
    with _lock:
        state = get(run_id)
        if run_id in _active or state["status"] in ("running", "done") or "relasi" in started_stages(state):
            raise UserError("Pilihan pasangan terkunci karena perbandingan sudah dimulai. Buat run baru untuk mencoba pilihan lain.")
        if pairing == pairing_of(state):
            return state
        changes = {"pairing": pairing, "pairs": None, "approved_pairs": None}
        if state["status"] == "waiting":      # jumlah pasangan harus dihitung ulang
            changes |= {"status": "stopped", "message": "Pilihan pasangan diganti. Klik Lanjutkan untuk menghitung ulang jumlahnya."}
        return update(run_id, **changes)


def estimate(filled, models):
    cost = [cfg.CATALOG[models[s]]["cost"][s] for s in ("ekstraksi", "polaritas")]
    return {"calls": filled * 2, "cost_usd": round(filled * sum(c["usd"] for c in cost), 3),
            "seconds": round(filled * sum(c["seconds"] for c in cost) / cfg.PARALLEL)}


def pair_estimate(pairs, models):
    c, calls = cfg.CATALOG[models["relasi"]]["cost"]["relasi"], -(-pairs // cfg.PAIRS_PER_CALL)
    return {"pair_calls": calls, "pair_cost_usd": round(pairs * c["usd"], 3), "pair_seconds": -(-calls // cfg.PARALLEL) * c["seconds"], "pair_measured": c["measured"]}


def started_stages(state):
    """Tahap yang sudah pernah dipanggil. Run dari versi lama tidak mencatatnya, jadi disimpulkan dari langkah terakhir."""
    if "started" in state or state["status"] == "created":
        return state.get("started", [])
    return STEPS[:STEPS.index(state["step"]) + 1] if state.get("step") in STEPS else []


def choose_models(run_id, chosen):
    """Model tahap yang sudah dimulai terkunci, supaya satu tahap tidak memuat jawaban dua model."""
    if set(chosen) != set(cfg.CHOOSABLE) or not all(k in cfg.CATALOG for k in chosen.values()):
        raise UserError("Pilihan model tidak dikenal.")
    with _lock:
        state = get(run_id)
        if run_id in _active or state["status"] in ("running", "done"):
            raise UserError("Model tidak dapat diganti saat run berjalan atau sudah selesai. Hentikan dulu, atau buat run baru.")
        old, started = models_of(state), started_stages(state)
        if locked := [s for s in cfg.CHOOSABLE if s in started and chosen[s] != old[s]]:
            raise UserError(f"Model untuk {', '.join(locked)} terkunci karena tahap itu sudah dimulai. Buat run baru untuk mencoba model lain.")
        again = pair_estimate(state["pairs"], chosen) if state.get("pairs") else {}
        return update(run_id, models=chosen, started=started, estimate=estimate(state["reviews_filled"], chosen), **again)


def update(run_id, **changes):
    with _lock:
        state = get(run_id) | changes
        write_json(folder(run_id) / "run.json", state)
        return state


def list_runs():
    if not cfg.DATA.is_dir():
        return []
    return [get(p.name) for p in sorted(cfg.DATA.iterdir(), reverse=True) if RUN_ID.match(p.name) and (p / "run.json").is_file()]


def recover():
    """Run yang terputus karena aplikasi ditutup dapat dilanjutkan."""
    for r in list_runs():
        if r["status"] == "running":
            update(r["id"], status="stopped", message="Aplikasi ditutup saat run berjalan. Klik Lanjutkan.")


# ---------- membuat run ----------

def read_table(name, data):
    """(kolom, baris) dari CSV atau XLSX; semua nilai dibaca sebagai teks."""
    if name.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        try:
            sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        except Exception as e:
            raise UserError("File XLSX tidak dapat dibaca.") from e
        rows = [["" if v is None else str(v) for v in r] for r in sheet.iter_rows(values_only=True)]
    elif name.lower().endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            raise UserError("CSV harus berformat UTF-8. Di Excel: Save As > CSV UTF-8.") from e
        first = text.split("\n", 1)[0]
        csv.field_size_limit(10**7)
        try:
            rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=max(",;\t", key=first.count)))
        except csv.Error as e:
            raise UserError(f"CSV tidak dapat dibaca: {e}") from e
    else:
        raise UserError("Gunakan file .csv atau .xlsx.")
    rows = [r for r in rows if any(v.strip() for v in r)]
    if len(rows) < 2:
        raise UserError("File tidak berisi baris data.")
    header = [h.strip() for h in rows[0]]
    if len(set(header)) != len(header):
        raise UserError("Ada nama kolom yang sama. Bedakan dulu namanya.")
    return header, [dict(zip(header, r + [""] * (len(header) - len(r)))) for r in rows[1:]]


def preview(name, data):
    header, rows = read_table(name, data)
    def id_like(h):
        values = [r[h].strip() for r in rows]
        return all(values) and len(set(values)) >= 0.9 * len(values)      # sedikit ID ganda masih wajar; dibuang saat pembersihan
    return {"columns": [{"name": h, "sample": next((r[h][:160] for r in rows if r[h].strip()), ""),
                         "filled": sum(bool(r[h].strip()) for r in rows), "id_like": id_like(h)} for h in header], "rows": len(rows)}


def clean_file(name, data, o):
    """(baris hasil pembersihan, ringkasan). o = pilihan kolom dan pembersihan dari formulir."""
    header, rows = read_table(name, data)
    columns = [o["text_column"], o["follow_up_column"], o["days_column"], o["id_column"]]
    if not columns[0] or any(c and c not in header for c in columns):
        raise UserError("Kolom yang dipilih tidak ada di file.")
    if o["follow_up_column"] == o["text_column"]:
        raise UserError("Kolom ulasan lanjutan tidak boleh sama dengan kolom teks ulasan.")
    ids = [r[o["id_column"]].strip() for r in rows] if o["id_column"] else [f"R{n:04d}" for n in range(1, len(rows) + 1)]
    if not all(ids) or len(set(ids)) < 0.9 * len(ids):
        raise UserError("Kolom ID berisi nilai kosong atau terlalu banyak nilai yang sama. Pilih kolom lain atau pilih ID otomatis.")
    if any(re.search(r'[<>"#]', i) for i in ids):
        raise UserError('ID ulasan tidak boleh memuat karakter < > " #.')
    value = lambda r, c: r[c].replace("\r\n", "\n").replace("\r", "\n") if c else ""
    source = [{"review_id": i, "text": value(r, o["text_column"]), "follow_up": value(r, o["follow_up_column"]), "days": value(r, o["days_column"])} for i, r in zip(ids, rows)]
    extra = [x.strip().rstrip(":").strip() for x in o["extra_labels"].split(",") if x.strip(" :")]
    cleaned = cleaning.clean(source, o["strip_template"], extra)
    flattened = o["strip_template"] and cleaning.is_flattened([r["text"] for r in source], (*cleaning.LABELS, *extra))
    return cleaned, cleaning.summary(cleaned) | {"flattened": flattened, "extra_labels": extra, "unknown_labels": cleaning.unknown_labels(source, extra) if o["strip_template"] else []}


def cache_key(m, prompt):
    return sha([m["model"], m["tag"], m["params"], prompt])


def create(name, data, product, options, note=""):
    if not product.strip():
        raise UserError("Nama produk wajib diisi.")
    cleaned, info = clean_file(name, data, options)
    if info["flattened"]:
        raise UserError("Isian template di kolom ini menyatu dalam satu baris, jadi tidak dapat dipisahkan dari tulisan pembeli. Pilih kolom teks asli, misalnya review_text.")
    if not info["used"]:
        raise UserError("Tidak ada ulasan yang tersisa setelah pembersihan.")
    # Hanya ID dan teks yang disimpan; kolom lain (misalnya nama pembeli) dibuang.
    reviews = [{"review_id": r["review_id"], "review_text": r["teks_dianalisis"]} for r in cleaned if r["status"] == cleaning.USED]
    filled = len(reviews)
    now = datetime.now()
    run_id = f"{now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    path = cfg.DATA / run_id
    write_json(path / "preprocessing.json", cleaned)
    write_json(path / "reviews_input.json", reviews)
    state = {"id": run_id, "product": product.strip(), "note": note.strip()[:300], "source": name, "created": now.isoformat(timespec="seconds"),
             "status": "created", "step": None, "done": 0, "total": 0, "message": "", "reviews": len(reviews), "reviews_filled": filled,
             "generated_ids": not options["id_column"], "cleaning": info | {k: options[k] for k in ("text_column", "follow_up_column", "strip_template")}, "failed": [], "excluded": [], "approved_pairs": None, "candidates": None, "cost_usd": 0.0,
             "models": cfg.DEFAULTS, "pairing": cfg.DEFAULT_PAIRING, "estimate": estimate(filled, cfg.DEFAULTS)}
    write_json(path / "run.json", state)
    return state


# ---------- menjalankan ----------

class Worker:
    def __init__(self, run_id, stop):
        self.id, self.stop, self.path = run_id, stop, folder(run_id)
        state = get(run_id)
        self.product, self.keys = state["product"], models_of(state)
        self.models = {s: cfg.CATALOG[k] for s, k in self.keys.items()}
        self.origin = _optional(self.path / "asal.json", None)      # hanya ada pada versi terkoreksi

    def log(self, row):
        with _lock:
            with open(self.path / "log.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"time": datetime.now().isoformat(timespec="seconds"), "model_key": self.keys.get(row["stage"], row["stage"]), **row}, ensure_ascii=False) + "\n")
            if row.get("cost_usd"):
                update(self.id, cost_usd=get(self.id)["cost_usd"] + row["cost_usd"])

    def ask(self, stage, item, prompt, check):
        """item = ID ulasan atau ID batch, hanya untuk log. Jawaban yang sudah lolos disimpan menurut isi prompt dan model, sehingga tidak pernah dibayar dua kali."""
        m = self.models[stage]
        cache = self.path / "llm" / stage / f"{cache_key(m, prompt)}.json"
        if cache.is_file():
            return read_json(cache)
        result = llm.call(stage, prompt, check, lambda row: self.log({"item": item, **row}), self.stop.is_set, m)
        write_json(cache, result)
        return result

    def embed(self, candidates):
        """{id_candidate: vektor}. Vektor disimpan per rumusan, sehingga rumusan yang sama tidak dikirim dua kali."""
        file = lambda text: self.path / "llm" / "embedding" / f"{sha([cfg.EMBEDDING['model'], text])}.json"
        texts = sorted({c["rumusan_cr"] for c in candidates})
        new = [t for t in texts if not file(t).is_file()]
        update(self.id, step="embedding", done=len(texts) - len(new), total=len(texts))
        for n, i in enumerate(range(0, len(new), cfg.EMBED_PER_CALL), 1):
            part = new[i:i + cfg.EMBED_PER_CALL]
            try:
                vectors = llm.embed(part, lambda row: self.log({"item": f"E{n:04d}", **row}), self.stop.is_set)
            except ValueError as e:
                raise UserError(f"Embedding gagal: {e} Coba lagi; yang sudah berhasil tidak dipanggil ulang.") from e
            for t, v in zip(part, vectors):
                write_json(file(t), base64.b64encode(np.asarray(v, dtype="<f4").tobytes()).decode())
            update(self.id, done=len(texts) - len(new) + i + len(part))
        if self.stop.is_set():
            raise InterruptedError
        saved = {t: np.frombuffer(base64.b64decode(read_json(file(t))), dtype="<f4") for t in texts}
        return {c["id_candidate"]: saved[c["rumusan_cr"]] for c in candidates}

    def map(self, step, jobs):
        """Jalankan {kunci: (prompt, check)} paralel. Mengembalikan (hasil, gagal)."""
        state = get(self.id)
        started = started_stages(state)
        update(self.id, step=step, done=0, total=len(jobs), started=started if step in started or not jobs else [*started, step])
        self.save(f"prompt_{step}", sent.record(jobs))
        results, failed = {}, {}
        pool = ThreadPoolExecutor(cfg.PARALLEL)
        todo = {pool.submit(self.ask, step, key, *job): key for key, job in jobs.items()}
        try:
            for n, f in enumerate(as_completed(todo), 1):
                try:
                    results[todo[f]] = f.result()
                except ValueError as e:
                    failed[todo[f]] = str(e)
                update(self.id, done=n)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)      # panggilan yang sedang berjalan tetap disimpan
        if self.stop.is_set():
            raise InterruptedError
        return results, failed

    def per_review(self, step, jobs):
        results, failed = self.map(step, jobs)
        if failed:
            update(self.id, failed=[{"review_id": k, "error": v} for k, v in sorted(failed.items())])
            raise UserError(f"{len(failed)} ulasan gagal pada tahap {step} setelah {cfg.MAX_ATTEMPTS} percobaan. Coba lagi, atau lanjutkan tanpa ulasan itu.")
        return results

    def save(self, name, value):
        write_json(self.path / f"{name}.json", value)

    def extract_and_rate(self, by_review):
        """(ekstraksi, polaritas). Versi terkoreksi memakai ekstraksi run asal dan hanya menilai CR yang berubah."""
        if self.origin:
            extraction, kept, todo = stages.corrected_extraction(self.origin["extraction"], self.origin["polarity"], self.origin["review"])
        else:
            found = self.per_review("ekstraksi", {
                i: (llm.fill("ekstraksi", nama_produk=self.product, blok_ulasan=stages.review_block(r)), stages.check_extraction(r))
                for i, r in by_review.items() if r["review_text"].strip()})
            extraction, kept = [{"review_id": i, "cr": found.get(i, [])} for i in by_review], []
            todo = {r["review_id"]: crs for r in extraction if (crs := [c for c in r["cr"] if c["aspect_type"] == "product"])}
        rated = self.per_review("polaritas", {
            i: (stages.polarity_prompt(self.product, by_review[i], crs), stages.check_polarity(crs)) for i, crs in todo.items()})
        return extraction, [*kept, *(p for i in by_review for p in rated.get(i, []))]

    def run(self):
        state = update(self.id, failed=[])
        excluded = {x["review_id"] for x in state["excluded"]}
        reviews = [r for r in read_json(self.path / "reviews_input.json") if r["review_id"] not in excluded]
        by_review = {r["review_id"]: r for r in reviews}

        extraction, polarity = self.extract_and_rate(by_review)
        candidates = stages.deduplicate(extraction, polarity)
        self.save("reviews", reviews)
        self.save("extraction", extraction)
        self.save("polarity", polarity)
        self.save("exact_candidates", candidates)
        self.save("excluded_cr", [{**c, "alasan_exclusion": c["aspect_type"]} for r in extraction for c in r["cr"] if c["aspect_type"] != "product"])
        n, pairs = len(candidates), stages.make_pairs(candidates)
        pairs_all, pairing = len(pairs), pairing_of(state)
        if pairing == "embedding":
            similarity = stages.rank_pairs(pairs, self.embed(candidates) if pairs else {})
            self.save("pair_similarity", similarity)
            pairs = {r["pair_id"]: pairs[r["pair_id"]] for r in similarity if r["status"] == "dibandingkan"}
        else:
            (self.path / "pair_similarity.json").unlink(missing_ok=True)
        by_id, known, decided = {c["id_candidate"]: c for c in candidates}, {}, []
        if self.origin:
            known, decided = stages.known_labels(stages.make_pairs(candidates), by_id, self.origin)
            # Pasangan antar-CR lama yang dulu tersaring tetap tidak ditanyakan, walaupun urutan tetangganya bergeser karena koreksi.
            old = {k for m in self.origin["masters"] for k in m["members"].values()}
            new = {i for i, c in by_id.items() if stages.same_wording_key(c["rumusan_cr"]) not in old}
            pairs = {k: v for k, v in pairs.items() if k not in known and new & set(v)}
            if pairing == "embedding":
                self.save("pair_similarity", [r | {"status": "dibandingkan" if r["pair_id"] in known or r["pair_id"] in pairs else "tidak dibandingkan"} for r in similarity])
        pairs_n = len(pairs)
        state = update(self.id, candidates=n, pairs=pairs_n, pairs_all=pairs_all, pairs_known=len(known), **pair_estimate(pairs_n, self.keys))
        if pairs_n and state["approved_pairs"] != pairs_n:      # jumlah berubah berarti persetujuan lama tidak berlaku
            update(self.id, status="waiting", message="")
            return

        batches = {f"B{k:05d}": b for k, b in enumerate(stages.pair_batches(pairs), 1)}
        answers, failed = self.map("relasi", {
            k: (stages.relation_prompt(self.product, b, pairs, by_id), stages.check_relations(b, pairs)) for k, b in batches.items()})
        if failed:
            raise UserError(f"{len(failed)} dari {len(batches)} kelompok pasangan gagal: {next(iter(failed.values()))} Coba lagi; yang sudah berhasil tidak dipanggil ulang.")
        labels = sorted([*known.values(), *(r for a in answers.values() for r in a)], key=lambda r: (len(r["pair_id"]), r["pair_id"]))
        groups, conflicts = stages.group_with_decisions(candidates, labels, decided) if self.origin else stages.group_equivalents(candidates, labels)

        multi_all = [g for g, m in groups.items() if len(m) > 1]
        choices = stages.known_choices(groups, by_id, self.origin) if self.origin else {}
        multi = [g for g in multi_all if g not in choices]
        batches = {f"B{k:04d}": multi[i:i + cfg.GROUPS_PER_CALL] for k, i in enumerate(range(0, len(multi), cfg.GROUPS_PER_CALL), 1)}
        answers, failed = self.map("wakil", {
            k: (stages.choice_prompt(self.product, b, groups, by_id), stages.check_choices(b, groups)) for k, b in batches.items()})
        if failed:
            raise UserError(f"Pemilihan rumusan wakil gagal: {next(iter(failed.values()))} Coba lagi.")
        choices |= {r["id_kelompok"]: r for a in answers.values() for r in a}
        masters, mapping = stages.build_masters(groups, choices, by_id)

        update(self.id, step="hasil", done=0, total=1)
        self.save("pair_labels", labels)
        self.save("equivalence_conflicts", conflicts)
        self.save("representative_choices", [{**choices[g], "member_ids": groups[g]} for g in multi_all])
        self.save("master_cr", masters)
        self.save("source_to_master", mapping)
        self.save("run_manifest", {
            "product_context": self.product, "note": state.get("note", ""), "date": datetime.now().isoformat(timespec="seconds"),
            "mode": "Eksploratif (ANDAL Web); " + ("dikoreksi satu peneliti; " if self.origin else "") + "belum divalidasi",
            "corrected_from": self.origin["id"] if self.origin else None, "corrections": self.origin["review"] if self.origin else None, "pairs_known": len(known), "source_file": state["source"], "generated_ids": state["generated_ids"],
            "models": {s: {k: m[k] for k in ("name", "model", "tag", "params")} for s, m in self.models.items()},
            "prompt_sha256": {s: sha(llm.prompt_text(s)) for s in cfg.STAGES}, "input_sha256": sha(read_json(self.path / "reviews_input.json")),
            "cleaning": state.get("cleaning"), "seed": cfg.SEED, "pairing": pairing, "embedding": {k: cfg.EMBEDDING[k] for k in ("model", "tag", "dimensions", "top_k", "threshold")} if pairing == "embedding" else None,
            "pairs": pairs_n, "pairs_all": pairs_all, "excluded_reviews": state["excluded"], "cost_usd": get(self.id)["cost_usd"]})
        shutil.rmtree(self.path / "run_results", ignore_errors=True)
        script("prioritize.py", self.path / "master_cr.json", "--out-dir", self.path / "run_results", "--reviews", self.path / "reviews.json")
        if self.origin:
            review.store(self.id, {"marks": review.carried_marks(self.origin, extraction, masters, candidates), "added": {}, "finished": []})
        done = {"status": "done", "done": 1, "message": ""}
        update(self.id, history=save_history(self.id, get(self.id) | done), **done)


def script(name, *args):
    """Jalankan skrip ANDAL yang sama dengan versi skill."""
    r = subprocess.run([sys.executable, str(cfg.SCRIPTS / name), *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if r.returncode:
        raise UserError(f"{name} gagal: {(r.stderr.strip().splitlines() or ['tanpa pesan'])[-1]}")


def _work(run_id, stop):
    try:
        Worker(run_id, stop).run()
    except InterruptedError:
        update(run_id, status="stopped", message="Dihentikan. Hasil sejauh ini tersimpan.")
    except (UserError, llm.FatalError) as e:
        update(run_id, status="failed", message=str(e))
    except Exception as e:
        update(run_id, status="failed", message=f"Galat tak terduga ({type(e).__name__}): {e}"[:400])
    finally:
        with _lock:
            _active.pop(run_id, None)


def start(run_id, approved_pairs=None, exclude_failed=False):
    """Mulai atau lanjutkan. Satu run pada satu waktu, supaya biaya mudah diawasi."""
    with _lock:
        state = get(run_id)
        if _active:
            raise UserError("Masih ada run yang berjalan. Tunggu atau hentikan dulu.")
        if state["status"] == "done":
            raise UserError("Run ini sudah selesai.")
        changes = {}
        if state["status"] == "waiting" and approved_pairs is None:
            raise UserError("Setujui dulu jumlah pasangan yang akan dibandingkan.")
        if approved_pairs is not None:
            if approved_pairs != state.get("pairs"):
                raise UserError("Jumlah pasangan berubah. Muat ulang halaman.")
            changes["approved_pairs"] = approved_pairs
        if exclude_failed:
            changes["excluded"] = state["excluded"] + state["failed"]
        state = update(run_id, status="running", message="", **changes)
        _active[run_id] = stop = threading.Event()
        threading.Thread(target=_work, args=(run_id, stop), daemon=True).start()
        return state


def cancel(run_id):
    with _lock:
        if run_id in _active:
            _active[run_id].set()
            return update(run_id, message="Menghentikan; menunggu panggilan yang sedang berjalan...")
        return get(run_id)


# ---------- hasil dan arsip ----------

def _finished(run_id):
    path = folder(run_id)
    if get(run_id)["status"] != "done":
        raise UserError("Run belum selesai.")
    return path


def results(run_id):
    path = _finished(run_id)
    with open(path / "run_results" / "prioritisasi_cr.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    candidates = {c["id_candidate"]: c["rumusan_cr"] for c in read_json(path / "exact_candidates.json")}
    masters = {m["id_master"]: m for m in read_json(path / "master_cr.json")}
    used = {e["review_id"] for m in masters.values() for e in m["evidence"]}
    number = lambda v: float(v) if v else None
    return {
        "rows": [{"id": r["id_master"], "cr": r["rumusan_cr"], "reviews": int(r["frekuensi"]), "rated": int(r["jumlah_review_dinilai"]),
                  "importance": number(r["importance"]), "satisfaction": number(r["satisfaction"]), "opportunity": number(r["opportunity"]),
                  "rank": number(r["ranking"]), "region": r["wilayah_opportunity"], "kano": r["kategori_ipa_kano"], "evidence_status": r["status_evidence"],
                  "selected": r["kandidat_hoq"] == "True", "members": [candidates[i] for i in masters[r["id_master"]]["member_ids"]],
                  "evidence": masters[r["id_master"]]["evidence"]} for r in rows],
        "reviews": {r["review_id"]: r["review_text"] for r in read_json(path / "reviews.json") if r["review_id"] in used},
        "conflicts": [{**c, "cr_a": candidates[c["id_cr_a"]], "cr_b": candidates[c["id_cr_b"]]} for c in read_json(path / "equivalence_conflicts.json")],
        "excluded_cr": len(read_json(path / "excluded_cr.json")), "report": read_json(path / "run_results" / "evaluation_report.json")}


def _optional(path, default):
    return read_json(path) if path.is_file() else default


STAGE_COLUMNS = {
    "dataset": ["review_id", "review_text"],
    "pembersihan": ["review_id", "status", "teks_asli", "isian_dibuang", "teks_dianalisis", "catatan"],
    "ekstraksi": ["id_cr", "rumusan_cr", "aspect_type", "id_evidence", "kutipan", "review_id"],
    "polaritas": ["id_cr", "rumusan_cr", "kutipan", "dinilai", "skor", "alasan", "review_id"],
    "konsolidasi": ["id_master", "rumusan_cr", "jumlah_anggota", "anggota", "jumlah_ulasan", "jumlah_kutipan"],
    "prioritas": ["ranking", "id_master", "rumusan_cr", "frekuensi", "jumlah_review_dinilai", "importance", "satisfaction", "opportunity",
                  "wilayah_opportunity", "kategori_ipa_kano", "status_evidence", "kandidat_hoq"],
    "log": ["time", "stage", "item", "model", "provider", "attempt", "seconds", "input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens",
            "total_tokens", "cost_usd", "error"],
}


def stage_rows(run_id, stage):
    """Isi satu tahap sebagai baris datar, untuk layar dan CSV. Kosong bila tahap itu belum menghasilkan apa pun."""
    path = folder(run_id)
    if stage not in STAGE_COLUMNS:
        raise UserError("Tahap tidak dikenal.")
    raw = _optional(path / "preprocessing.json", [])      # kosong pada run dari versi sebelum ada tahap pembersihan
    if stage == "pembersihan":
        return raw
    if stage == "dataset":
        return [{"review_id": r["review_id"], "review_text": r["teks_asli"]} for r in raw] or read_json(path / "reviews_input.json")
    if stage == "log":
        f = path / "log.jsonl"
        with _lock:
            lines = f.read_text(encoding="utf-8").splitlines() if f.is_file() else []
        rows = [json.loads(x) for x in lines]
        # Total = input + output. Token cache sudah termasuk input, dan reasoning sudah termasuk output.
        total = lambda r: None if r.get("input_tokens") is None and r.get("output_tokens") is None else (r.get("input_tokens") or 0) + (r.get("output_tokens") or 0)
        return [{c: r.get(c) for c in STAGE_COLUMNS["log"]} | {"model": r.get("model") or cfg.CATALOG.get(r.get("model_key"), {}).get("model"),
                                                              "total_tokens": total(r)} for r in rows]
    if stage == "prioritas":
        if get(run_id)["status"] != "done":
            return []
        with open(path / "run_results" / "prioritisasi_cr.csv", encoding="utf-8-sig", newline="") as f:
            return [{c: r[c] for c in STAGE_COLUMNS["prioritas"]} for r in csv.DictReader(f)]
    if stage == "konsolidasi":
        names = {c["id_candidate"]: c["rumusan_cr"] for c in _optional(path / "exact_candidates.json", [])}
        return [{"id_master": m["id_master"], "rumusan_cr": m["rumusan_cr"], "jumlah_anggota": len(m["member_ids"]),
                 "anggota": " | ".join(f"{i} {names[i]}" for i in m["member_ids"]), "jumlah_ulasan": len({e["review_id"] for e in m["evidence"]}),
                 "jumlah_kutipan": len(m["evidence"])} for m in _optional(path / "master_cr.json", [])]
    crs = [c for r in _optional(path / "extraction.json", []) for c in r["cr"]]
    if stage == "ekstraksi":
        return [{"id_cr": c["id_cr_lokal"], "rumusan_cr": c["rumusan_cr"], "aspect_type": c["aspect_type"], "id_evidence": e["id_evidence"],
                 "kutipan": e["kutipan"], "review_id": e["review_id"]} for c in crs for e in c["evidence"]]
    source = {(c["id_cr_lokal"], e["id_evidence"]): (c, e) for c in crs for e in c["evidence"]}
    rows = []
    for p in _optional(path / "polarity.json", []):
        c, e = source[p["id_cr_lokal"], p["id_evidence"]]
        rows.append({"id_cr": p["id_cr_lokal"], "rumusan_cr": c["rumusan_cr"], "kutipan": e["kutipan"], "dinilai": p["dinilai"],
                     "skor": p["skor"], "alasan": p["alasan"], "review_id": e["review_id"]})
    return rows


def stage_csv(run_id, stage):
    out, rows = io.StringIO(newline=""), stage_rows(run_id, stage)
    w = csv.DictWriter(out, fieldnames=STAGE_COLUMNS[stage], extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def excel(run_id, out):
    script("export_run_workbook.py", _finished(run_id), out)


def excel_bytes(run_id):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "hasil.xlsx"
        excel(run_id, out)
        return out.read_bytes()


def csv_zip(run_id):
    buffer = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        csv_archive(run_id, Path(tmp) / "csv")
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted((Path(tmp) / "csv").iterdir()):
                z.write(f, f.name)
    return buffer.getvalue()


def csv_archive(run_id, out):
    with _artifacts(run_id) as run:
        script("export_csv.py", run, out)


def figure(run_id, name, kind):
    if name in evaluation.FIGURES:
        return evaluation.figure(run_id, name, kind)
    if name not in figures.NAMES or kind not in ("png", "svg"):
        raise UserError("Gambar tidak dikenal.")
    path, data = _finished(run_id), results(run_id)
    crs = [c for r in read_json(path / "extraction.json") for c in r["cr"]]
    counts = [("Extraction", len(crs), "CRs"), ("Product filtering", sum(c["aspect_type"] == "product" for c in crs), "product CRs"),
              ("Exact deduplication", len(read_json(path / "exact_candidates.json")), "unique CRs"), ("Semantic consolidation", len(data["rows"]), "Master CRs"),
              ("HoQ selection", sum(r["selected"] for r in data["rows"]), "candidates")]
    return figures.render(name, kind, data, counts, get(run_id)["product"])


READ_ME = """HASIL ANDAL WEB
Produk : {product}
Run    : {id}
Sumber : {source}
Ulasan : {reviews} dianalisis{cleaned}
Model  : {models}

ISI
ANDAL_Hasil_Lengkap.xlsx   ringkasan enam lembar; mulai dari lembar Panduan
CSV_ANDAL/                 catatan lengkap tiap tahap; mulai dari INDEX.csv
gambar/                    peta gabungan, opportunity, IPA-Kano, dan jumlah CR per tahap (PNG 300 dpi dan SVG)
run/                       file JSON asli dan run_results untuk penelusuran; susunannya sesuai skill ANDAL
prompt.txt                 keempat prompt, model, dan setelannya
Evaluasi_Peneliti.xlsx     penilaian peneliti atas hasil AI, bila sudah ada
execution_log.csv          setiap panggilan API, token, dan biaya

Hasil ini eksploratif dan belum divalidasi manusia.
"""


@contextmanager
def _artifacts(run_id):
    """Salinan sementara folder run dengan susunan yang diminta skrip skill ANDAL, ditambah plot_points.json."""
    path = _finished(run_id)
    with tempfile.TemporaryDirectory() as tmp:
        run = Path(tmp) / "run"
        shutil.copytree(path / "run_results", run / "run_results")
        for f in path.glob("*.json"):
            if f.name not in ("run.json", "reviews_input.json"):
                shutil.copyfile(f, run / f.name)
        points = [
            {"id_master": r["id"], "rumusan_cr": r["cr"], "satisfaction": r["satisfaction"], "importance": r["importance"], "opportunity": r["opportunity"],
             "wilayah_opportunity": r["region"], "kategori_ipa_kano": r["kano"], "kandidat_hoq": r["selected"],
             "digambar": r["importance"] is not None and r["satisfaction"] is not None} for r in results(run_id)["rows"]]
        if points:      # skrip CSV menolak tabel kosong tanpa kolom
            write_json(run / "plot_points.json", points)
        yield run


def everything(run_id):
    """Satu ZIP dengan isi seperti keluaran skill ANDAL: Excel, CSV_ANDAL, JSON asli, dan gambar. Tidak memuat API key."""
    state, buffer = get(run_id), io.BytesIO()
    names = {s: cfg.CATALOG[k]["name"] for s, k in models_of(state).items()}
    info = state.get("cleaning")
    note = READ_ME.format(**{k: state[k] for k in ("product", "id", "source", "reviews")}, models="; ".join(f"{s}: {n}" for s, n in names.items()),
                          cleaned=f" dari {info['rows']} baris, setelah dibersihkan" if info else "")
    with _artifacts(run_id) as run, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        out = run.parent
        script("export_run_workbook.py", run, out / "ANDAL_Hasil_Lengkap.xlsx")
        script("export_csv.py", run, out / "CSV_ANDAL")
        z.writestr("BACA_DULU.txt", "\ufeff" + note.replace("\n", "\r\n"))
        for f in sorted(out.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(out).as_posix())
        z.writestr("execution_log.csv", stage_csv(run_id, "log"))
        z.writestr("prompt.txt", sent.text(run_id))
        checked = evaluation.summary(run_id)["any"]
        if checked:
            z.writestr("Evaluasi_Peneliti.xlsx", evaluation.excel(run_id))
        for name, file in (figures.NAMES | (evaluation.FIGURES if checked else {})).items():
            for kind in ("png", "svg"):
                z.writestr(f"gambar/{file}.{kind}", figure(run_id, name, kind))
    return buffer.getvalue()


def export_zip(run_id):
    path, buffer = folder(run_id), io.BytesIO()
    with _lock:
        if run_id in _active:
            raise UserError("Hentikan run dulu sebelum mengekspor.")
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(path.rglob("*")):
                name = f.relative_to(path).as_posix()
                if f.is_file() and ARCHIVE.match(name):
                    z.write(f, name)
    return buffer.getvalue()


# ---------- folder riwayat/ ----------

def save_history(run_id, state):
    """Simpan run yang selesai ke riwayat/<id>.zip supaya dapat di-commit. Mengembalikan {"file"} atau {"error"}; kegagalan di sini tidak menggagalkan run.

    Versi ringan dari Ekspor run: tanpa vektor embedding (sekitar 80% ukuran) dan tanpa pasangan yang tersaring. Keduanya tidak dipakai lagi setelah run selesai."""
    target, path = cfg.HISTORY / f"{run_id}.zip", folder(run_id)
    if target.is_file():
        return {"file": target.name}
    tmp = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        cfg.HISTORY.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(path.rglob("*")):
                name = f.relative_to(path).as_posix()
                if not f.is_file() or not ARCHIVE.match(name) or name.startswith("llm/embedding/"):
                    continue
                if name == "run.json":
                    z.writestr(name, json.dumps({k: v for k, v in state.items() if k != "history"}, ensure_ascii=False, indent=1))
                elif name == "pair_similarity.json":
                    z.writestr(name, json.dumps([r for r in read_json(f) if r["status"] == "dibandingkan"], ensure_ascii=False, indent=1))
                else:
                    z.write(f, name)
        if tmp.stat().st_size > cfg.MAX_HISTORY:
            return {"error": f"Ukurannya {tmp.stat().st_size / 1e6:.0f} MB, di atas batas file GitHub. Simpan dengan Ekspor run ini."}
        os.replace(tmp, target)
        return {"file": target.name}
    except OSError as e:
        return {"error": f"Tidak dapat menulis ke folder riwayat ({type(e).__name__}). Simpan dengan Ekspor run ini."}
    finally:
        tmp.unlink(missing_ok=True)


def sync_history():
    """Saat aplikasi dibuka: pulihkan run dari riwayat/ yang belum ada di komputer ini, lalu cadangkan run selesai yang belum ada di riwayat/."""
    for f in sorted(cfg.HISTORY.glob("*.zip")) if cfg.HISTORY.is_dir() else []:
        if RUN_ID.match(f.stem) and not (cfg.DATA / f.stem).exists():
            try:
                import_zip(f.read_bytes())
            except (UserError, OSError) as e:
                print(f"riwayat/{f.name} dilewati: {e}")
    for r in list_runs():
        if r["status"] == "done" and not (cfg.HISTORY / f"{r['id']}.zip").is_file():
            update(r["id"], history=save_history(r["id"], r))
    review.sync()


def import_zip(data):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        files = [i for i in z.infolist() if not i.is_dir()]
        if not all(ARCHIVE.match(i.filename) for i in files) or sum(i.file_size for i in files) > MAX_IMPORT:
            raise UserError("File ini bukan ekspor run ANDAL Web.")
        state = json.loads(z.read("run.json"))
        run_id = state["id"]
        if not RUN_ID.match(run_id):
            raise UserError("File ini bukan ekspor run ANDAL Web.")
        if (cfg.DATA / run_id).exists():
            raise UserError("Run ini sudah ada di komputer ini.")
        tmp = cfg.DATA / f"impor-{uuid.uuid4().hex}"
        try:
            for i in files:
                target = tmp / i.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(i))
            os.replace(tmp, cfg.DATA / run_id)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    except (zipfile.BadZipFile, KeyError, TypeError, ValueError) as e:
        raise UserError("File ini bukan ekspor run ANDAL Web.") from e
    if state.get("status") == "running":
        update(run_id, status="stopped")
    if state.get("status") == "done":
        update(run_id, history=save_history(run_id, state))
    return get(run_id)


from . import evaluation, review, sent  # noqa: E402  (ketiganya memakai modul ini)
