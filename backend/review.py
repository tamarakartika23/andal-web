"""Pemeriksaan hasil AI oleh peneliti, dan versi terkoreksi sebuah run. Hasil asli AI tidak pernah diubah.

pemeriksaan.json = {"updated", "marks": {kunci: tanda}, "added": {review_id: [CR tambahan]}, "finished": [review_id]}.
finished = ulasan yang sudah dibaca seluruhnya, dasar menghitung CR yang terlewat. Kunci tanda:
  e:<id_cr>              ekstraksi    {"v", "drop"} atau {"v", "cr", "aspect"}
  p:<id_cr>@<evidence>   polaritas    {"v", "skor"}; skor null = tidak dinilai
  k:<id_master>          konsolidasi  {"v", "keep", "rep", "join"}
v = ok (setuju), no (tidak setuju), hm (tinjau ulang).
"""
import shutil
import uuid
from datetime import datetime
from functools import lru_cache

from . import config as cfg
from . import runs, stages

ASPECTS = ["product", "non_product", "uncertain"]
SCORES = [-1.0, -0.5, 0.0, 0.5, 1.0, None]
EMPTY = {"updated": "", "marks": {}, "added": {}, "finished": []}


def _load(path, name):
    return runs.read_json(path / f"{name}.json")


def load(run_id):
    return EMPTY | runs._optional(runs.folder(run_id) / "pemeriksaan.json", {})


def store(run_id, value):
    """Simpan di data/ dan di riwayat/, supaya pemeriksaan ikut ke Git walaupun ZIP run-nya sudah dibuat."""
    value = value | {"updated": datetime.now().astimezone().isoformat()}
    runs.write_json(runs.folder(run_id) / "pemeriksaan.json", value)
    try:
        runs.write_json(cfg.HISTORY / f"{run_id}_pemeriksaan.json", value)
    except OSError:
        pass
    return value


def sync():
    """Samakan pemeriksaan di data/ dan riwayat/; yang terakhir diubah menang."""
    for state in runs.list_runs():
        here, there = cfg.DATA / state["id"] / "pemeriksaan.json", cfg.HISTORY / f"{state['id']}_pemeriksaan.json"
        try:
            a, b = (runs._optional(p, None) for p in (here, there))
            stamp = lambda x: datetime.fromisoformat(x["updated"]) if x else None
            if b and (not a or stamp(b) > stamp(a)):
                runs.write_json(here, b)
            elif a and (not b or stamp(a) > stamp(b)):
                runs.write_json(there, a)
        except (ValueError, KeyError, TypeError, OSError) as e:
            print(f"riwayat/{there.name} dilewati: {type(e).__name__}")


# ---------- membaca dan menandai ----------

def view(run_id):
    """Semua yang dibutuhkan halaman pemeriksaan."""
    return load(run_id) | _content(runs._finished(run_id))


@lru_cache(maxsize=4)
def _content(path):
    """Hasil AI yang diperiksa. Isi run yang selesai tidak berubah, jadi cukup dibaca sekali."""
    scores = {(p["id_cr_lokal"], p["id_evidence"]): p for p in _load(path, "polarity")}
    texts = {r["review_id"]: r["review_text"] for r in _load(path, "reviews")}
    pick = lambda p: {k: p[k] for k in ("dinilai", "skor", "alasan")} if p else {}
    reviews = [{"id": r["review_id"], "text": texts[r["review_id"]], "cr": [
        {"id": c["id_cr_lokal"], "cr": c["rumusan_cr"], "aspect": c["aspect_type"],
         "evidence": [{"id": e["id_evidence"], "quote": e["kutipan"], **pick(scores.get((c["id_cr_lokal"], e["id_evidence"])))} for e in c["evidence"]]}
        for c in r["cr"]]} for r in _load(path, "extraction")]
    candidates = {c["id_candidate"]: c for c in _load(path, "exact_candidates")}
    masters = _load(path, "master_cr")
    home, near = {i: m["id_master"] for m in masters for i in m["member_ids"]}, {m["id_master"]: {} for m in masters}
    for r in runs._optional(path / "pair_similarity.json", []):
        a, b = home[r["id_cr_a"]], home[r["id_cr_b"]]
        if a != b:
            for x, y in ((a, b), (b, a)):
                near[x][y] = max(near[x].get(y, -1), r["cosine_similarity"])
    return {"reviews": reviews, "masters": sorted((
        {"id": m["id_master"], "cr": m["rumusan_cr"], "rep": m["id_wakil"], "reviews": len({e["review_id"] for e in m["evidence"]}),
         "members": [{"id": i, "cr": candidates[i]["rumusan_cr"], "sources": candidates[i]["source_ids"],
                      "quotes": [[e["review_id"], e["kutipan"]] for e in candidates[i]["evidence"]]} for i in m["member_ids"]],
         "near": sorted(near[m["id_master"]].items(), key=lambda x: (-x[1], x[0]))[:5]} for m in masters), key=lambda m: (-m["reviews"], m["id"]))}


def _wrong(text):
    raise runs.UserError(text)


def _check(key, mark, data):
    """Tanda yang sudah diperiksa dan dirapikan."""
    v = mark.get("v")
    if v not in ("ok", "no", "hm"):
        _wrong("Penilaian tidak dikenal.")
    out = {"v": v}
    why = str(mark.get("why") or "").strip()[:2000]
    kind, _, item = key.partition(":")
    crs = {c["id"]: c for r in data["reviews"] for c in r["cr"]}
    if kind == "e":
        c = crs.get(item) or _wrong("CR tidak ditemukan.")
        if v == "no" and mark.get("drop"):
            out["drop"] = True
        elif v == "no":
            out |= {"cr": str(mark.get("cr") or "").strip(), "aspect": mark.get("aspect")}
            if not out["cr"] or not stages.same_wording_key(out["cr"]) or out["aspect"] not in ASPECTS:
                _wrong("Rumusan CR atau jenis aspek belum benar.")
            if (out["cr"], out["aspect"]) == (c["cr"], c["aspect"]):
                _wrong("Belum ada yang diganti. Pilih Tinjau ulang bila masih ragu.")
    elif kind == "p":
        cid, _, eid = item.partition("@")
        e = next((e for e in crs.get(cid, {"evidence": []})["evidence"] if e["id"] == eid and "dinilai" in e), None) or _wrong("Penilaian polaritas tidak ditemukan.")
        if changes_cr(data["marks"].get("e:" + cid)):
            _wrong("CR ini dikoreksi, jadi polaritasnya akan dinilai ulang di versi terkoreksi.")
        if v == "no":
            if "skor" not in mark or mark["skor"] not in SCORES:
                _wrong("Pilih skornya dulu.")
            out["skor"] = mark["skor"]
            if out["skor"] == (e["skor"] if e["dinilai"] else None):
                _wrong("Skornya sama dengan AI. Pilih Setuju.")
    elif kind == "k":
        masters = {m["id"]: m for m in data["masters"]}
        m = masters.get(item) or _wrong("Master CR tidak ditemukan.")
        if v == "no":
            members = [x["id"] for x in m["members"]]
            keep, join = [i for i in members if i in (mark.get("keep") or [])], [i for i in masters if i in (mark.get("join") or []) and i != item]
            rep = mark.get("rep") or m["rep"]
            if not keep:
                _wrong("Sisakan paling sedikit satu anggota.")
            if rep not in keep:
                _wrong("Rumusan wakil harus salah satu anggota yang tersisa.")
            if keep == members and not join and rep == m["rep"]:
                _wrong("Belum ada yang diganti. Pilih Tinjau ulang bila masih ragu.")
            out |= {"keep": keep, "rep": rep, "join": join}
    else:
        _wrong("Penilaian tidak dikenal.")
    return out | ({"why": why} if why else {})


def changes_cr(mark):
    return bool(mark) and mark["v"] == "no"


def set_mark(run_id, key, mark):
    """mark None = hapus tanda. Mengoreksi CR membatalkan tanda polaritas dan konsolidasi yang bergantung padanya (keputusan 31)."""
    with runs._lock:
        data = view(run_id)
        marks = dict(data["marks"])
        if mark is None:
            marks.pop(key, None)
        else:
            marks[key] = _check(key, mark, data)
            if key.startswith("e:") and changes_cr(marks[key]):
                cid = key[2:]
                gone = {k for k in marks if k.startswith(f"p:{cid}@")} | {"k:" + m["id"] for m in data["masters"] if any(cid in x["sources"] for x in m["members"])}
                marks = {k: v for k, v in marks.items() if k not in gone}
        finished = data["finished"]
        if mark is None and key.startswith("e:"):      # ulasannya tidak lagi lengkap ditandai
            finished = [i for i in finished if i != key[2:].split("#")[0]]
        return store(run_id, {"marks": marks, "added": data["added"], "finished": finished})


def set_finished(run_id, review_id, value):
    with runs._lock:
        data = view(run_id)
        r = next((r for r in data["reviews"] if r["id"] == review_id), None) or _wrong("Ulasan tidak ditemukan.")
        if value and any("e:" + c["id"] not in data["marks"] for c in r["cr"]):
            _wrong("Tandai dulu semua CR di ulasan ini.")
        finished = sorted({*data["finished"], review_id} if value else {*data["finished"]} - {review_id})
        return store(run_id, {"marks": data["marks"], "added": data["added"], "finished": finished})


def set_added(run_id, review_id, items):
    """CR yang terlewat oleh AI. items menggantikan seluruh daftar untuk ulasan itu."""
    with runs._lock:
        data = view(run_id)
        text = next((r["text"] for r in data["reviews"] if r["id"] == review_id), None)
        if text is None:
            _wrong("Ulasan tidak ditemukan.")
        clean = []
        for x in items:
            cr = str(x.get("cr") or "").strip()
            if not stages.same_wording_key(cr) or x.get("aspect") not in ASPECTS:
                _wrong("Rumusan CR belum diisi.")
            try:
                quote = stages.literal_quote(str(x.get("quote") or "").strip(), text)
            except ValueError:
                _wrong("Kutipan harus sama persis dengan teks ulasan.")
            clean.append({"quote": quote, "cr": cr, "aspect": x["aspect"]})
        added = {k: v for k, v in data["added"].items() if k != review_id} | ({review_id: clean} if clean else {})
        return store(run_id, {"marks": data["marks"], "added": added, "finished": data["finished"]})


# ---------- versi terkoreksi ----------

def create_corrected(run_id):
    """Run baru yang memakai koreksi. Semua bahan dari run asal disalin ke asal.json, jadi run ini tetap utuh bila dipindahkan sendiri."""
    with runs._lock:
        path, state, review = runs._finished(run_id), runs.get(run_id), load(run_id)
        if not review["added"] and not any(changes_cr(m) for m in review["marks"].values()):
            _wrong("Belum ada koreksi. Tandai paling sedikit satu Tidak setuju, atau tambahkan CR yang terlewat.")
        keys = {c["id_candidate"]: stages.same_wording_key(c["rumusan_cr"]) for c in _load(path, "exact_candidates")}
        rows = runs.results(run_id)["rows"]
        origin = {
            "id": run_id, "extraction": _load(path, "extraction"), "polarity": _load(path, "polarity"), "review": review,
            "labels": [{**{k: r[k] for k in ("relation", "perlu_review", "alasan")}, "a": keys[r["id_cr_a"]], "b": keys[r["id_cr_b"]]} for r in _load(path, "pair_labels")],
            "masters": [{"id": m["id_master"], "members": {i: keys[i] for i in m["member_ids"]}, "rep": m["id_wakil"]} for m in _load(path, "master_cr")],
            "priority": [{k: r[k] for k in ("cr", "reviews", "importance", "satisfaction", "opportunity", "selected")} for r in rows if r["selected"]]}
        extraction, _, todo = stages.corrected_extraction(origin["extraction"], origin["polarity"], review)
        now = datetime.now()
        new = f"{now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
        target = cfg.DATA / new
        for name in ("reviews_input", "preprocessing"):
            if (path / f"{name}.json").is_file():
                (target).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path / f"{name}.json", target / f"{name}.json")
        if (path / "llm" / "embedding").is_dir():      # vektor yang sudah ada tidak dibayar lagi
            shutil.copytree(path / "llm" / "embedding", target / "llm" / "embedding")
        runs.write_json(target / "asal.json", origin)
        total = sum(len(r["cr"]) for r in origin["extraction"])
        checked = sum(k.startswith("e:") and m["v"] != "hm" for k, m in review["marks"].items())
        cost = cfg.CATALOG[runs.models_of(state)["polaritas"]]["cost"]["polaritas"]
        new_state = {k: state[k] for k in ("product", "source", "reviews", "reviews_filled", "generated_ids", "excluded") } | {
            "id": new, "created": now.isoformat(timespec="seconds"), "status": "created", "step": None, "done": 0, "total": 0, "message": "", "failed": [],
            "cleaning": state.get("cleaning"), "approved_pairs": None, "candidates": None, "cost_usd": 0.0, "models": {s: runs.models_of(state)[s] for s in cfg.CHOOSABLE},
            "pairing": runs.pairing_of(state), "note": state.get("note", ""), "started": list(cfg.CHOOSABLE),      # model sama dengan run asal, supaya bedanya hanya koreksi
            "parent": run_id, "checked": {"cr": checked, "total": total},
            "estimate": {"calls": len(todo), "cost_usd": round(len(todo) * cost["usd"], 3), "seconds": round(len(todo) * cost["seconds"] / cfg.PARALLEL)}}
        runs.write_json(target / "run.json", new_state)
        return new_state


def origin_priority(run_id):
    data = runs._optional(runs.folder(run_id) / "asal.json", None)
    return {"id": data["id"], "rows": data["priority"]} if data else None


def carried_marks(origin, extraction, masters, candidates):
    """Tanda untuk versi terkoreksi. Yang sudah diputuskan ikut terbawa; yang dinilai ulang oleh AI kosong lagi, supaya diperiksa lagi."""
    review, marks = origin["review"], {}
    yes, ids = {"v": "ok", "carried": True}, {c["id_cr_lokal"]: c for r in extraction for c in r["cr"]}
    for key, m in review["marks"].items():
        kind, _, item = key.partition(":")
        if kind == "e" and item in ids or kind == "p" and item.split("@")[0] in ids:
            marks[key] = m if m["v"] == "hm" else yes
    marks |= {"e:" + i: yes for i in ids if "#H" in i and "e:" + i not in marks}
    decided = [set(g) for g in stages.researcher_groups(origin["masters"], review["marks"])[0]]
    keys = {c["id_candidate"]: stages.same_wording_key(c["rumusan_cr"]) for c in candidates}
    return marks | {"k:" + m["id_master"]: yes for m in masters if {keys[i] for i in m["member_ids"]} in decided}
