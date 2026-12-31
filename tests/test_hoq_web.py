"""Halaman dokumen teknis dan EC Discovery lewat server web, dengan jawaban model tiruan."""
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import app as web, config as cfg, llm, runs
from backend.hoq import documents, engine, pipeline, products, web as hoq_web
from tests.test_hoq_pipeline import AIRFLOW, DATA, FILLER, FIXED, GOJEK, Model, NOISE, POWER, pdf, word

KIPAS = pdf(f"{AIRFLOW} {FILLER}", f"{POWER} {FILLER} motor")


class WebTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.model = Model()
        for obj, name, value in ((cfg, "DATA", Path(tmp.name) / "data"), (cfg, "HISTORY", Path(tmp.name) / "riwayat"), (cfg, "api_key", lambda: "k"), (pipeline, "allow_draft_prompts", True), (llm, "send", self.model.send), (llm, "send_embedding", self.model.embed)):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)
        shutil.copytree(DATA, cfg.HISTORY)
        runs.sync_history()
        hoq_web._job.clear()
        self.web = TestClient(web.app, base_url="http://127.0.0.1", headers={"X-ANDAL": "1"})

    def get(self, path, code=200):
        r = self.web.get("/api/hoq" + path)
        self.assertEqual(r.status_code, code, r.text[:300])
        return r.json()

    def post(self, path, body=None, code=200, **more):
        r = self.web.post("/api/hoq" + path, **({"json": body or {}} if not more else more))
        self.assertEqual(r.status_code, code, r.text[:300])
        return r.json()

    def ready(self):
        """Produk dengan dua dokumen; mengembalikan product_id."""
        p = self.post(f"/run/{FIXED}/product", {"name": "Air Cooler"})["product"]["product_id"]
        for name, data in (("kipas.pdf", KIPAS), ("tangki.docx", word("# Tangki", f"{NOISE} {FILLER} tangki"))):
            self.post(f"/products/{p}/documents", files={"file": (name, data)}, data={"source_type": "journal_article"})
        return p

    def finish(self):
        for _ in range(200):
            job = self.get(f"/run/{FIXED}")["job"]
            if job["status"] != "running" and not runs._active:
                return job
            time.sleep(0.02)
        self.fail("tidak selesai")

    def test_documents(self):
        first = self.get(f"/run/{FIXED}")
        self.assertEqual((first["product"], first["estimate"], len(first["source"]["items"])), (None, None, 2))
        p = self.ready()
        self.post(f"/run/{FIXED}/product", {"name": "air cooler"}, 400)      # nama yang sama tidak menggandakan produk
        self.assertIn("sudah ada", self.post(f"/products/{p}/documents", code=400, files={"file": ("lain.pdf", KIPAS)})["detail"])
        self.post(f"/products/{p}/documents", code=400, files={"file": ("rusak.pdf", b"%PDF-1.4 rusak")})
        self.post(f"/products/{p}/documents", code=400, files={"file": ("gambar.png", b"x")})
        o = self.get(f"/run/{FIXED}")
        self.assertEqual((o["estimate"]["calls"], o["estimate"]["embedding"]["chunks"], o["estimate"]["average_usd"]["deepseek"]), (2, 3, None))
        self.post(f"/products/{p}/documents/D01", {"title": "Studi kipas", "source_type": "product_listing"})
        self.post(f"/products/{p}/documents/D02", {"active": False})
        o = self.get(f"/run/{FIXED}")
        self.assertEqual(o["estimate"]["embedding"]["chunks"], 2)
        self.assertEqual((o["product"]["documents"][0]["versions"][0]["title"], o["product"]["documents"][0]["versions"][0]["source_type"]), ("Studi kipas", "product_listing"))
        self.assertEqual(self.web.get(f"/api/hoq/products/{p}/documents/D01/1/file").content, KIPAS)
        self.assertEqual(self.web.get(f"/api/hoq/products/{p}/documents/D09/1/file").status_code, 400)
        self.get("/products/P-000000/passage/D01v1_p001_c01", 400)
        self.assertEqual(TestClient(web.app, base_url="http://127.0.0.1").post(f"/api/hoq/run/{FIXED}/ec", json={"approved_calls": 2}).status_code, 403)

    def test_reference_list_is_left_out(self):
        body, refs = " ".join(f"isi{n}" for n in range(120)), "\n".join(f"{n}. Penulis A. Seam strength of fabric. Jurnal {2000 + n};{n}:1-9." for n in range(1, 9))
        read = lambda text, name="a.txt": documents.read(name, text.encode())
        joined = lambda x: " ".join(c["text"] for c in x["chunks"])
        x = read(f"{body}\nREFERENCES\n{refs}\nAppendix A\nlampiran{body}")
        self.assertNotIn("Seam strength", joined(x))
        self.assertIn("lampiranisi0", joined(x))      # lampiran sesudahnya tetap dipakai
        self.assertIn("Seam strength", x["references"]["text"])
        for text in (f"{body}\nReferences\nBab 1 pendahuluan\nBab 2 metode\n{body}",      # daftar isi: tanpa tahun terbitan
                     f"The references 2001 and 2002 were used. {body}",      # kata di dalam kalimat
                     f"isi pendek\nReferences\n{refs}\n{body}"):      # hampir seluruh dokumen: penandanya diragukan
            self.assertIsNone(read(text)["references"], text[:60])
        d = word("# Metode", body, "# Daftar Pustaka", *refs.split("\n"))
        self.assertNotIn("Seam strength", joined(documents.read("a.docx", d)))

        p = self.ready()
        product = products.get(p)      # dokumen dari versi aplikasi lama: belum ada catatan daftar pustaka
        for doc in product["documents"]:
            del doc["versions"][0]["references"]
        runs.write_json(products.folder(p) / "produk.json", product)
        old = products.snapshot(p)
        products.upgrade()
        products.upgrade()      # aman diulang
        self.assertEqual([len(d["versions"]) for d in products.get(p)["documents"]], [2, 2])
        self.assertNotEqual(products.snapshot(p), old)
        self.assertEqual(products.collection(p, old)[1][0]["doc_version"], 1)      # hasil lama tetap menunjuk versi lama
        self.get(f"/products/{p}/documents/D01/2/references", 400)

    def test_run_and_results(self):
        p = self.ready()
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 1}, 400)
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 2, "models": {"ekstraksi_ec": "tidak ada"}}, 400)
        self.assertEqual(sum(self.model.calls.values()), 0)
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 2})
        job = self.finish()
        self.assertEqual(job["status"], "done", job["message"])
        base = f"/analysis/{job['analysis_id']}/ec/{job['module_run_id']}"
        x = self.get(base)
        self.assertEqual((len(x["master_ec"]), x["documents_here"], x["documents"]["D01"]["file_name"]), (3, True, "kipas.pdf"))
        e = next(v for m in x["master_ec"] for v in m["evidence"] if v["quotes"] == [AIRFLOW])
        self.assertIn(AIRFLOW, self.get(f"/products/{p}/passage/{e['chunk_id']}")["text"])
        other = base.replace("/ec/", "/run/")
        log = self.get(other + "/log")["summary"]
        by = {s["substage"]: s for s in log}
        self.assertEqual((by["ekstraksi_ec"]["calls"], by["master_ec"]["calls"], by["master_ec"]["cost_usd"]), (2, None, None))
        self.assertEqual([s["stage"] for s in self.get(other + "/prompts")["stages"]], ["ekstraksi_ec", "relasi_ec", "wakil_ec"])
        for path in (base + "/master_ec.csv", base + "/kandidat_ec.csv", other + "/log.csv"):
            r = self.web.get("/api/hoq" + path)
            self.assertEqual((r.status_code, r.content[:3]), (200, b"\xef\xbb\xbf"))
        self.assertIn(AIRFLOW, self.web.get(f"/api/hoq{base}/master_ec.csv").text)

        calls = sum(self.model.calls.values())
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 2})      # input sama: run lama dipakai, tidak ada salinan
        self.assertEqual((self.finish()["module_run_id"], sum(self.model.calls.values())), (job["module_run_id"], calls))
        shutil.rmtree(cfg.DATA / "produk")      # komputer lain: hasil tetap terbaca, dokumennya tidak ada
        self.assertFalse(self.get(base)["documents_here"])
        self.assertEqual(self.get(f"/run/{FIXED}")["product"], None)

    def test_house(self):
        self.ready()
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 2})
        job = self.finish()
        a = f"/analysis/{job['analysis_id']}"
        base = f"{a}/hoq/{job['module_run_id']}"
        x = self.get(base)
        self.assertEqual((x["steps"]["mapping"]["calls"], x["cells"], x["priority"]), (6, [], None))
        self.get(base + "/figure.png", 400)
        self.post(f"{a}/start/ec", {"approved_calls": 2}, 400)
        self.post(f"{a}/start/mapping", {"approved_calls": 5, "refs": x["steps"]["mapping"]["refs"]}, 400)
        self.post(f"{a}/start/mapping", {"approved_calls": 6, "refs": x["steps"]["mapping"]["refs"]})
        self.assertEqual(self.finish()["status"], "done")
        x = self.get(base)
        self.assertEqual((len(x["cells"]), len(x["priority"]["rows"]), x["pairs"], x["steps"]["roof"]["calls"]), (6, 3, None, 3))      # prioritas langsung menyusul
        self.assertEqual(self.web.get(f"/api/hoq{base}/figure.png").content[:4], b"\x89PNG")      # tanpa atap pun dapat digambar
        self.post(f"{a}/start/roof", {"approved_calls": 3, "refs": x["steps"]["roof"]["refs"]})
        self.assertEqual(self.finish()["status"], "done")
        x = self.get(f"{base}?mapping={x['mapping_run']}")
        self.assertEqual(sorted(p["design_interaction"] for p in x["pairs"]), ["synergy", "unknown", "unknown"])
        self.assertIn(b"<svg", self.web.get(f"/api/hoq{base}/figure.svg").content)
        for table, text in (("hubungan_cr_ec", AIRFLOW), ("atap", POWER), ("prioritas_teknis", "laju aliran udara")):
            self.assertIn(text, self.web.get(f"/api/hoq{base}/{table}.csv").text)
        self.get(f"{base}?mapping=mapping-20260101-000000-abcd", 400)
        for k in ("mapping_run", "roof_run", "priority_run"):
            self.assertTrue(self.get(f"{a}/run/{x[k]}/log")["rows"])
        self.assertEqual([s["stage"] for s in self.get(f"{a}/run/{x['mapping_run']}/prompts")["stages"]], ["joint"])
        shutil.rmtree(cfg.DATA / "produk")      # komputer lain: rumahnya terbaca, tetapi tidak dapat dijalankan lagi
        self.assertEqual(len(self.get(base)["cells"]), 6)
        self.post(f"{a}/start/roof", {"approved_calls": 3, "refs": x["steps"]["roof"]["refs"]}, 400)

    def test_one_job_at_a_time_and_stop(self):
        self.ready()
        hold, real = threading.Event(), llm.send
        self.addCleanup(hold.set)

        def slow(*a):
            hold.wait(5)
            return real(*a)
        llm.send = slow
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 2})
        self.assertIn("berjalan", self.post(f"/run/{FIXED}/ec", {"approved_calls": 2}, 400)["detail"])
        while self.get(f"/run/{FIXED}")["job"]["substage"] != "ekstraksi_ec":
            time.sleep(0.01)
        self.assertIn("Menghentikan", self.post(f"/run/{FIXED}/cancel")["job"]["message"])
        hold.set()
        self.assertEqual(self.finish()["status"], "stopped")
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 2})
        self.assertEqual(self.finish()["status"], "done")
        self.assertEqual(len(pipeline.module_runs(self.get(f"/run/{FIXED}")["current_analysis"])), 1)      # dilanjutkan, bukan run baru

    def test_no_candidates_and_interrupted(self):
        o = self.get(f"/run/{GOJEK}")
        self.assertEqual((o["source"]["status"], bool(o["source"]["reason"])), ("no_candidates", True))
        self.post(f"/run/{GOJEK}/product", {"name": "Gojek"})
        self.post(f"/run/{GOJEK}/ec", {"approved_calls": 0}, 400)
        self.ready()
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 2})
        job = self.finish()
        f = engine.run_folder(job["analysis_id"], job["module_run_id"]) / "manifest.json"
        runs.write_json(f, runs.read_json(f) | {"status": "running"})
        pipeline.recover()
        self.assertEqual(runs.read_json(f)["status"], "stopped")


if __name__ == "__main__":
    unittest.main()
