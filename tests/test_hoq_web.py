"""Halaman dokumen teknis dan EC Discovery lewat server web, dengan jawaban model tiruan."""
import io
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend import app as web, config as cfg, llm, runs
from backend.hoq import documents, engine, history, pipeline, products, review, web as hoq_web
from tests.test_hoq_pipeline import AIRFLOW, COOL, DATA, FILLER, FIXED, GOJEK, Model, NOISE, POWER, pdf, word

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
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 2, "fresh": True})      # dijalankan ulang dari awal: run baru, AI ditanya lagi
        again = self.finish()
        self.assertNotEqual(again["module_run_id"], job["module_run_id"])
        self.assertEqual(self.model.calls["ekstraksi_ec"], 4)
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
        for run, items in ((job["module_run_id"], 2), (x["mapping_run"], 6), (x["roof_run"], 3)):
            found = self.get(f"{a}/run/{run}/retrieval")
            self.assertEqual((len({r["item"] for r in found["rows"]}), set(found["chunks"]) == {r["chunk_id"] for r in found["rows"]}), (items, True))
        for k in ("mapping_run", "roof_run", "priority_run"):
            self.assertTrue(self.get(f"{a}/run/{x[k]}/log")["rows"])
        self.assertEqual([s["stage"] for s in self.get(f"{a}/run/{x['mapping_run']}/prompts")["stages"]], ["joint", "usulan_nol"])
        shutil.rmtree(cfg.DATA / "produk")      # komputer lain: rumahnya terbaca, tetapi tidak dapat dijalankan lagi
        self.assertEqual(len(self.get(base)["cells"]), 6)
        self.post(f"{a}/start/roof", {"approved_calls": 3, "refs": x["steps"]["roof"]["refs"]}, 400)

    def built(self):
        """Rumah lengkap; mengembalikan (alamat analisis, run ec, isi rumah)."""
        self.ready()
        self.post(f"/run/{FIXED}/ec", {"approved_calls": 2})
        job = self.finish()
        a, e = f"/analysis/{job['analysis_id']}", job["module_run_id"]
        for module, calls in (("mapping", 6), ("roof", 3)):
            self.post(f"{a}/start/{module}", {"approved_calls": calls, "refs": self.get(f"{a}/hoq/{e}")["steps"][module]["refs"]})
            self.assertEqual(self.finish()["status"], "done")
        return a, e, self.get(f"{a}/hoq/{e}")

    def test_human_review_of_the_house(self):
        a, e, x = self.built()
        ids = {v["ec_name"]: v["ec_id"] for v in x["ec"]}
        air, power, tank = (ids[n] for n in ("laju aliran udara", "daya motor", "volume tangki"))
        by, m, calls = {"role": "pakar", "info": "uji"}, x["mapping_run"], sum(self.model.calls.values())
        mark = lambda run, key, value, code=200, by=by: self.post(f"{a}/review/{run}/mark", {"key": key, "mark": value, "by": by}, code)
        empty, wrong = f"nol:{COOL}_{power}", f"skor:{COOL}_{air}"
        self.post(f"{a}/review/{m}/corrected", code=400)      # belum ada koreksi
        mark(m, wrong, {"v": "ok"}, 400, by=None)      # penilai wajib dikenal
        mark(m, "skor:X_Y", {"v": "ok"}, 400)
        mark(m, empty, {"v": "no", "score": "N/A", "reason": "pengalaman"}, 400)      # sama dengan jawaban AI
        mark(m, empty, {"v": "no", "score": "9", "reason": "pengalaman", "direction": "↓"}, 400)      # tanpa bukti dokumen: alasan wajib
        mark(m, empty, {"v": "no", "score": "9", "reason": "pengalaman", "why": "pengalaman"}, 400)      # hubungan baru memerlukan arah
        mark(m, empty, {"v": "no", "score": "9", "reason": "pengalaman", "why": "pengalaman", "direction": "↓"})
        mark(m, wrong, {"v": "no", "score": "3", "reason": "rubrik"})
        mark(m, f"arah:{COOL}_{air}", {"v": "ok"})
        mark(m, f"skor:{COOL}_{tank}", {"v": "hm"})
        new = self.post(f"{a}/review/{m}/corrected")["module_run_id"]
        self.assertEqual(self.post(f"{a}/review/{new}/corrected")["module_run_id"], new)      # tanda yang sama tidak menggandakan versi
        y = self.get(f"{a}/hoq/{e}")
        self.assertEqual((y["mapping_run"], sum(self.model.calls.values())), (new, calls))      # tanpa AI
        cell = {(c["cr_id"], c["ec_id"]): c for c in y["cells"]}
        self.assertEqual([(cell[COOL, i]["score"], cell[COOL, i]["direction"], cell[COOL, i]["source"]) for i in (power, air)], [("9", "↓", "human"), ("3", "↑", "document")])
        self.assertIn("tanpa bukti dokumen", " ".join(cell[COOL, power]["flags"]))
        before, after = ({r["ec_id"]: r for r in z["priority"]["rows"]} for z in (x, y))
        self.assertEqual((before[power]["rank"], after[power]["rankable"], after[power]["coverage"]), (None, True, 1.0))
        self.assertLess(after[air]["absolute"], before[air]["absolute"])
        self.assertEqual({d["ec_id"]: d["direction"] for d in y["directions"]}[power], "conflict")      # ↑ dari satu CR, ↓ dari manusia
        pair = lambda z: next(p for p in z["pairs"] if {p["ec_a"], p["ec_b"]} == {air, power})
        self.assertEqual((pair(x)["design_interaction"], pair(y)["design_interaction"]), ("synergy", "unknown"))      # atap ikut dihitung ulang
        self.assertEqual(self.get(f"{a}/hoq/{e}?mapping={m}")["cells"], x["cells"])      # hasil otomatis tidak berubah

        key = f"atap:{pair(x)['ec_a']}_{pair(x)['ec_b']}"
        mark(y["roof_run"], key, {"v": "no", "correlation": "-", "reason": "terbalik"})
        self.post(f"{a}/review/{y['roof_run']}/corrected")
        z = self.get(f"{a}/hoq/{e}")
        self.assertEqual((z["mapping_run"], pair(z)["technical_correlation"], pair(z)["human"]["before"]), (new, "-", "+"))
        auto = self.get(f"{a}/hoq/{e}?roof=otomatis")      # sakelar Automatic
        self.assertEqual((z["roof_corrected"], pair(auto)["technical_correlation"]), (True, "+"))
        self.assertEqual(self.web.get(f"/api/hoq{a}/hoq/{e}/figure.png").status_code, 200)

        v = self.get(f"{a}/evaluation/{e}")
        self.assertEqual({s: (d["ok"], d["no"], d["hm"], d["total"]) for s, d in v["sections"].items()}, {"ec": (0, 0, 0, 4), "grup": (0, 0, 0, 3), "skor": (0, 1, 1, 6), "nol": (0, 1, 0, 1), "arah": (1, 0, 0, 3), "atap": (0, 1, 0, 3)})
        self.assertEqual((v["matrix"][4][0], v["matrix"][0][1], v["roles"]), (0, 1, {"Pakar": 5}))
        book = load_workbook(io.BytesIO(self.web.get(f"/api/hoq{a}/evaluation/{e}/excel").content))
        self.assertEqual(book.sheetnames, ["Ringkasan", "Ekstraksi EC", "Konsolidasi EC", "Skor menurut dokumen", "Sel tanpa bukti", "Arah", "Atap"])

        shutil.rmtree(cfg.DATA)      # komputer lain: pemeriksaan dan versi terkoreksi ikut lewat riwayat/
        history.sync()
        review.sync()
        w = self.get(f"{a}/hoq/{e}")
        self.assertEqual((w["mapping_run"], w["pairs"]), (new, z["pairs"]))
        self.assertEqual(self.get(f"{a}/evaluation/{e}"), v)

    def test_status_and_prompts_before_and_after_running(self):
        path = f"/run/{FIXED}/status"
        self.assertEqual(self.get(path), {"ec": "none", "mapping": "none", "roof": "none"})
        self.assertEqual([s["stage"] for s in self.get("/templates/mapping")["stages"]], ["joint", "usulan_nol"])      # prompt terbaca sebelum run
        self.get("/templates/lain", 400)
        a, e, x = self.built()
        self.assertEqual(self.get(path), {"ec": "done", "mapping": "done", "roof": "done"})
        self.assertTrue(x["steps"]["mapping"]["runs"][0]["current_prompts"])
        f = engine.run_folder(a.split("/")[-1], x["mapping_run"]) / "manifest.json"      # run dari versi sebelum ada usulan 0
        m = runs.read_json(f)
        for k in ("prompts", "models"):
            del m[k]["usulan_nol"]
        runs.write_json(f, m)
        self.assertEqual([s["stage"] for s in self.get(f"{a}/run/{x['mapping_run']}/prompts")["stages"]], ["joint"])
        self.assertFalse(self.get(f"{a}/hoq/{e}")["steps"]["mapping"]["runs"][0]["current_prompts"])
        self.post(f"{a}/review/{e}/mark", {"key": f"ec:{x['ec'][0]['representative_id']}", "mark": {"v": "no", "action": "keluarkan", "reason": "tidak_berlaku"}, "by": {"role": "peneliti"}})
        self.post(f"{a}/review/{e}/corrected")
        self.assertEqual(self.get(path), {"ec": "done", "mapping": "none", "roof": "none"})      # EC baru: mapping-nya belum dijalankan

    def test_zero_proposed_by_reasoning(self):
        self.model.no_mechanism = True
        a, e, x = self.built()
        power = next(v["ec_id"] for v in x["ec"] if v["ec_name"] == "daya motor")
        find = lambda h: next(c for c in h["cells"] if (c["cr_id"], c["ec_id"]) == (COOL, power))
        c, row = find(x), next(r for r in x["priority"]["rows"] if r["ec_id"] == power)
        self.assertEqual((c["score_llm"], c["score"], c["direction"], c["source"], c["zero"], c["relationship_evidence"]), ("N/A", "0", None, "reasoning", "proposed", None))
        self.assertEqual((row["rankable"], x["unreviewed_zero"], x["priority"]["incomplete"], self.model.calls["usulan_nol"]), (True, 1, 0, 1))      # langsung dihitung, tetapi ditandai
        self.assertEqual(self.web.get(f"/api/hoq{a}/hoq/{e}/figure.svg").status_code, 200)
        mark = lambda key, value: self.post(f"{a}/review/{x['mapping_run']}/mark", {"key": key, "mark": value, "by": {"role": "peneliti"}})
        mark(f"skor:{COOL}_{power}", {"v": "ok"})      # AI benar menurut dokumen: tidak mengesahkan nilai 0
        self.assertEqual(self.get(f"{a}/hoq/{e}")["unreviewed_zero"], 1)
        mark(f"nol:{COOL}_{power}", {"v": "ok"})
        y = self.get(f"{a}/hoq/{e}")
        self.assertEqual((y["unreviewed_zero"], find(y)["zero"]), (0, "confirmed"))
        s = self.get(f"{a}/evaluation/{e}")["sections"]
        self.assertEqual((s["skor"]["ok"], s["nol"]["ok"]), (1, 1))
        mark(f"nol:{COOL}_{power}", {"v": "no", "score": "N/A", "reason": "ada_mekanisme", "why": "motor lebih kuat menggerakkan lebih banyak udara"})
        self.post(f"{a}/review/{x['mapping_run']}/corrected")
        z = self.get(f"{a}/hoq/{e}")
        self.assertEqual((find(z)["score"], find(z)["source"], find(z)["human"]["score"]["before"], z["unreviewed_zero"]), ("N/A", "unknown", "0 (usulan AI)", 0))
        self.assertEqual(self.get(f"{a}/evaluation/{e}")["sections"]["skor"]["no"], 0)      # menolak usulan 0 tidak menurunkan persetujuan atas pembacaan dokumen

    def test_human_review_of_ec(self):
        a, e, x = self.built()
        by, ids = {"role": "peneliti"}, {v["ec_name"]: v["ec_id"] for v in x["ec"]}
        air, power, tank = (ids[n] for n in ("laju aliran udara", "daya motor", "volume tangki"))
        mark = lambda run, key, value, code=200: self.post(f"{a}/review/{run}/mark", {"key": key, "mark": value, "by": by}, code)
        mark(x["mapping_run"], f"skor:{COOL}_{power}", {"v": "hm"})
        mark(x["mapping_run"], f"skor:{COOL}_{tank}", {"v": "ok"})
        members = next(v for v in x["ec"] if v["ec_id"] == air)["member_ids"]
        u_power, u_tank = (next(v for v in x["ec"] if v["ec_id"] == i)["representative_id"] for i in (power, tank))
        mark(e, f"ec:{power}", {"v": "ok"}, 400)      # yang dinilai di ekstraksi adalah EC hasil ekstraksi, bukan Master EC
        mark(e, f"grup:{power}", {"v": "no", "reason": "sama"}, 400)
        mark(e, f"grup:{power}", {"v": "no", "into": air, "reason": "sama"})
        joined = self.get(f"{a}/hoq/{self.post(f'{a}/review/{e}/corrected')['module_run_id']}")["ec"]
        self.assertEqual({v["ec_id"]: len(v["member_ids"]) for v in joined}, {air: 3, tank: 1})
        mark(e, f"grup:{power}", None)
        mark(e, f"grup:{air}", {"v": "no", "out": members, "reason": "beda_besaran"}, 400)      # tidak boleh memisah semuanya
        mark(e, f"grup:{air}", {"v": "no", "out": members[1:], "reason": "beda_besaran"})
        mark(e, f"ec:{u_tank}", {"v": "no", "action": "keluarkan", "reason": "tidak_berlaku"})
        tick = lambda ec, value=True, code=200: self.post(f"{a}/review/{e}/finished", {"ec_id": ec, "value": value}, code)
        tick(u_power, code=400)      # belum ditandai
        tick(power, code=400)
        mark(e, f"ec:{u_power}", {"v": "ok"})
        self.assertEqual((tick(u_power)["finished"], tick(u_tank)["finished"], tick(u_tank, False)["finished"]), ([u_power], sorted([u_power, u_tank]), [u_power]))
        self.assertEqual(mark(e, f"ec:{u_power}", None)["finished"], [])
        f = engine.run_folder(a.split("/")[-1], e) / "pemeriksaan.json"      # tanda dari versi lama merujuk Master EC
        old = runs.read_json(f)
        runs.write_json(f, old | {"marks": old["marks"] | {f"ec:{power}": {"v": "ok", "by": by | {"info": ""}}}, "finished": [power]})
        self.assertEqual(self.get(f"{a}/review/{e}")["finished"], [u_power])
        self.assertEqual(self.get(f"{a}/evaluation/{e}")["finished"], 1)
        extra = {"ec_name": "tingkat kebisingan", "ec_definition": "tekanan suara", "measurement_object": "kipas", "unit": "dB", "origin_cr_ids": [COOL]}
        self.post(f"{a}/review/{e}/added", {"items": [extra], "by": by}, 400)      # dasar wajib
        self.post(f"{a}/review/{e}/added", {"items": [extra | {"why": "keluhan umum"}], "by": by})
        new = self.post(f"{a}/review/{e}/corrected")["module_run_id"]
        y = self.get(f"{a}/hoq/{new}")
        got = {v["ec_id"]: v for v in y["ec"]}
        self.assertEqual((set(got), got[power], y["mapping_run"]), ({air, power, "EC04", "EC05"}, next(v for v in x["ec"] if v["ec_id"] == power), None))      # koreksi EC membatalkan penilaian hilir
        self.assertEqual(sorted(got[air]["candidate_ids"] + got["EC04"]["candidate_ids"]), sorted(next(v for v in x["ec"] if v["ec_id"] == air)["candidate_ids"]))
        self.assertEqual((got["EC05"]["ec_name"], got["EC05"]["evidence"]), ("tingkat kebisingan", []))
        self.assertEqual(len(self.get(f"{a}/ec/{new}")["master_ec"]), 4)

        def answer(stage, prompt, m, real=self.model.send):      # model tiruan belum mengenal EC baru
            if stage == "joint" and "(EC):\ntingkat kebisingan" in prompt or stage == "atap" and "tingkat kebisingan [" in prompt:
                self.model.calls["baru"] += 1
                none = {"chunk_id": "", "quotes": [], "rationale": ""}
                a = {"mechanism": "", "relationship": {"score": "N/A", "evidence_type": "tidak_ada", "outcome_type": "tidak_ada", "evidence_path": "tidak_ada", **none}, "direction": {"value": "?", "range_condition": "", **none}} if stage == "joint" else {"technical_correlation": "?", "condition": "", **none}
                return runs.json.dumps(a), {"model": m["model"], "provider": m["provider"], "input_tokens": 1, "output_tokens": 1, "cost_usd": 0}
            self.model.calls["nama"] += "debit udara kipas" in prompt.split("POTONGAN")[0]
            return real(stage, prompt.replace("(EC):\ndebit udara kipas", "(EC):\nlaju aliran udara"), m)
        llm.send = answer
        joint = self.model.calls["joint"]
        self.post(f"{a}/start/mapping", {"approved_calls": 8, "refs": {"ec": new}})
        self.assertEqual(self.finish()["status"], "done", self.finish()["message"])
        self.assertEqual((self.model.calls["joint"] - joint, self.model.calls["baru"]), (2, 2))      # hanya EC yang baru dinilai AI; sisanya dari cache
        marks = self.get(f"{a}/review/{self.get(f'{a}/hoq/{new}')['mapping_run']}")["marks"]
        self.assertEqual({k: (m["v"], m["carried"]) for k, m in marks.items()}, {f"skor:{COOL}_{power}": ("hm", True)})      # tanda ikut untuk sel yang sama persis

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
