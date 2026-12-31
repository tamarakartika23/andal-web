"""Adapter ANDAL → EC diuji dengan run nyata peneliti: air cooler (otomatis dan terkoreksi), sepatu terkoreksi, dan Gojek."""
import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from backend import config as cfg, runs
from backend.hoq import adapter

DATA = Path(__file__).resolve().parent / "data" / "hoq"
AUTO, FIXED, SHOE, GOJEK = "20261230-153542-1f8b3f", "20261230-161719-47fe87", "20261230-145550-b57fd5", "20261230-162910-f2a120"


class AdapterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old = cfg.DATA, cfg.HISTORY
        cfg.DATA, cfg.HISTORY = Path(cls.tmp.name) / "data", Path(cls.tmp.name) / "riwayat"
        shutil.copytree(DATA, cfg.HISTORY)
        runs.sync_history()

    @classmethod
    def tearDownClass(cls):
        cfg.DATA, cfg.HISTORY = cls.old
        cls.tmp.cleanup()

    def test_candidates_match_the_andal_page(self):
        for run_id, n in ((AUTO, 4), (FIXED, 2), (SHOE, 2)):
            data, page = adapter.load(run_id), [r for r in runs.results(run_id)["rows"] if r["selected"]]
            self.assertEqual((data["status"], len(data["items"])), ("ready", n))
            self.assertEqual([(i["cr_id"], i["cr_label"], i["importance"], i["satisfaction"], i["opportunity_score"], i["opportunity_region"], i["ipa_kano_category"], i["review_count"], i["evidence_status"]) for i in data["items"]],
                             [(r["id"], r["cr"], r["importance"], r["satisfaction"], r["opportunity"], r["region"], r["kano"], r["reviews"], r["evidence_status"]) for r in page])
            for i, r in zip(data["items"], page):
                self.assertEqual([(e["review_id"], e["quote"]) for e in i["evidence_refs"]], [(e["review_id"], e["kutipan"]) for e in r["evidence"]])

    def test_versions_are_kept_apart(self):
        a, b = adapter.load(AUTO), adapter.load(FIXED)
        self.assertEqual((a["output_version"], a["corrected_from"], b["output_version"], b["corrected_from"]), ("otomatis", None, "terkoreksi", AUTO))
        self.assertNotEqual(a["sha256"], b["sha256"])
        self.assertEqual(a["sha256"], adapter.load(AUTO)["sha256"])
        # skor yang dinilai ulang AI setelah koreksi belum diperiksa peneliti
        self.assertEqual(b["review_status"]["polaritas"], {"decided": 65, "total": 70})

    def test_no_candidates_stops_with_a_reason(self):
        data = adapter.load(GOJEK)
        self.assertEqual((data["status"], data["items"], data["master_cr_count"]), ("no_candidates", [], 25))
        self.assertIn("jumlah ulasan yang sama (1)", data["reason"])

    def test_sources_lists_every_finished_run(self):
        self.assertEqual({s["run_id"]: (s["output_version"], s["candidate_count"]) for s in adapter.sources()},
                         {AUTO: ("otomatis", 4), FIXED: ("terkoreksi", 2), SHOE: ("terkoreksi", 2), GOJEK: ("otomatis", 0)})

    def test_wrong_input_is_refused(self):
        with self.assertRaises(runs.UserError):
            adapter.load("20260101-000000-abcdef")
        file = cfg.DATA / SHOE / "run_results" / "prioritisasi_cr.csv"
        good = file.read_bytes()
        self.addCleanup(file.write_bytes, good)
        with open(file, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        for column, value in (("opportunity", "0.2"), ("frekuensi", "99"), ("wilayah_opportunity", "overserved")):
            with open(file, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, list(rows[0]))
                w.writeheader()
                w.writerows([rows[0] | {column: value}, *rows[1:]])
            with self.assertRaises(runs.UserError, msg=column):
                adapter.load(SHOE)

    def test_reading_changes_nothing(self):
        before = {p: p.read_bytes() for p in cfg.DATA.rglob("*") if p.is_file()}
        out = Path(self.tmp.name) / "cr.json"
        adapter.main([FIXED, str(out)])
        adapter.main([])
        self.assertEqual({p: p.read_bytes() for p in cfg.DATA.rglob("*") if p.is_file()}, before)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), adapter.load(FIXED))


if __name__ == "__main__":
    unittest.main()
