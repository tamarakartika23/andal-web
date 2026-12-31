"""Pengujian tanpa API. Jawaban model diambil dari cache riset di repo, lalu hasil akhirnya dibandingkan dengan hasil resmi.

Jalankan dari folder ANDAL Web: python -m unittest discover tests
"""
import csv
import io
import json
import re
import sys
import tempfile
import time
import unittest
import zipfile
from collections import defaultdict
from pathlib import Path

import httpx
import numpy as np
from fastapi.testclient import TestClient
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "data"
sys.path.insert(0, str(ROOT))
from backend import app as web, cleaning, config as cfg, llm, runs, stages  # noqa: E402

REFERENCE = json.loads((DATA / "acuan_riset.json").read_text(encoding="utf-8"))      # hash prompt, skema, dan setelan model pada run riset
H = {"X-ANDAL": "1"}


def table(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class Replay:
    """Model tiruan: menjawab dari hasil riset yang tersimpan."""

    def __init__(self):
        self.calls, self.break_review, self.fatal, self.used = defaultdict(int), None, False, defaultdict(set)
        self.cr = defaultdict(lambda: defaultdict(list))
        for r in table(DATA / "ekstraksi.csv"):
            self.cr[r["review_id"]][r["id_cr_lokal"]].append(r)
        self.polarity = {(r["review_id"], r["id_cr_lokal"], r["id_evidence"]): r
                         for r in table(DATA / "polaritas.csv")}
        self.relations = {r["pair_id"]: r for r in table(DATA / "relasi.csv")}
        self.official = json.loads((DATA / "master_cr.json").read_text(encoding="utf-8"))

        keys, matrix = json.loads((DATA / "embedding_kunci.json").read_text(encoding="utf-8")), np.load(DATA / "embedding_vektor.npy")
        self.vectors = dict(zip(keys, matrix))

    def send_embedding(self, texts):
        self.calls["embedding"] += 1
        if self.fatal:
            raise llm.FatalError("Saldo OpenRouter habis")
        return [self.vectors[runs.sha("text-embedding-3-large\n" + t)].tolist() for t in texts], {
            "model": "text-embedding-3-large", "provider": "OpenAI", "input_tokens": 1, "cost_usd": 0.001}

    def send(self, stage, prompt, m):
        self.calls[stage] += 1
        self.used[stage].add(m["name"])
        if self.fatal:
            raise llm.FatalError("Saldo OpenRouter habis")
        rid = (re.search(r'<ulasan review_id="(.+?)">', prompt) or [None, None])[1]
        if stage == "ekstraksi":
            out = {"customer_requirements": [{"rumusan_cr": ev[0]["rumusan_cr"], "aspect_type": ev[0]["aspect_type"], "evidence": [
                {"review_id": rid, "kutipan": "kutipan karangan" if rid == self.break_review else e["kutipan"]} for e in ev]}
                for _, ev in sorted(self.cr[rid].items())]}
        elif stage == "polaritas":
            out = {"penilaian_polaritas": []}
            for cid, body in re.findall(r'<cr id="(.+?)">(.*?)</cr>', prompt, re.S):
                for eid in re.findall(r'<evidence id="(.+?)">', body):
                    r = self.polarity[rid, cid, eid]
                    out["penilaian_polaritas"].append({"id_cr_lokal": cid, "id_evidence": eid, "dinilai": r["dinilai"] == "ya",
                                                       "alasan": r["alasan"], "skor": float(r["skor"])})
        elif stage == "relasi":
            rows = [self.relations[p] for p in re.findall(r'^\{"pair_id": "(PR\d+)"', prompt, re.M)]
            out = {"hasil_klasifikasi": [{**{k: r[k] for k in ("pair_id", "id_cr_a", "id_cr_b", "relation", "alasan")},
                                          "perlu_review": r["perlu_review"] == "True"} for r in rows]}
        else:
            chosen = {m["id_kelompok"]: m for m in self.official}
            out = {"hasil": [{"id_kelompok": g, "id_wakil": chosen[g]["id_wakil"], "alasan": "cache"}
                             for g in re.findall(r'^\{"id_kelompok": "(G\d+)"', prompt, re.M)]}
        return json.dumps(out, ensure_ascii=False), {"model": m["model"], "provider": m["provider"], "finish_reason": "stop",
                                                     "input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0, "cost_usd": 0.001}


class WebTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.replay = Replay()
        for obj, name, value in ((cfg, "DATA", Path(tmp.name) / "data"), (cfg, "HISTORY", Path(tmp.name) / "riwayat"), (llm, "send", self.replay.send), (llm, "send_embedding", self.replay.send_embedding)):
            old = getattr(obj, name)
            setattr(obj, name, value)
            self.addCleanup(setattr, obj, name, old)
        self.web = TestClient(web.app, base_url="http://127.0.0.1", headers=H)

    def dataset(self):
        return (DATA / "ulasan_30.csv").read_text(encoding="utf-8")

    def create(self, text, pairing=None, **form):
        form = {"product": "Aerostreet Hoops Low 2.0", "text_column": "review_text_clean_bebas", "id_column": "review_id"} | form
        r = self.web.post("/api/runs", files={"file": ("ulasan.csv", text.encode())}, data=form)
        self.assertEqual(r.status_code, 200, r.text)
        if pairing:
            self.assertEqual(self.pairing(r.json()["id"], pairing).status_code, 200)
        return r.json()["id"]

    def pairing(self, run_id, value):
        return self.web.post(f"/api/runs/{run_id}/pairing", json={"pairing": value})

    def start(self, run_id, **options):
        r = self.web.post(f"/api/runs/{run_id}/start", json=options)
        self.assertEqual(r.status_code, 200, r.text)
        for _ in range(600):
            state = self.web.get(f"/api/runs/{run_id}").json()
            if state["status"] != "running" and run_id not in runs._active:
                return state
            time.sleep(0.05)
        self.fail("run tidak selesai")

    def test_embedding_filter_matches_research_baseline(self):
        """Top-k 10 dan ambang 0,50: 221 dari 946 pasangan, 11 dari 12 equivalent, dan prioritas akhir sama dengan hasil semua pasangan."""
        run_id = self.create(self.dataset())
        state = self.start(run_id)
        self.assertEqual([state[k] for k in ("status", "pairing", "candidates", "pairs", "pairs_all")], ["waiting", "embedding", 44, 221, 946], state)
        self.assertEqual((self.replay.calls["embedding"], self.replay.calls["relasi"]), (1, 0))
        rows = json.loads((cfg.DATA / run_id / "pair_similarity.json").read_text(encoding="utf-8"))
        research = {r["pair_id"]: r for r in table(DATA / "cosine.csv")}
        self.assertEqual(len(rows), len(research))
        for r in rows:
            self.assertEqual((r["id_cr_a"], r["id_cr_b"]), (research[r["pair_id"]]["id_cr_a"], research[r["pair_id"]]["id_cr_b"]))
            self.assertAlmostEqual(r["cosine_similarity"], float(research[r["pair_id"]]["cosine_similarity"]), places=5)
        skipped = {r["pair_id"] for r in rows if r["status"] == "tidak dibandingkan"}
        self.assertEqual([p for p in skipped if self.replay.relations[p]["relation"] == "equivalent"], ["PR0264"])

        # ganti pilihan sebelum relasi dimulai: jumlah dihitung ulang, vektor tidak dibayar lagi
        self.assertEqual(self.pairing(run_id, "lain").status_code, 400)
        self.assertEqual(self.pairing(run_id, "semua").json()["status"], "stopped")
        self.assertEqual(self.start(run_id)["pairs"], 946)
        self.assertEqual(self.pairing(run_id, "embedding").json()["approved_pairs"], None)
        self.assertEqual(self.start(run_id)["pairs"], 221)
        self.assertEqual(self.replay.calls["embedding"], 1)

        state = self.start(run_id, approved_pairs=221)
        self.assertEqual((state["status"], self.replay.calls["relasi"]), ("done", 12), state)
        self.assertEqual(self.pairing(run_id, "semua").status_code, 400)
        got = {r["id_master"]: r for r in table(cfg.DATA / run_id / "run_results/prioritisasi_cr.csv")}
        want = {r["id_master"]: r for r in table(DATA / "prioritisasi_cr.csv")}
        self.assertEqual({i: (r["frekuensi"], r["opportunity"], r["wilayah_opportunity"]) for i, r in got.items()},
                         {i: (r["frekuensi"], r["opportunity"], r["wilayah_opportunity"]) for i, r in want.items()})
        manifest = json.loads((cfg.DATA / run_id / "run_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["pairs"], manifest["pairs_all"], manifest["embedding"]["top_k"], manifest["embedding"]["threshold"]), (221, 946, 10, 0.5))
        self.assertIn("CSV_ANDAL/21_pair_similarity.csv", zipfile.ZipFile(io.BytesIO(self.web.get(f"/api/runs/{run_id}/all").content)).namelist())
        log = [r for r in self.web.get(f"/api/runs/{run_id}/stage/log").json() if r["stage"] == "embedding"]
        self.assertEqual([(r["item"], r["model"], r["cost_usd"]) for r in log], [("E0001", "text-embedding-3-large", 0.001)])
        archive = self.web.get(f"/api/runs/{run_id}/export").content
        cfg.DATA = cfg.DATA / "lain"
        self.assertEqual(self.web.post("/api/import", files={"file": ("r.zip", archive)}).json()["status"], "done")

    def test_finished_run_is_kept_in_history(self):
        run_id = self.create(self.dataset())
        self.start(run_id)
        self.assertFalse(cfg.HISTORY.exists())      # hanya run yang selesai
        state = self.start(run_id, approved_pairs=221)
        file = cfg.HISTORY / f"{run_id}.zip"
        self.assertEqual(state["history"], {"file": file.name})
        z = zipfile.ZipFile(file)
        self.assertFalse([n for n in z.namelist() if n.startswith("llm/embedding/")])
        self.assertEqual((json.loads(z.read("run.json"))["status"], len(json.loads(z.read("pair_similarity.json")))), ("done", 221))
        self.assertLess(file.stat().st_size, len(self.web.get(f"/api/runs/{run_id}/export").content) / 2)

        # komputer lain setelah pull: run muncul saat aplikasi dibuka, dan semua unduhan tetap jalan
        res, old = self.web.get(f"/api/runs/{run_id}/results").json(), cfg.DATA
        cfg.DATA = old.with_name("lain")
        (cfg.HISTORY / "20260101-000000-abcdef.zip").write_bytes(b"rusak")
        runs.sync_history()
        self.assertEqual([r["id"] for r in runs.list_runs()], [run_id])
        self.assertEqual(self.web.get(f"/api/runs/{run_id}/results").json(), res)
        for x in ("all", "demo"):
            self.assertEqual(self.web.get(f"/api/runs/{run_id}/{x}").status_code, 200)

        # run selesai dari versi sebelum ada riwayat ikut dicadangkan
        cfg.DATA = old
        file.unlink()
        runs.sync_history()
        self.assertTrue(file.is_file())

        # terlalu besar untuk GitHub: tidak disimpan, tetapi run tetap selesai
        file.unlink()
        limit, cfg.MAX_HISTORY = cfg.MAX_HISTORY, 10
        self.addCleanup(setattr, cfg, "MAX_HISTORY", limit)
        runs.sync_history()
        state = runs.get(run_id)
        self.assertEqual((state["status"], list(state["history"]), file.exists()), ("done", ["error"], False))
        self.assertEqual([f.name for f in cfg.HISTORY.iterdir()], ["20260101-000000-abcdef.zip"])

    def test_embedding_failure_can_be_resumed(self):
        run_id, good = self.create(self.dataset()), llm.send_embedding
        llm.send_embedding = lambda texts: ([[0.0]], {"model": "text-embedding-3-large", "provider": "OpenAI"})
        state = self.start(run_id)
        self.assertEqual((state["status"], state["step"]), ("failed", "embedding"))
        llm.send_embedding = good
        self.assertEqual(self.start(run_id)["pairs"], 221)

    def test_reproduces_official_result(self):
        run_id = self.create(self.dataset(), pairing="semua")
        state = self.start(run_id)
        self.assertEqual((state["status"], state["candidates"], state["pairs"]), ("waiting", 44, 946), state)
        self.assertEqual(self.replay.calls["relasi"], 0)      # belum ada biaya sebelum disetujui
        state = self.start(run_id, approved_pairs=946)
        self.assertEqual(state["status"], "done", state)
        self.assertEqual(self.replay.calls["relasi"], 48)
        self.assertAlmostEqual(state["cost_usd"], sum(self.replay.calls.values()) * 0.001)

        got = {r["id_master"]: r for r in table(cfg.DATA / run_id / "run_results/prioritisasi_cr.csv")}
        want = {r["id_master"]: r for r in table(DATA / "prioritisasi_cr.csv")}
        self.assertEqual(got.keys(), want.keys())
        for i in want:
            for k in set(got[i]) & set(want[i]):
                try:
                    self.assertAlmostEqual(float(got[i][k]), float(want[i][k]), places=9, msg=(i, k))
                except ValueError:
                    self.assertEqual(got[i][k], want[i][k], (i, k))
        masters = {m["id_master"]: m for m in json.loads((cfg.DATA / run_id / "master_cr.json").read_text(encoding="utf-8"))}
        for m in self.replay.official:
            self.assertEqual((masters[m["id_master"]]["member_ids"], masters[m["id_master"]]["id_wakil"]), (m["anggota_kandidat"], m["id_wakil"]))

        res = self.web.get(f"/api/runs/{run_id}/results").json()
        self.assertEqual([r["cr"] for r in res["rows"] if r["selected"]],
                         ["Jahitan sepatu rapi", "Ukuran sepatu sesuai dengan standar nomor yang tertera"])
        self.assertEqual(len(res["conflicts"]), 2)
        book = load_workbook(io.BytesIO(self.web.get(f"/api/runs/{run_id}/excel").content))
        self.assertEqual(book.sheetnames, ["Panduan", "Ekstraksi CR", "Polaritas", "Konsolidasi", "Prioritas", "HoQ Final"])
        self.assertIn("INDEX.csv", zipfile.ZipFile(io.BytesIO(self.web.get(f"/api/runs/{run_id}/csv").content)).namelist())

        log = self.web.get(f"/api/runs/{run_id}/stage/log").json()
        ids = {r["review_id"] for r in self.web.get(f"/api/runs/{run_id}/stage/dataset").json()}
        self.assertEqual({r["item"] for r in log if r["stage"] == "ekstraksi"}, ids)
        self.assertEqual({r["item"] for r in log if r["stage"] == "relasi"}, {f"B{n:05d}" for n in range(1, 49)})

        self.assertEqual({(r["input_tokens"], r["output_tokens"], r["reasoning_tokens"], r["total_tokens"]) for r in log}, {(1, 1, 0, 2)})

        # data per tahap untuk halaman dan CSV
        sizes = {s: len(self.web.get(f"/api/runs/{run_id}/stage/{s}").json()) for s in runs.STAGE_COLUMNS}
        self.assertEqual(sizes, {"dataset": 30, "pembersihan": 30, "ekstraksi": 60, "polaritas": 48, "konsolidasi": 36, "prioritas": 36, "log": sum(self.replay.calls.values())})
        for s, n in sizes.items():
            text = self.web.get(f"/api/runs/{run_id}/stage/{s}/csv").content.decode("utf-8-sig")
            self.assertEqual(len(list(csv.DictReader(io.StringIO(text, newline="")))), n, s)
        self.assertEqual({s: list(m) for s, m in self.replay.used.items()}, {
            "ekstraksi": ["Qwen3.5 397B (non-thinking)"], "polaritas": ["DeepSeek V4.1 Flash"], "relasi": ["DeepSeek V4.1 Flash"], "wakil": ["DeepSeek V4.1 Flash"]})

        # satu ZIP berisi semuanya
        z = zipfile.ZipFile(io.BytesIO(self.web.get(f"/api/runs/{run_id}/all").content))
        names = z.namelist()
        self.assertEqual({n.split("/")[0] for n in names}, {"BACA_DULU.txt", "prompt.txt", "ANDAL_Hasil_Lengkap.xlsx", "CSV_ANDAL", "gambar", "run", "execution_log.csv"})
        self.assertTrue({"CSV_ANDAL/INDEX.csv", "CSV_ANDAL/00_preprocessing.csv", "CSV_ANDAL/17_kandidat_hoq.csv", "CSV_ANDAL/20_plot_points.csv"} <= set(names))
        self.assertTrue({f"run/{n}.json" for n in ("reviews", "extraction", "excluded_cr", "polarity", "exact_candidates", "pair_labels", "equivalence_conflicts", "representative_choices",
                                                   "master_cr", "source_to_master", "run_manifest", "plot_points", "run_results/evaluation_report")} <= set(names))
        points = json.loads(z.read("run/plot_points.json"))
        self.assertEqual((len(points), sum(p["digambar"] for p in points), sum(p["kandidat_hoq"] for p in points)), (36, 35, 2))
        images = [n for n in names if n.startswith("gambar/")]
        self.assertEqual(len(images), 8)
        for n in images:
            self.assertTrue(z.read(n).startswith(b"\x89PNG" if n.endswith("png") else b"<?xml"), n)
        self.assertEqual(self.web.get(f"/api/runs/{run_id}/figure/lain.png").status_code, 400)

        # halaman demo: isi berkas sama dengan jawaban server
        d = zipfile.ZipFile(io.BytesIO(self.web.get(f"/api/runs/{run_id}/demo").content))
        base = f"/runs/{run_id}"
        self.assertIn(f'window.ANDAL_DEMO = {{"run": "{run_id}"}}', d.read("index.html").decode())
        for path in (base, f"{base}/results", *(f"{base}/stage/{s}" for s in runs.STAGE_COLUMNS)):
            self.assertEqual(json.loads(d.read(f"data{path}.json")), self.web.get("/api" + path).json(), path)
        self.assertTrue({f"data{base}/{x}" for x in ("excel.xlsx", "csv.zip", "all.zip", "figure/opportunity.png", "figure/gabungan.svg", "figure/ipa_kano.svg", "stage/log/csv.csv")} <= set(d.namelist()))

        # pindah komputer: ekspor, lalu impor ke folder data yang kosong
        archive = self.web.get(f"/api/runs/{run_id}/export").content
        self.assertEqual(self.web.post("/api/import", files={"file": ("r.zip", archive)}).status_code, 400)
        cfg.DATA = cfg.DATA / "lain"
        self.assertEqual(self.web.post("/api/import", files={"file": ("r.zip", archive)}).json()["status"], "done")
        self.assertEqual(self.web.get(f"/api/runs/{run_id}/results").json(), res)

    def test_failures_resume_without_paying_twice(self):
        data = self.dataset()
        bad = next(r["review_id"] for r in csv.DictReader(io.StringIO(data)) if self.replay.cr[r["review_id"]])
        self.replay.break_review = bad
        run_id = self.create(data)
        state = self.start(run_id)
        self.assertEqual((state["status"], [f["review_id"] for f in state["failed"]]), ("failed", [bad]))
        failed_calls = [r for r in self.web.get(f"/api/runs/{run_id}/stage/log").json() if r["error"]]
        self.assertEqual([(r["item"], r["attempt"]) for r in failed_calls], [(bad, n) for n in range(1, cfg.MAX_ATTEMPTS + 1)])
        before = self.replay.calls["ekstraksi"]
        state = self.start(run_id)
        self.assertEqual(self.replay.calls["ekstraksi"] - before, cfg.MAX_ATTEMPTS)      # hanya ulasan yang gagal
        state = self.start(run_id, exclude_failed=True)
        self.assertEqual((state["status"], [f["review_id"] for f in state["excluded"]]), ("waiting", [bad]))
        self.replay.fatal = True
        state = self.start(run_id, approved_pairs=state["pairs"])
        self.assertEqual(state["status"], "failed")
        self.assertIn("Saldo", state["message"])

    def test_model_choice_is_used_and_locked(self):
        run_id = self.create(self.dataset(), pairing="semua")
        choose = lambda **c: self.web.post(f"/api/runs/{run_id}/models", json={"ekstraksi": "llama", "polaritas": "qwen", "relasi": "qwen_thinking"} | c)
        before = self.web.get(f"/api/runs/{run_id}").json()["estimate"]["cost_usd"]
        self.assertEqual(choose(relasi="gpt").status_code, 400)
        self.assertNotEqual(choose().json()["estimate"]["cost_usd"], before)
        state = self.start(run_id)
        self.assertEqual((state["status"], state["pair_measured"]), ("waiting", False))
        self.assertEqual(choose(ekstraksi="qwen").status_code, 400)      # tahap yang sudah dimulai terkunci
        r = choose(relasi="deepseek")      # relasi belum dimulai, jadi masih boleh diganti
        self.assertEqual((r.status_code, r.json()["pair_measured"]), (200, True))
        self.assertEqual(choose().status_code, 200)
        self.assertEqual(self.start(run_id, approved_pairs=946)["status"], "done")
        want = {"ekstraksi": "Llama 4 Maverick", "polaritas": "Qwen3.5 397B (non-thinking)", "relasi": "Qwen3.5 397B (thinking)", "wakil": "Qwen3.5 397B (thinking)"}
        self.assertEqual({s: list(m) for s, m in self.replay.used.items()}, {s: [n] for s, n in want.items()})
        manifest = json.loads((cfg.DATA / run_id / "run_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual({s: m["name"] for s, m in manifest["models"].items()}, want)
        self.assertEqual(choose().status_code, 400)

    def test_old_run_locks_by_last_step(self):
        self.assertEqual(runs.started_stages({"status": "waiting", "step": "polaritas"}), ["ekstraksi", "polaritas"])
        self.assertEqual(runs.started_stages({"status": "created", "step": None}), [])

    def test_api_key_from_web(self):
        env, session = Path(tempfile.mkdtemp()) / ".env", cfg._session_key
        old = cfg.ENV_FILE
        self.addCleanup(setattr, cfg, "ENV_FILE", old)
        self.addCleanup(setattr, cfg, "_session_key", session)
        cfg.ENV_FILE = env
        env.write_text("LAIN=1\nOPENROUTER_API_KEY=lama\n", encoding="utf-8")
        key, send = "sk-or-v1-" + "a1" * 20, lambda **b: self.web.post("/api/key", json=b)
        r = send(key=key, remember=False)
        self.assertEqual((r.json()["key_set"], cfg.api_key()), (True, key))
        self.assertNotIn(key, r.text)
        self.assertNotIn(key, env.read_text())
        send(key=key[:-1] + "Z", remember=True)
        self.assertEqual(env.read_text(), f"LAIN=1\nOPENROUTER_API_KEY={key[:-1]}Z\n")
        self.assertEqual(cfg.api_key(), key[:-1] + "Z")
        for bad in ("pendek", key + "\nX=1", key + " #"):
            self.assertEqual(send(key=bad, remember=True).status_code, 200 if bad.strip() == key else 400)
        send(key="")
        self.assertEqual(env.read_text(), "LAIN=1\n")
        self.assertEqual(TestClient(web.app, base_url="http://127.0.0.1").post("/api/key", json={"key": key}).status_code, 403)

    def test_run_without_model_choice_uses_defaults(self):
        self.assertEqual(runs.pairing_of({}), "semua")
        self.assertEqual(runs.models_of({}), cfg.DEFAULTS | {"wakil": "deepseek"})

    def test_catalog_matches_research_settings(self):
        self.assertEqual({k: {f: m[f] for f in ("model", "tag", "params")} for k, m in cfg.CATALOG.items()}, REFERENCE["models"])

    def test_cleaning_matches_research(self):
        """Kolom mentah yang dibersihkan di sini harus sama dengan review_text_clean_bebas pada riset, kecuali label yang memang ditambahkan."""
        rows = table(DATA / "ulasan_30.csv")
        source = [{"review_id": r["review_id"], "text": r["review_text"].replace("\r\n", "\n"), "follow_up": r["follow_up_text"].replace("\r\n", "\n"),
                   "days": r["follow_up_after_days"]} for r in rows]
        affected = set()
        more = re.compile(rf"^\s*(?:{'|'.join(cleaning.MORE_LABELS)})\s*:", re.I | re.M)
        for r, s, c in zip(rows, source, cleaning.clean(source)):
            changed = bool(more.search(s["text"] + "\n" + s["follow_up"]))
            if changed:
                affected.add(r["review_id"])
            else:
                self.assertEqual((c["teks_dianalisis"], c["status"]), (r["review_text_clean_bebas"], "dipakai"), r["review_id"])
        self.assertEqual(affected, {"21293201629"})      # "Konsistensi Kualitas:" lolos dari pembersih riset

    def test_cleaning_stage(self):
        text = 'id,isi,lanjutan,hari\nA,"Kualitas:bagus\nsol dalam empuk:empuk\nCatatan: solnya kotor",jebol,14\nB,"Warna:putih\nBau:wangi",,\n' + "".join(f"C{n},rapi,,\n" for n in range(18)) + "C1,rapi,,\nD,,,\n"
        form = {"text_column": "isi", "id_column": "id", "follow_up_column": "lanjutan", "days_column": "hari"}
        send = lambda **o: self.web.post("/api/clean-preview", files={"file": ("u.csv", text.encode())}, data=form | o).json()
        got = send()
        self.assertEqual({k: got[k] for k in ("rows", "used", "empty", "duplicate", "only_template", "template_lines")},
                         {"rows": 22, "used": 20, "empty": 1, "duplicate": 1, "only_template": 0, "template_lines": 3})
        self.assertEqual({x["label"] for x in got["unknown_labels"]}, {"catatan", "bau"})
        self.assertEqual(send(extra_labels="Bau:")["only_template"], 1)
        self.assertEqual(send(strip_template="false")["template_lines"], 0)
        run_id = self.create(text, **form, extra_labels="bau")
        rows = {r["review_id"]: r for r in reversed(self.web.get(f"/api/runs/{run_id}/stage/pembersihan").json())}
        self.assertEqual(rows["A"]["teks_dianalisis"], "Ulasan utama: Catatan: solnya kotor Ulasan lanjutan setelah 14 hari: jebol")
        self.assertEqual((rows["B"]["status"], rows["D"]["status"]), ("hanya isian template", "teks kosong"))
        self.assertEqual(self.web.get(f"/api/runs/{run_id}").json()["reviews"], 19)

    def test_flattened_template_is_rejected(self):
        flat = "isi\n" + "Kualitas:bagus Desain:keren barang sudah sampai\n" * 5
        r = self.web.post("/api/runs", files={"file": ("u.csv", flat.encode())}, data={"product": "x", "text_column": "isi"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("review_text", r.json()["detail"])

    def test_no_requirements_found(self):
        state = self.start(self.create("teks\nbagus\nmantap\n", text_column="teks", id_column=""))
        self.assertEqual(state["status"], "done", state)
        self.assertEqual(self.web.get(f"/api/runs/{state['id']}/results").json()["rows"], [])
        self.assertEqual(self.web.get(f"/api/runs/{state['id']}/excel").status_code, 200)
        self.assertEqual(self.web.get(f"/api/runs/{state['id']}/all").status_code, 200)

    def test_requests_are_guarded(self):
        self.assertEqual(TestClient(web.app, base_url="http://127.0.0.1").post("/api/test-connection").status_code, 403)
        self.assertEqual(TestClient(web.app, base_url="http://jahat.example", headers=H).get("/api/runs").status_code, 400)
        evil = io.BytesIO()
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("../../jahat.json", "{}")
        self.assertEqual(self.web.post("/api/import", files={"file": ("x.zip", evil.getvalue())}).status_code, 400)
        for form in ({"text_column": "tidak ada"}, {"product": " "}, {"id_column": "rating"}):
            r = self.web.post("/api/runs", files={"file": ("u.csv", self.dataset().encode())},
                              data={"product": "x", "text_column": "review_text", "id_column": "review_id"} | form)
            self.assertEqual(r.status_code, 400)


class RulesTest(unittest.TestCase):
    def test_prompts_and_schemas_match_research(self):
        for stage in cfg.STAGES:
            self.assertEqual(llm.SCHEMAS[stage], REFERENCE["schema"][stage])
            self.assertEqual(runs.sha(llm.prompt_text(stage).strip()), REFERENCE["prompt_sha256"][stage])

    def test_quotes_must_be_literal(self):
        self.assertEqual(stages.literal_quote("jahitan  RAPI", "Wah jahitan\nrapi."), "jahitan\nrapi")
        for quote in ("jahitan bagus", "", "  "):
            with self.assertRaises(ValueError):
                stages.literal_quote(quote, "jahitan rapi")

    def test_chain_of_equivalents_is_not_merged(self):
        c = [{"id_candidate": i} for i in "ABCD"]
        eq = [{"id_cr_a": a, "id_cr_b": b, "relation": "equivalent"} for a, b in ("AB", "BC")]
        groups, conflicts = stages.group_equivalents(c, eq)
        self.assertEqual(list(groups.values()), [["A", "B"], ["C"], ["D"]])
        self.assertEqual(len(conflicts), 1)

    def test_no_candidate_limit(self):
        c = [{"id_candidate": f"P{i:04d}"} for i in range(300)]
        pairs = stages.make_pairs(c)
        self.assertEqual(sorted(p for b in stages.pair_batches(pairs) for p in b), sorted(pairs))
        self.assertEqual(len(pairs), 44850)

    def test_placeholder_inside_review_is_untouched(self):
        self.assertIn("{blok_cr} ok", llm.fill("polaritas", nama_produk="x", blok_ulasan="{blok_cr} ok", blok_cr="ISI"))

    def test_all_token_counts_are_recorded(self):
        usage = {"prompt_tokens": 1000, "completion_tokens": 700, "cost": 0.01, "prompt_tokens_details": {"cached_tokens": 640},
                 "completion_tokens_details": {"reasoning_tokens": 600}}
        body = {"model": "m", "provider": "p", "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}], "usage": usage}
        old = httpx.post, cfg.api_key
        httpx.post, cfg.api_key = lambda *_, **__: httpx.Response(200, json=body), lambda: "uji"
        try:
            info = llm.send("relasi", "p", cfg.CATALOG["deepseek"])[1]
        finally:
            httpx.post, cfg.api_key = old
        self.assertEqual([info[k] for k in ("input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens", "cost_usd")], [1000, 640, 700, 600, 0.01])

    def test_embedding_request(self):
        size, sent = cfg.EMBEDDING["dimensions"], {}
        body = {"model": "text-embedding-3-large", "data": [{"index": 1, "embedding": [2.0] * size}, {"index": 0, "embedding": [1.0] * size}], "usage": {"prompt_tokens": 1000, "total_tokens": 1000}}
        old = httpx.post, cfg.api_key

        def post(url, json, **_):
            sent.update(json, url=url)
            return httpx.Response(200, json=body)
        httpx.post, cfg.api_key, log = post, lambda: "uji", []
        try:
            vectors = llm.embed(["a", "b"], log.append, lambda: False)
        finally:
            httpx.post, cfg.api_key = old
        self.assertEqual([v[0] for v in vectors], [1.0, 2.0])
        self.assertEqual((sent["url"], sent["model"], sent["input"], sent["provider"]),
                         ("https://openrouter.ai/api/v1/embeddings", "openai/text-embedding-3-large", ["a", "b"], {"order": ["openai"], "allow_fallbacks": False}))
        self.assertAlmostEqual(log[0]["cost_usd"], 0.00013)

    def test_transient_error_is_retried(self):
        answers = [httpx.ConnectError("putus"), ("bukan json", {}), ('{"hasil": []}', {})]

        def send(stage, prompt, m):
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a[0], {"model": m["model"], "provider": m["provider"]}
        old, sleep, log = llm.send, time.sleep, []
        llm.send, time.sleep = send, lambda _: None
        try:
            self.assertEqual(llm.call("wakil", "p", lambda o: o["hasil"], log.append, lambda: False, cfg.CATALOG["deepseek"]), [])
        finally:
            llm.send, time.sleep = old, sleep
        self.assertEqual([bool(x["error"]) for x in log], [True, True, False])


if __name__ == "__main__":
    unittest.main()
