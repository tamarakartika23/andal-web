"""Prompt yang dikirim ke AI, hanya untuk dibaca. Sejak versi ini Worker mencatatnya saat mengirim; untuk run lama disusun ulang lalu dicocokkan dengan cache jawabannya."""
import json

from . import config as cfg
from . import llm, runs, stages

LIMIT = 50      # contoh yang disimpan dan ditampilkan per tahap
LABEL = {"ekstraksi": "Ulasan", "polaritas": "Ulasan", "relasi": "Kelompok pasangan", "wakil": "Kelompok CR"}


def suffix(stage):
    return llm.SUFFIX + json.dumps(llm.SCHEMAS[stage], ensure_ascii=False)


def record(jobs):
    """Isi prompt_<tahap>.json. jobs = {kunci: (prompt, check)}."""
    return {"calls": len(jobs), "items": [{"id": k, "prompt": job[0]} for k, job in list(jobs.items())[:LIMIT]]}


def _rebuild(path, state):
    """{tahap: catatan} untuk run dari versi sebelum prompt dicatat."""
    product, read = state["product"], lambda name: runs._optional(path / f"{name}.json", [])
    reviews, by_id = {r["review_id"]: r for r in read("reviews") or read("reviews_input")}, {c["id_candidate"]: c for c in read("exact_candidates")}
    out = {"ekstraksi": {i: (llm.fill("ekstraksi", nama_produk=product, blok_ulasan=stages.review_block(r)), None) for i, r in reviews.items() if r["review_text"].strip()},
           "polaritas": {r["review_id"]: (stages.polarity_prompt(product, reviews[r["review_id"]], crs), None) for r in read("extraction")
                         if r["review_id"] in reviews and (crs := [c for c in r["cr"] if c["aspect_type"] == "product"])}}
    labels = read("pair_labels")
    if labels:
        asked, pairs = {r["pair_id"] for r in labels}, stages.make_pairs(by_id.values())
        pairs = {k: v for k, v in pairs.items() if k in asked}
        out["relasi"] = {f"B{n:05d}": (stages.relation_prompt(product, b, pairs, by_id), None) for n, b in enumerate(stages.pair_batches(pairs), 1)}
        groups, _ = stages.group_equivalents(list(by_id.values()), labels)
        multi = [g for g, m in groups.items() if len(m) > 1]
        out["wakil"] = {f"B{n:04d}": (stages.choice_prompt(product, multi[i:i + cfg.GROUPS_PER_CALL], groups, by_id), None) for n, i in enumerate(range(0, len(multi), cfg.GROUPS_PER_CALL), 1)}
    models = runs.models_of(state)

    def was_sent(stage, prompt):
        return (path / "llm" / stage / f"{runs.cache_key(cfg.CATALOG[models[stage]], prompt)}.json").is_file()
    begun = runs.started_stages(state)
    return {s: record(jobs) for s, jobs in out.items() if s not in begun or all(was_sent(s, p) for p, _ in list(jobs.values())[:LIMIT])}


def view(run_id):
    path, state = runs.folder(run_id), runs.get(run_id)
    models, manifest, begun = runs.models_of(state), runs._optional(path / "run_manifest.json", {}), runs.started_stages(state)
    saved = {s: runs._optional(path / f"prompt_{s}.json", None) for s in cfg.STAGES}
    old = _rebuild(path, state) if not state.get("parent") and not all(saved.values()) else {}
    out = []
    for s in cfg.STAGES:
        now, used = runs.sha(llm.prompt_text(s)), manifest.get("prompt_sha256", {}).get(s)
        same = used in (None, now)
        x = saved[s] or (old.get(s) if same else None) or {"calls": None, "items": []}
        m = cfg.CATALOG[models[s]]
        out.append({"stage": s, "model": m["name"], "params": m["params"], "version": (used or now)[:12], "same_version": same, "calls": x["calls"], "sent": saved[s] is not None or s in begun,
                    "template": llm.prompt_text(s) + suffix(s), "items": [{"label": f"{LABEL[s]} {i['id']}", "text": i["prompt"] + suffix(s)} for i in x["items"]]})
    return {"product": state["product"], "limit": LIMIT, "stages": out}


def text(run_id):
    """Keempat template dalam satu file teks."""
    d = view(run_id)
    parts = [f"PROMPT ANDAL WEB\nRun: {run_id}\nNama produk yang diisikan: {d['product']}"]
    for x in d["stages"]:
        note = "" if x["same_version"] else "\nPERINGATAN: run ini memakai versi prompt lain; teks di bawah adalah versi aplikasi saat ini."
        parts.append(f"{'=' * 80}\nTAHAP: {x['stage']}\nModel: {x['model']}\nSetelan: {json.dumps(x['params']) if x['params'] else 'bawaan penyedia'}\nKode versi prompt: {x['version']}{note}\n{'=' * 80}\n\n{x['template']}")
    return ("\ufeff" + "\n\n\n".join(parts)).encode("utf-8")
