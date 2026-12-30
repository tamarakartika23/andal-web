"""Pengujian pemeriksaan peneliti dan versi terkoreksi. Tidak memanggil API."""
import io
import json
import unittest
import zipfile

from openpyxl import load_workbook

from backend import config as cfg, evaluation, llm, review, runs, stages
from tests.test_andal import WebTest as Base
from tests.test_andal import DATA, table

LEM, PRES = "30671994012", "75516547433#C04"


class ReviewTest(Base):
    def setUp(self):
        super().setUp()
        self.run_id = self.create(self.dataset())
        self.start(self.run_id)
        self.start(self.run_id, approved_pairs=221)
        self.asked = []
        old = llm.send
        llm.send = self.answer
        self.addCleanup(setattr, llm, "send", old)
        good = llm.send_embedding
        llm.send_embedding = lambda texts: ([(self.replay.vectors.get(runs.sha("text-embedding-3-large\n" + t), next(iter(self.replay.vectors.values())))).tolist() for t in texts],
                                            {"model": "text-embedding-3-large", "provider": "OpenAI", "cost_usd": 0.001})
        self.addCleanup(setattr, llm, "send_embedding", good)

    def answer(self, stage, prompt, m):
        """Model untuk versi terkoreksi: polaritas -0,5, dan pasangan baru selalu unrelated."""
        self.asked.append((stage, prompt))
        if stage == "polaritas":
            import re
            out = {"penilaian_polaritas": [{"id_cr_lokal": c, "id_evidence": e, "dinilai": True, "alasan": "uji", "skor": "-0.5"}
                                           for c, body in re.findall(r'<cr id="(.+?)">(.*?)</cr>', prompt, re.S) for e in re.findall(r'<evidence id="(.+?)">', body)]}
        elif stage == "relasi":
            rows = [json.loads(x) for x in prompt.splitlines() if x.startswith('{"pair_id": "PR')]
            out = {"hasil_klasifikasi": [{k: r[k] for k in ("pair_id", "id_cr_a", "id_cr_b")} | {"relation": "unrelated", "perlu_review": False, "alasan": "uji"} for r in rows]}
        else:
            self.fail(f"tahap {stage} tidak boleh dipanggil")
        return json.dumps(out), {"model": m["model"], "provider": m["provider"], "finish_reason": "stop", "reasoning_tokens": 0, "cost_usd": 0.001}

    def view(self, run_id=None):
        return self.web.get(f"/api/runs/{run_id or self.run_id}/review").json()

    def mark(self, key, status=200, run_id=None, **mark):
        r = self.web.post(f"/api/runs/{run_id or self.run_id}/review/mark", json={"key": key, "mark": mark or None})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def add(self, items, status=200):
        r = self.web.post(f"/api/runs/{self.run_id}/review/added", json={"review_id": LEM, "items": items})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def correct(self, run_id=None):
        r = self.web.post(f"/api/runs/{run_id or self.run_id}/corrected")
        self.assertEqual(r.status_code, 200, r.text)
        new = r.json()["id"]
        state = self.start(new)
        if state["status"] == "waiting":
            state = self.start(new, approved_pairs=state["pairs"])
        self.assertEqual(state["status"], "done", state)
        return state

    def groups(self, run_id):
        return {frozenset(x["cr"] for x in m["members"]) for m in self.view(run_id)["masters"]}

    def rows(self, run_id):
        return {r["cr"]: r for r in self.web.get(f"/api/runs/{run_id}/results").json()["rows"]}

    def test_marks_are_validated(self):
        self.mark("e:" + PRES, 400, v="no", cr="Permukaan outsole tidak memiliki bekas pres atau cetakan yang timbul", aspect="product")
        self.mark("e:" + PRES, 400, v="no", cr=" ", aspect="product")
        self.mark("e:" + PRES, 400, v="no", cr="x", aspect="lain")
        self.mark("e:tidak ada", 400, v="ok")
        self.mark("p:" + PRES + "@E04", 400, v="no")
        self.mark("p:" + PRES + "@E04", 400, v="no", skor=-1.0)
        self.mark("p:" + PRES + "@E04", 400, v="no", skor=0.3)
        self.mark("k:MP0014", 400, v="no", keep=[])
        self.mark("k:MP0014", 400, v="no", keep=["P0014", "P0015", "P0035"])
        self.add([{"quote": "karangan", "cr": "Lem rapi", "aspect": "product"}], 400)
        self.assertEqual(self.web.post(f"/api/runs/{self.run_id}/corrected").status_code, 400)
        self.assertEqual(self.view()["marks"], {})

    def test_correcting_cr_voids_later_marks(self):
        master = next(m["id"] for m in self.view()["masters"] if any(PRES in x["sources"] for x in m["members"]))
        for key in ("p:" + PRES + "@E04", "k:" + master, "k:MP0014"):
            self.mark(key, v="ok")
        got = self.mark("e:" + PRES, v="no", cr="Tidak ada bekas pres di outsole", aspect="product")
        self.assertEqual(set(got["marks"]), {"e:" + PRES, "k:MP0014"})
        self.mark("p:" + PRES + "@E04", 400, v="ok")
        self.assertNotIn("e:" + PRES, self.mark("e:" + PRES)["marks"])

    def test_corrected_version_changes_only_what_was_corrected(self):
        before = self.web.get(f"/api/runs/{self.run_id}/results").json()
        old = self.groups(self.run_id)
        self.mark("e:" + PRES, v="no", cr="Tidak ada bekas pres di outsole", aspect="product", why="lebih ringkas")
        self.mark("e:75516547433#C03", v="no", drop=True)
        self.mark("e:75516547433#C01", v="ok")
        self.mark("p:75516547433#C01@E01", v="no", skor=-0.5)
        self.add([{"quote": "Lem", "cr": "Pengeleman rapi", "aspect": "product"}])
        self.mark("k:MP0014", v="no", keep=["P0014", "P0015"], rep="P0015", join=["MP0038"])
        state = self.correct()
        new = state["id"]

        # AI hanya ditanya tentang CR yang berubah
        polarity = [p for s, p in self.asked if s == "polaritas"]
        self.assertEqual((len(polarity), sum(p.count('<cr id="') for p in polarity)), (2, 2))
        pairs = [json.loads(x) for s, p in self.asked if s == "relasi" for x in p.splitlines() if x.startswith('{"pair_id": "PR')]
        self.assertEqual(len(pairs), state["pairs"])
        self.assertTrue(all({r["rumusan_cr_a"], r["rumusan_cr_b"]} & {"Tidak ada bekas pres di outsole", "Pengeleman rapi"} for r in pairs))

        name = {x["id"]: x["cr"] for m in self.view()["masters"] for x in m["members"]}
        joined = next(frozenset(x["cr"] for x in m["members"]) for m in self.view()["masters"] if m["id"] == "MP0038")
        changed = {frozenset(name[i] for i in ("P0014", "P0015", "P0035")), joined,
                   frozenset(["Permukaan outsole tidak memiliki bekas pres atau cetakan yang timbul"]), frozenset(["Karet pada outsole tidak berantakan"])}
        got = self.groups(new)
        self.assertEqual(old - got, changed)
        self.assertEqual(got - old, {frozenset([name["P0014"], name["P0015"]]) | joined, frozenset([name["P0035"]]), frozenset(["Tidak ada bekas pres di outsole"]), frozenset(["Pengeleman rapi"])})
        rows = self.rows(new)
        self.assertIn(name["P0015"], rows)      # wakil pilihan peneliti
        self.assertEqual([e["skor"] for e in rows["Bagian depan outsole sepatu rapi"]["evidence"]], [-0.5])
        self.assertEqual(self.web.get(f"/api/runs/{self.run_id}/results").json(), before)      # hasil asli AI tidak berubah

        # tanda terbawa; yang dinilai ulang AI diperiksa lagi
        marks = self.view(new)["marks"]
        self.assertTrue(marks["e:" + PRES]["carried"] and marks[f"e:{LEM}#H01"]["carried"] and marks["p:75516547433#C01@E01"]["carried"])
        self.assertNotIn("p:" + PRES + "@E04", marks)
        self.assertEqual(sum(k.startswith("k:") for k in marks), 1)

        manifest = json.loads((cfg.DATA / new / "run_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["corrected_from"], manifest["corrections"]["marks"]["e:" + PRES]["why"]), (self.run_id, "lebih ringkas"))
        self.assertEqual([r["cr"] for r in self.web.get(f"/api/runs/{new}/origin").json()["rows"]], [r["cr"] for r in before["rows"] if r["selected"]])
        for x in ("all", "excel", "csv", "demo"):
            self.assertEqual(self.web.get(f"/api/runs/{new}/{x}").status_code, 200, x)

        # koreksi atas versi terkoreksi: keputusan sebelumnya tetap berlaku
        self.mark("e:75516547433#C02", run_id=new, v="no", drop=True)
        last = self.correct(new)
        self.assertEqual(last["pairs"], 0)
        self.assertEqual(self.groups(last["id"]), got - {frozenset(["Bagian belakang outsole sepatu rapi"])})

    def test_evaluation(self):
        url = f"/api/runs/{self.run_id}/"
        finish = lambda value, status=200: self.assertEqual(self.web.post(url + "review/finished", json={"review_id": LEM, "value": value}).status_code, status)
        self.assertFalse(self.web.get(url + "evaluation").json()["any"])
        finish(True, 400)      # CR di ulasan itu belum ditandai
        self.mark(f"e:{LEM}#C01", v="no", cr="Jahitan produk rapi", aspect="non_product")
        finish(True)
        self.add([{"quote": "Lem", "cr": "=Lem rapi", "aspect": "product"}])
        self.mark("e:75516547433#C03", v="no", drop=True)
        for n in (1, 2):
            self.mark(f"e:75516547433#C0{n}", v="ok")
        self.mark("p:75516547433#C01@E01", v="no", skor=-0.5)
        self.mark("p:75516547433#C02@E02", v="no", skor=0.5)
        self.mark("p:" + PRES + "@E04", v="no", skor=None)
        self.mark("k:MP0014", v="no", keep=["P0014", "P0015"], rep="P0015", join=["MP0038"])
        self.mark("k:MP0038", v="no", keep=[x["id"] for m in self.view()["masters"] if m["id"] == "MP0038" for x in m["members"]], join=["MP0014"])
        d = self.web.get(url + "evaluation").json()
        self.assertEqual({k: x["n"] for k, x in {e["key"]: e for e in d["errors"]}.items()},
                         {"rumusan": 1, "aspek": 1, "dibuang": 1, "terlewat": 1, "arah": 1, "intensitas": 1, "status": 1, "salah_gabung": 1, "terpisah": 1, "wakil": 1})
        self.assertEqual([d["stages"]["ekstraksi"]["agreement"][k] for k in ("k", "n")], [2, 4])
        self.assertEqual([d["coverage"][k] for k in ("k", "n", "reviews")], [1, 2, 1])      # satu ditemukan, satu terlewat
        self.assertEqual((d["matrix"][0], sum(map(sum, d["matrix"]))), ([0, 1, 0, 1, 0, 1], 3))
        book = load_workbook(io.BytesIO(self.web.get(url + "evaluation-excel").content))
        self.assertEqual(book.sheetnames, ["Ringkasan", "Ekstraksi", "Polaritas", "Konsolidasi", "CR terlewat"])
        self.assertEqual((book["CR terlewat"]["D2"].value, book["CR terlewat"]["D2"].data_type), ("=Lem rapi", "s"))
        for name in evaluation.FIGURES:
            self.assertTrue(self.web.get(url + f"figure/{name}.png").content.startswith(b"\x89PNG"))
        self.assertIn("Evaluasi_Peneliti.xlsx", zipfile.ZipFile(io.BytesIO(self.web.get(url + "all").content)).namelist())
        demo = zipfile.ZipFile(io.BytesIO(self.web.get(url + "demo").content))
        self.assertEqual(json.loads(demo.read(f"data/runs/{self.run_id}/evaluation.json")), d)
        self.assertIn(f"data/runs/{self.run_id}/figure/eval_polaritas.svg", demo.namelist())
        self.assertEqual(self.mark(f"e:{LEM}#C01")["finished"], [])

    def test_prompts_page(self):
        get = lambda i: {x["stage"]: x for x in self.web.get(f"/api/runs/{i}/prompts").json()["stages"]}
        sent = []
        old = llm.send
        llm.send = lambda stage, prompt, m: (sent.append(prompt), self.replay.send(stage, prompt, m))[1]
        self.addCleanup(setattr, llm, "send", old)
        run_id = self.create(self.dataset(), product="Produk Uji", note="catatan rahasia")
        before = get(run_id)
        self.assertEqual((before["ekstraksi"]["sent"], before["ekstraksi"]["calls"], before["relasi"]["items"]), (False, 30, []))
        self.start(run_id)
        self.start(run_id, approved_pairs=221)
        now = get(run_id)
        shown = [i["text"] for x in now.values() for i in x["items"]]
        self.assertEqual(sorted(shown), sorted(sent))      # persis yang dikirim
        self.assertTrue(all("Produk Uji" in x and "catatan rahasia" not in x for x in shown))
        self.assertEqual({s: x["calls"] for s, x in now.items()}, {"ekstraksi": 30, "polaritas": 22, "relasi": 12, "wakil": 1})
        self.assertEqual(self.web.get(f"/api/runs/{run_id}").json()["note"], "catatan rahasia")

        # run dari versi sebelum prompt dicatat: disusun ulang dan harus sama
        for f in (cfg.DATA / run_id).glob("prompt_*.json"):
            f.unlink()
        self.assertEqual(get(run_id), now)
        manifest = cfg.DATA / run_id / "run_manifest.json"
        d = json.loads(manifest.read_text(encoding="utf-8"))
        d["prompt_sha256"]["ekstraksi"] = "0" * 64
        manifest.write_text(json.dumps(d), encoding="utf-8")
        x = get(run_id)["ekstraksi"]
        self.assertEqual((x["same_version"], x["items"], x["version"]), (False, [], "0" * 12))
        self.assertIn("Produk Uji", self.web.get(f"/api/runs/{run_id}/prompts-text").text)
        demo = zipfile.ZipFile(io.BytesIO(self.web.get(f"/api/runs/{run_id}/demo").content))
        self.assertTrue({f"data/runs/{run_id}/prompts.json", f"data/runs/{run_id}/prompts-text.txt"} <= set(demo.namelist()))

    def test_wilson_range(self):
        low, high = evaluation.wilson(20, 200)
        self.assertEqual((round(low, 3), round(high, 3), evaluation.wilson(0, 0)), (0.066, 0.149, None))

    def test_tied_groups_stay_as_in_the_original_run(self):
        """A ≡ B dan B ≡ C, tetapi A dan C tidak: B tetap bersama A walaupun ID kandidat diacak ulang."""
        origin = {"review": {"marks": {}}, "labels": [{"a": a, "b": b, "relation": r, "perlu_review": False, "alasan": ""} for a, b, r in (("a", "b", "equivalent"), ("b", "c", "equivalent"), ("a", "c", "related"))],
                  "masters": [{"id": "M1", "members": {"P1": "a", "P2": "b"}, "rep": "P1"}, {"id": "M2", "members": {"P3": "c"}, "rep": "P3"}]}
        for order in ("abc", "cba"):
            c = [{"id_candidate": f"P{n}", "rumusan_cr": x} for n, x in enumerate(order, 1)]
            by_id = {x["id_candidate"]: x for x in c}
            labels, groups = stages.known_labels(stages.make_pairs(c), by_id, origin)
            named, conflicts = stages.group_with_decisions(c, list(labels.values()), groups)
            self.assertEqual({"".join(sorted(by_id[i]["rumusan_cr"] for i in g)) for g in named.values()}, {"ab", "c"})
            self.assertEqual((len(conflicts), len(stages.known_choices(named, by_id, origin))), (1, 1))

    def test_joined_group_is_named_after_its_best_supported_member(self):
        """Menandai CR yang jarang lalu menggabungkannya dengan CR yang sering tidak boleh mengganti nama kelompok besar."""
        rare = next(m for m in self.view()["masters"] if m["cr"] == "Jahitan produk rapi dan sudah digunting")
        self.mark("k:" + rare["id"], v="no", keep=[rare["rep"]], join=["MP0014"])
        rows = self.rows(self.correct()["id"])
        self.assertEqual((rows["Jahitan sepatu rapi"]["reviews"], rare["cr"] in rows), (6, False))

    def test_review_follows_the_run_to_another_computer(self):
        self.mark("k:MP0014", v="hm")
        self.assertTrue((cfg.HISTORY / f"{self.run_id}_pemeriksaan.json").is_file())
        old, cfg.DATA = cfg.DATA, cfg.DATA.with_name("lain")
        runs.sync_history()
        self.assertEqual(self.view()["marks"], {"k:MP0014": {"v": "hm"}})
        self.mark("k:MP0014", v="ok")
        cfg.DATA = old
        runs.sync_history()
        self.assertEqual(self.view()["marks"], {"k:MP0014": {"v": "ok"}})      # yang terakhir diubah menang
        z = zipfile.ZipFile(io.BytesIO(self.web.get(f"/api/runs/{self.run_id}/export").content))
        self.assertIn("pemeriksaan.json", z.namelist())


# Uji yang diwarisi sudah dijalankan di test_andal.py
for _name in [n for n in dir(Base) if n.startswith("test_")]:
    setattr(ReviewTest, _name, None)
del Base

if __name__ == "__main__":
    unittest.main()
