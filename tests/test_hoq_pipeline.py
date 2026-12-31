"""Pipeline HoQ diuji ujung ke ujung dengan dokumen sintetis dan jawaban model tiruan. Tidak memanggil API."""
import io
import json
import re
import shutil
import tempfile
import threading
import unittest
import zipfile
import zlib
from collections import Counter
from contextlib import redirect_stdout
from itertools import product
from pathlib import Path

import docx
import numpy as np

from backend import config as cfg, llm, runs
from backend.hoq import cli, documents, ec, engine, evidence, history, mapping, pilot, pipeline, priority, products, prompting, retrieval, roof

DATA = Path(__file__).resolve().parent / "data" / "hoq"
FIXED, GOJEK = "20261230-161719-47fe87", "20261230-162910-f2a120"
COOL, MOTOR = "MP0004", "MP0007"
FILLER = " ".join(f"filler{n}" for n in range(40))
AIRFLOW = "Higher airflow rate was the dominant factor in lowering room temperature."
POWER = "Increasing motor power raised the airflow rate of the fan."
NOISE = "Fan speed had no significant effect on tank volume."


def pdf(*pages):
    """PDF kecil dengan teks yang dapat dibaca."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, text in enumerate(pages):
        words = text.split()
        lines = "".join(f"({' '.join(words[k:k + 10])}) Tj T* " for k in range(0, len(words), 10))
        stream = f"BT /F1 9 Tf 12 TL 40 760 Td {lines}ET"
        objects += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>", f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    out, at = b"%PDF-1.4\n", []
    for n, o in enumerate(objects, 1):
        at.append(len(out))
        out += f"{n} 0 obj\n{o}\nendobj\n".encode()
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{a:010d} 00000 n \n".encode() for a in at)
    return out + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()


def word(*blocks):
    d = docx.Document()
    for b in blocks:
        if isinstance(b, list):
            t = d.add_table(0, len(b[0]))
            for row in b:
                for c, v in zip(t.add_row().cells, row):
                    c.text = v
        elif b.startswith("# "):
            d.add_heading(b[2:])
        else:
            d.add_paragraph(b)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def new_ec(name, unit, chunk, quote, **extra):
    return {"ec_name": name, "ec_definition": f"Nilai {name}", "measurement_object": "kipas", "measurement_condition": "", "unit": unit, "scale_orientation": "searah", "chunk_id": chunk, "quotes": [quote],
            "evidence_type": "mendukung", "abstraction_note": "", "rationale": "uji"} | extra


class Model:
    """Model tiruan. Skor dan arah ditentukan nama EC, jadi hasil akhirnya dapat dihitung dengan tangan."""

    def __init__(self):
        self.calls, self.texts, self.break_item, self.lock, self.no_mechanism = Counter(), Counter(), None, threading.Lock(), False

    def embed(self, texts):
        out = []
        for t in texts:
            self.texts[t] += 1
            v = np.zeros(cfg.EMBEDDING["dimensions"])
            for w in re.findall(r"\w+", t.lower()):
                v[zlib.crc32(w.encode()) % len(v)] += 1
            out.append(v.tolist())
        return out, {"model": "text-embedding-3-large", "provider": "OpenAI", "input_tokens": 1, "cost_usd": 0.001}

    def send(self, stage, prompt, m):
        with self.lock:
            self.calls[stage] += 1
        chunks = dict(re.findall(r'<chunk id="(.+?)">\n(.*?)\n</chunk>', prompt, re.S))
        at = lambda quote: next((c for c, t in chunks.items() if quote in t), "")
        if self.break_item and self.break_item in prompt:
            answer = {"rusak": 1}
        elif stage == "ekstraksi_ec":
            if "mendinginkan ruangan" in prompt:
                ecs = [new_ec("laju aliran udara", "m3/jam", at(AIRFLOW), AIRFLOW), new_ec("volume tangki", "liter", at(NOISE), NOISE), new_ec("karangan", "x", at(AIRFLOW), "kalimat yang tidak ada")]
            else:
                ecs = [new_ec("daya motor", "watt", at(POWER), POWER), new_ec("debit udara kipas", "CFM", at(POWER), POWER), new_ec("Laju  Aliran Udara", "m3/jam", at(AIRFLOW), AIRFLOW, ec_definition="nilai laju aliran udara")]
            answer = {"status": "proposed", "unknown_reason": "", "ecs": ecs}
        elif stage == "relasi_ec":
            rows = [json.loads(x) for x in prompt.splitlines() if x.startswith('{"pair_id"')]
            air = lambda t: "aliran udara" in t.lower() or "debit udara" in t
            answer = {"labels": [{k: r[k] for k in ("pair_id", "ec_a", "ec_b")} | {"relation": "equivalent" if air(r["teks_a"]) and air(r["teks_b"]) else "not_equivalent", "reason": "uji"} for r in rows]}
        elif stage == "wakil_ec":
            answer = {"choices": [{"group_id": g["group_id"], "representative_id": g["anggota"][0]["id"], "reason": "uji"} for g in (json.loads(x) for x in prompt.splitlines() if x.startswith('{"group_id"'))]}
        elif stage == "joint":
            cool, name = "mendinginkan ruangan" in prompt.split("ENGINEERING")[0], prompt.split("(EC):\n")[1].split(" [")[0].lower()
            score, quote, direction = {("laju aliran udara", True): ("9", AIRFLOW, "↑"), ("laju aliran udara", False): ("3", POWER, "↑"), ("daya motor", True): ("N/A", "", "?"),
                                       ("daya motor", False): ("9", POWER, "↑"), ("volume tangki", True): ("0", NOISE, "?"), ("volume tangki", False): ("0", NOISE, "?")}[name, cool]
            gone = score == "N/A"
            answer = {"mechanism": "", "relationship": {"score": score, "evidence_type": "tidak_ada" if gone else "membantah" if score == "0" else "mendukung", "outcome_type": "tidak_ada" if gone else "proksi",
                                                        "evidence_path": "tidak_ada" if gone else "langsung", "chunk_id": at(quote) if quote else "", "quotes": [quote] if quote else [], "rationale": "uji"},
                      "direction": {"value": direction, "range_condition": "", "chunk_id": at(quote) if direction != "?" else "", "quotes": [quote] if direction != "?" else [], "rationale": "uji"}}
        elif stage == "usulan_nol":
            answer = {"direct_path": "dicari", "indirect_path": "dicari", "status": "tidak_ada_mekanisme" if self.no_mechanism else "mungkin_ada", "reason": "uji"}
        else:
            a, b = (prompt.split(f"EC {x}:\n")[1].split(" [")[0].lower() for x in "AB")
            hit = {a, b} == {"laju aliran udara", "daya motor"}
            answer = {"technical_correlation": "+" if hit else "?", "condition": "", "chunk_id": at(POWER) if hit else "", "quotes": [POWER] if hit else [], "rationale": "uji"}
        return json.dumps(answer, ensure_ascii=False), {"model": m["model"], "provider": m["provider"], "finish_reason": "stop", "input_tokens": 100, "cached_tokens": 40, "output_tokens": 20, "reasoning_tokens": 5, "cost_usd": 0.002}


class PipelineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.model = Model()
        for obj, name, value in ((cfg, "DATA", Path(tmp.name) / "data"), (cfg, "HISTORY", Path(tmp.name) / "riwayat"), (llm, "send", self.model.send), (llm, "send_embedding", self.model.embed), (pipeline, "allow_draft_prompts", True)):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)
        shutil.copytree(DATA, cfg.HISTORY)
        runs.sync_history()
        self.product = products.create("Air Cooler")["product_id"]
        products.add_document(self.product, "kipas.pdf", pdf(f"{AIRFLOW} {FILLER}", f"{POWER} {FILLER} motor"), title="Studi kipas", source_type="journal_article")
        products.add_document(self.product, "tangki.docx", word("# Tangki", f"{NOISE} {FILLER} tangki"))
        self.id = pipeline.create(self.product, FIXED)

    def start(self, module, refs=None, **options):
        return pipeline.start(self.id, module, refs, approved_calls=pipeline.estimate(self.id, module, refs or {})["calls"], **options)

    def full(self):
        e = self.start("ec")["module_run_id"]
        m = self.start("mapping", {"ec": e})["module_run_id"]
        return e, m, self.start("roof", {"ec": e, "mapping": m})["module_run_id"], self.start("priority", {"mapping": m})["module_run_id"]

    def test_whole_house(self):
        e, m, r, p = self.full()
        out = lambda run, name: engine.output(self.id, run, name)
        found = out(e, "candidates")
        self.assertEqual([(c["ec_name"], c["status"], c["issues"]) for c in found if c["status"] == "ditolak"], [("karangan", "ditolak", ["kutipan tidak ditemukan di chunk"])])
        master = {x["ec_name"]: x for x in out(e, "master_ec")}
        self.assertEqual(set(master), {"laju aliran udara", "daya motor", "volume tangki"})
        air = master["laju aliran udara"]
        self.assertEqual((air["origin_cr_ids"], len(air["candidate_ids"]), len(air["member_ids"])), ([COOL, MOTOR], 3, 2))      # identik + setara; semua evidence dipertahankan
        self.assertEqual((air["evidence"][0]["doc_id"], air["evidence"][0]["page"], air["evidence"][0]["quotes"]), ("D01", 1, [AIRFLOW]))
        self.assertEqual(master["volume tangki"]["evidence"][0]["section"], "Tangki")

        cells = {(c["cr_id"], c["ec_id"]): c for c in out(m, "cells")}
        self.assertEqual(len(cells), 6)
        ids = {n: x["ec_id"] for n, x in master.items()}
        tank, motor = cells[COOL, ids["volume tangki"]], cells[COOL, ids["daya motor"]]
        self.assertEqual((tank["score"], tank["direction"], motor["score"], motor["direction"]), ("0", None, "N/A", None))
        self.assertIn("bukti proksi", cells[COOL, ids["laju aliran udara"]]["flags"][0])
        self.assertEqual((tank["flags"], next(x["counts"]["proxy"] for x in pipeline.module_runs(self.id) if x["module"] == "mapping")), ([], 3))
        sent = {x["item"]: set() for x in out(m, "retrieval")}
        for x in out(m, "retrieval"):
            sent[x["item"]].add(x["chunk_id"])
        self.assertTrue(all({v["chunk_id"] for v in x["evidence"]} <= sent[f"{c}_{x['ec_id']}"] for x in master.values() for c in (COOL, MOTOR)))      # evidence asal EC selalu ikut
        self.assertEqual({d["ec_id"]: d["direction"] for d in out(m, "ec_directions")}, {ids["laju aliran udara"]: "↑", ids["daya motor"]: "↑", ids["volume tangki"]: "?"})
        self.assertEqual(Counter(x["design_interaction"] for x in out(r, "pairs")), {"synergy": 1, "unknown": 2})

        weight = {c["cr_id"]: c["opportunity_score"] for c in runs.read_json(engine.analysis_folder(self.id) / "cr.json")["items"]}
        rows = {x["ec_id"]: x for x in out(p, "priority")["rows"]}
        a, t, d = (rows[ids[n]] for n in ("laju aliran udara", "volume tangki", "daya motor"))
        self.assertAlmostEqual(a["absolute"], 9 * weight[COOL] + 3 * weight[MOTOR])
        self.assertEqual((a["rank"], a["relative"], t["rank"], t["absolute"], t["coverage"]), (1, 1.0, 2, 0, 1.0))
        self.assertEqual((d["rank"], d["relative"], d["missing_cr_ids"]), (None, None, [COOL]))
        self.assertAlmostEqual(d["coverage"], weight[MOTOR] / sum(weight.values()))

    def test_lineage_and_log(self):
        e, m, r, p = self.full()
        manifest = {x["module_run_id"]: x for x in pipeline.module_runs(self.id)}
        self.assertEqual([(i["module"], i["run_id"], i["output_version"]) for i in manifest[p]["inputs"]], [("cr", FIXED, "terkoreksi"), ("ec", e, "otomatis"), ("mapping", m, "otomatis")])
        self.assertTrue(manifest[p]["human_input"])      # koreksi di Modul 1 tetap terlihat di modul terakhir
        self.assertEqual(manifest[e]["collection_version"], products.snapshot(self.product))
        rows = [x for i in (e, m, r, p) for x in engine.read_log(engine.run_folder(self.id, i))]
        for x in rows:
            self.assertTrue(x["started"] or x["cache"] == "hit", x)
            if x["kind"] == "llm" and x["cache"] == "miss":
                self.assertEqual((x["total_tokens"], x["cached_tokens"], x["prompt_version"]), (120, 40, prompting.VERSIONS[x["substage"]]))
            if x["kind"] == "deterministic":
                self.assertEqual((x["model"], x["prompt_version"], x["total_tokens"], x["cost_usd"], x["algorithm"]), (None, None, None, None, engine.ALGORITHM_VERSION))
        self.assertTrue({"exact_deduplication", "pengelompokan", "agregasi_arah", "interaksi_desain", "technical_prioritization", "indeks", "retrieval"} <= {x["substage"] for x in rows})
        self.assertAlmostEqual(pipeline.average_cost("joint", cfg.CATALOG["deepseek"]["model"]), 0.002)

    def test_nothing_is_sent_without_approval(self):
        with self.assertRaisesRegex(runs.UserError, "2 panggilan"):
            pipeline.start(self.id, "ec")
        pipeline.allow_draft_prompts = False
        old, prompting.APPROVED = prompting.APPROVED, {}      # seolah-olah belum ada prompt yang disetujui
        self.addCleanup(setattr, prompting, "APPROVED", old)
        with self.assertRaisesRegex(runs.UserError, "belum disetujui"):
            self.start("ec")
        self.assertEqual((self.model.calls, self.model.texts), (Counter(), Counter()))

    def test_failed_run_resumes_without_paying_twice(self):
        e = self.start("ec")["module_run_id"]
        self.model.break_item = "CR):\nKapasitas motor memadai untuk performa kipas\n\nENGINEERING CHARACTERISTIC (EC):\ndaya motor"
        with self.assertRaisesRegex(runs.UserError, "1 dari 6"):
            self.start("mapping", {"ec": e})
        before, self.model.break_item = self.model.calls["joint"], None
        m = self.start("mapping", {"ec": e})
        self.assertEqual((m["status"], self.model.calls["joint"] - before), ("done", 1))
        self.assertEqual(len([x for x in pipeline.module_runs(self.id) if x["module"] == "mapping"]), 1)
        log = engine.read_log(engine.run_folder(self.id, m["module_run_id"]))
        self.assertEqual(Counter((x["trigger"], x["cache"]) for x in log if x["substage"] == "joint" and x["status"] == "ok"), {("first_run", "miss"): 5, ("resume", "hit"): 5, ("resume", "miss"): 1})

    def test_stop_and_continue(self):
        stop = threading.Event()
        stop.set()
        self.assertEqual(self.start("ec", stop=stop)["status"], "stopped")
        self.assertEqual(self.start("ec")["status"], "done")

    def test_cache_can_be_skipped_for_repeatability(self):
        self.start("ec")
        before, vectors = self.model.calls["ekstraksi_ec"], sum(self.model.texts.values())
        self.start("ec")
        self.assertEqual(self.model.calls["ekstraksi_ec"], before)
        self.start("ec", use_cache=False)
        self.assertEqual((self.model.calls["ekstraksi_ec"], sum(self.model.texts.values())), (before + 2, vectors))

    def test_new_document_keeps_old_analysis(self):
        old = pipeline.get(self.id)["collection_version"]
        self.start("ec")
        products.add_document(self.product, "baru.txt", f"Dokumen baru. {FILLER} baru".encode())
        other = pipeline.create(self.product, FIXED)
        new = pipeline.get(other)["collection_version"]
        self.assertNotEqual(old, new)
        self.assertEqual(len(products.collection(self.product, old)[0]), 2)
        self.id = other
        self.start("ec")
        chunks = [c["text"] for c in products.collection(self.product, new)[1]]
        self.assertEqual({self.model.texts[t] for t in chunks}, {1})      # hanya dokumen baru yang di-embedding
        products.add_document(self.product, "kipas2.pdf", pdf(f"Revisi. {AIRFLOW} {FILLER}"), doc_id="D01")
        self.assertEqual(products.collection(self.product, new)[0]["D01"]["version"], 1)

    def test_sources_are_chosen_explicitly(self):
        with self.assertRaisesRegex(runs.UserError, "Tidak ada kandidat"):
            pipeline.create(self.product, GOJEK)
        e = self.start("ec")["module_run_id"]
        for module, refs in (("mapping", {}), ("roof", {"ec": e}), ("mapping", {"ec": "ec-20260101-000000-abcd"})):
            with self.assertRaises(runs.UserError):
                pipeline.estimate(self.id, module, refs)
        m = self.start("mapping", {"ec": e})["module_run_id"]
        with self.assertRaisesRegex(runs.UserError, "dibuat dari EC"):
            pipeline.estimate(self.id, "roof", {"ec": self.start("ec")["module_run_id"], "mapping": m})

    def test_results_travel_without_documents(self):
        e, m, r, p = self.full()
        files = sorted((cfg.HISTORY / "hoq").glob("*.zip"))
        self.assertEqual(len(files), 4)
        text = "".join(z.read(n).decode() for f in files for z in [zipfile.ZipFile(f)] for n in z.namelist())
        self.assertIn(AIRFLOW, text)      # kutipan bukti ikut
        self.assertNotIn("filler", text)      # isi dokumen tidak
        before = {x["module_run_id"]: x for x in pipeline.module_runs(self.id)}
        result = engine.output(self.id, p, "priority")
        shutil.rmtree(cfg.DATA)      # komputer lain: hanya riwayat/ yang ada
        (cfg.HISTORY / "hoq" / f"H-20260101-000000-abcd__{e}.zip").write_bytes(files[0].read_bytes())      # nama tidak cocok dengan isi
        with redirect_stdout(io.StringIO()) as said:
            history.sync()
        self.assertIn("dilewati", said.getvalue())
        self.assertEqual(({x["module_run_id"]: x for x in pipeline.module_runs(self.id)}, engine.output(self.id, p, "priority")), (before, result))
        self.assertFalse((cfg.DATA / "produk").exists() or (cfg.DATA / "hoq" / "H-20260101-000000-abcd").exists())
        with redirect_stdout(io.StringIO()):
            cli.main(["lihat", self.id])

    def test_guided_run(self):
        folder = Path(self.model_folder())
        text, answers = io.StringIO(), []
        ask = lambda q: answers.append(q) or len(answers) != 2      # tolak di modul kedua
        with redirect_stdout(text):
            i = pilot.prepare("Kipas Uji", folder, FIXED, folder / "inventaris.csv")
            self.assertFalse(pilot.run(i, ask))
        before = self.model.calls.copy()
        self.assertEqual((before["ekstraksi_ec"], before["joint"]), (2, 0))
        with redirect_stdout(text):
            self.assertEqual(pilot.prepare("Kipas Uji", folder, FIXED), i)      # diulang: analisis dan EC yang sama dipakai lagi
            self.assertTrue(pilot.run(i, lambda q: True))
        self.assertEqual((self.model.calls["ekstraksi_ec"], self.model.calls["joint"], self.model.calls["atap"]), (2, 6, 3))
        product = next(p for p in products.list_products() if p["name"] == "Kipas Uji")
        self.assertEqual([(len(d["versions"]), d["versions"][0]["title"]) for d in product["documents"]], [(1, "Studi kipas"), (1, "tangki")])
        z = zipfile.ZipFile(pilot.archive(i))
        self.assertFalse([n for n in z.namelist() if "cache" in n or "prompt_" in n])
        self.assertNotIn("filler20 filler21", "".join(z.read(n).decode() for n in z.namelist()))      # potongan dokumen tidak ikut
        self.assertIn("rusak.pdf dilewati", text.getvalue())

    def model_folder(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, data in (("kipas.pdf", pdf(f"{AIRFLOW} {FILLER}", f"{POWER} {FILLER} motor")), ("tangki.docx", word("# Tangki", f"{NOISE} {FILLER} tangki")), ("rusak.pdf", b"x"), ("catatan.md", b"x"),
                           ("inventaris.csv", b"doc_id,title,source_type,file_name\nX,Studi kipas,journal_article,kipas.pdf\n")):
            Path(tmp.name, name).write_bytes(data)
        return tmp.name

    def test_command_line(self):
        text = io.StringIO()
        with redirect_stdout(text):
            cli.main(["jalankan", self.id, "ec"])
            self.assertEqual(self.model.calls, Counter())
            cli.main(["jalankan", self.id, "ec", "--setuju", "2"])
            e = pipeline.module_runs(self.id)[0]["module_run_id"]
            cli.main(["jalankan", self.id, "mapping", "--ec", e, "--setuju", "6"])
            m = pipeline.module_runs(self.id)[1]["module_run_id"]
            cli.main(["jalankan", self.id, "priority", "--mapping", m])
            cli.main(["lihat", self.id])
        self.assertIn("belum dapat diperingkat", text.getvalue())
        self.assertIn("--setuju 2", text.getvalue())


class DocumentsTest(unittest.TestCase):
    def test_pdf_pages_and_scans(self):
        got = documents.read("a.pdf", pdf(" ".join(f"w{n}" for n in range(300)), "gambar"))
        self.assertEqual([(c["page"], len(c["text"].split())) for c in got["chunks"]], [(1, 200), (1, 140)])
        self.assertIn("1 dari 2 halaman", got["warnings"][0])
        with self.assertRaisesRegex(runs.UserError, "hasil pindai"):
            documents.read("a.pdf", pdf("gambar"))

    def test_word_keeps_tables_and_location(self):
        got = documents.read("a.docx", word("# Spesifikasi", "Kalimat pembuka.", [["Daya", "80 watt"], ["Tangki", "6 liter"]]))["chunks"]
        self.assertEqual((len(got), got[0]["section"], got[0]["paragraphs"]), (1, "Spesifikasi", [1, 4]))
        self.assertIn("Daya | 80 watt", got[0]["text"])
        self.assertEqual(documents.locator(got[0]), "bagian Spesifikasi, paragraf 1–4")

    def test_unsupported_files(self):
        for name, data in (("a.doc", b"x"), ("a.xlsx", b"x"), ("a.docx", b"x"), ("a.pdf", b"x"), ("a.txt", b"  ")):
            with self.assertRaises(runs.UserError, msg=name):
                documents.read(name, data)


class RulesTest(unittest.TestCase):
    index = type("I", (), {"by_id": {"c1": {"text": "Airflow rises. Noise “drops” slightly.", "doc_id": "D", "doc_version": 1, "page": 1, "section": "", "paragraphs": None}}})()

    def answer(self, score="9", kind="mendukung", quotes=("Airflow rises.",), direction="↑", chunk="c1", turn=("Airflow rises.",), **extra):
        none = score == "N/A"
        return {"mechanism": "", "relationship": {"score": score, "evidence_type": "tidak_ada" if none else kind, "outcome_type": "tidak_ada" if none else "CR", "evidence_path": "tidak_ada" if none else "langsung",
                                                  "chunk_id": "" if none else chunk, "quotes": [] if none else list(quotes), "rationale": ""},
                "direction": {"value": direction, "range_condition": "", "chunk_id": "" if direction == "?" else "c1", "quotes": [] if direction == "?" else list(turn), "rationale": ""} | extra}

    def test_joint_judgement(self):
        for a, want in ((self.answer(), ("9", "↑")), (self.answer(quotes=["noise 'drops' SLIGHTLY."]), ("9", "↑")), (self.answer(quotes=["karangan"]), ("N/A", None)), (self.answer(chunk="c2"), ("N/A", None)),
                        (self.answer(turn=["karangan"]), ("9", "?")), (self.answer(direction="◇"), ("9", "?")), (self.answer(direction="◇", range_condition="20 C"), ("9", "◇")), (self.answer(direction="?"), ("9", "?")),
                        (self.answer("0", "membantah", direction="?"), ("0", None)), (self.answer("0", direction="?"), ("N/A", None)), (self.answer("3", "membantah"), ("N/A", None)), (self.answer("N/A", direction="?"), ("N/A", None)),
                        (self.answer("N/A", direction="↑"), ("N/A", None)), (self.answer(quotes=["Airflow rises. slightly."]), ("N/A", None)), (self.answer(quotes=["Airflow rises.", "slightly."]), ("9", "↑"))):
            got = mapping.judge(a, ["c1"], self.index)
            self.assertEqual((got["score"], got["direction"]), want, got)

    def test_direction_aggregation(self):
        for values, want in ((["↑", "↑"], "↑"), (["↑", "?", None], "↑"), (["↑", "↓"], "conflict"), (["◇", "↑"], "conflict"), (["◇"], "◇"), (["?", None], "?"), ([], "?")):
            self.assertEqual(mapping.aggregate([{"ec_id": "E", "cr_id": str(n), "direction": v} for n, v in enumerate(values)], ["E"])[0]["direction"], want, values)

    def test_design_interaction_table(self):
        want = {("+", "↑", "↑"): "synergy", ("+", "↓", "↓"): "synergy", ("+", "↑", "↓"): "trade_off", ("+", "↓", "↑"): "trade_off", ("-", "↑", "↑"): "trade_off", ("-", "↓", "↓"): "trade_off", ("-", "↑", "↓"): "synergy", ("-", "↓", "↑"): "synergy"}
        for sign, a, b in product(("+", "-", "0", "?"), *[("↑", "↓", "◇", "conflict", "?")] * 2):
            self.assertEqual(roof.interaction(sign, a, b)[0], "no_interaction" if sign == "0" else want.get((sign, a, b), "unknown"), (sign, a, b))

    def rank(self, scores, weights=(1.4, 0.2)):
        crs = [{"cr_id": f"R{n}", "opportunity_score": w} for n, w in enumerate(weights)]
        return priority.calculate(crs, list(scores), [{"cr_id": f"R{n}", "ec_id": e, "score": s} for e, row in scores.items() for n, s in enumerate(row)])

    def test_priority(self):
        got = self.rank({"A": ["9", "0"], "B": ["3", "9"], "C": ["9", "N/A"], "D": ["N/A", "N/A"], "E": ["9", "0"]})
        rows = {r["ec_id"]: r for r in got["rows"]}
        self.assertEqual({k: r["rank"] for k, r in rows.items()}, {"A": 1, "B": 3, "C": None, "D": None, "E": 1})
        self.assertAlmostEqual(sum(r["relative"] for r in rows.values() if r["rank"]), 1)
        self.assertEqual((round(rows["C"]["absolute"], 6), round(rows["C"]["coverage"], 6), rows["D"]["absolute"], rows["D"]["coverage"]), (12.6, 0.875, None, 0))
        self.assertAlmostEqual(got["cr_weight_share"]["R0"], 0.875)

    def test_priority_without_ranking(self):
        zero, unknown = self.rank({"A": ["0", "0"]}), self.rank({"A": ["9", "N/A"], "B": ["N/A", "3"]})
        self.assertEqual((zero["rows"][0]["absolute"], zero["rows"][0]["rank"], zero["rows"][0]["relative"]), (0, None, None))
        self.assertIn("bernilai 0", zero["note"])
        self.assertEqual([r["rank"] for r in unknown["rows"]], [None, None])
        self.assertIn("Belum ada EC", unknown["note"])
        with self.assertRaises(ValueError):
            priority.calculate([{"cr_id": "R", "opportunity_score": 1}], ["A"], [])

    def test_same_name_is_not_enough_to_merge(self):
        base = {"status": "diterima", "origin_cr_id": "R", "ec_name": "Laju aliran", "ec_definition": "Volume udara per jam", "measurement_object": "kipas", "measurement_condition": "", "unit": "m3/jam", "scale_orientation": "searah"}
        rows = [base | {"ec_candidate_id": f"C{n}"} | x for n, x in enumerate(({}, {"ec_name": "laju  ALIRAN"}, {"measurement_object": "pompa"}, {"ec_definition": "Volume air per jam"}, {"status": "ditolak"}))]
        self.assertEqual([u["candidate_ids"] for u in ec.deduplicate(rows)], [["C0", "C1"], ["C2"], ["C3"]])

    def test_mmr_avoids_repeating_chunks(self):
        i = retrieval.Index.__new__(retrieval.Index)
        i.matrix = np.array([[1, 0, 0], [.999, .0447, 0], [.8, 0, .6]])
        i.chunks = [{"chunk_id": c} for c in "abc"]
        i.position = {c: n for n, c in enumerate("abc")}
        self.assertEqual([h[0] for h in i.mmr(np.array([.958, 0, .287]))], ["a", "c", "b"])
        self.assertEqual([h[0] for h in i.top(np.array([1.0, 0, 0]), 1, ["c", "a"])], ["a", "c"])

    def test_approval_is_tied_to_the_exact_text(self):
        self.assertTrue(prompting.approved("relasi_ec"))
        old = prompting.template
        self.addCleanup(setattr, prompting, "template", old)
        prompting.template = lambda stage: old(stage) + " "
        self.assertFalse(prompting.approved("relasi_ec"))

    def test_prompts_are_general_and_versioned(self):
        for stage in prompting.SCHEMAS:
            text = prompting.template(stage)
            self.assertIn("{nama_produk}", text)
            self.assertNotRegex(text.lower(), "sepatu|kanvas|hipotesis")
        self.assertIn("{cr} tetap", prompting.fill("joint", nama_produk="x", cr="a", ec="b", chunks="{cr} tetap"))
        self.assertEqual(evidence.normalize("Com- pression “A”"), "compression 'a'")


if __name__ == "__main__":
    unittest.main()
