"""Eksperimen direction EC terisolasi; tidak mengubah data/modul HoQ produksi."""
import argparse
import csv
import hashlib
import json
import random
import re
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
ANALYSIS = "H-20261231-122037-7678"
EC = "ec-20261231-135531-9464"
MAPPING = "mapping-20261231-142010-0d2c"
SHA = "4523ae9cf5a2afdc5e2fc2a64ecc1f0caf5ea91260bc562b9e1fd46baddb6aa5"
VARIANTS = ("A", "B", "C", "D")
SCORES = ("9", "3", "1", "0", "N/A")
DIRS = ("↑", "↓", "◇", "?", "not_applicable")


def digest(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def read_json(z, name):
    return json.loads(z.read(name))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def csv_write(path, rows, fields=None):
    fields = fields or list(rows[0])
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def load_inputs(history):
    with zipfile.ZipFile(history / "hoq" / f"{ANALYSIS}__{MAPPING}.zip") as m, zipfile.ZipFile(history / "hoq" / f"{ANALYSIS}__{EC}.zip") as e:
        info, cr = read_json(m, "hoq.json"), read_json(m, "cr.json")
        man, eman = read_json(m, "run/manifest.json"), read_json(e, "run/manifest.json")
        assert info == read_json(e, "hoq.json") and cr == read_json(e, "cr.json"), "Sumber CR/koleksi berbeda"
        assert man["module_run_id"] == MAPPING and eman["module_run_id"] == EC
        assert man["status"] == eman["status"] == "done"
        assert man["output_version"] == eman["output_version"] == "otomatis"
        assert any(x["module"] == "ec" and x["run_id"] == EC for x in man["inputs"])
        assert man["prompts"]["joint"]["version"] == "v0.2"
        ecs = read_json(e, "run/otomatis/master_ec.json")
        base = read_json(m, "run/otomatis/cells.json")
        hits = read_json(m, "run/otomatis/retrieval.json")
        docs = read_json(m, "dokumen.json")
    pairs = {f"{c['cr_id']}_{e['ec_id']}": (c, e) for c in cr["items"] for e in ecs}
    by_pair = defaultdict(list)
    for hit in hits:
        by_pair[hit["item"]].append(hit)
    assert set(by_pair) == set(pairs)
    for k, rows in by_pair.items():
        rows.sort(key=lambda x: x["rank"])
        assert [x["rank"] for x in rows] == list(range(1, len(rows)+1))
        assert len({x["chunk_id"] for x in rows}) == len(rows)
    return info, man, pairs, by_pair, base, docs


def document_score(row):
    return "N/A" if row.get("source") == "reasoning" else row["score"]


def direction(row):
    return row["direction"] or "not_applicable"


def prompt_variant(template, variant, product, cr, ec, chunks, context, guard):
    # A must be byte-for-byte the original filled template, to control the baseline.
    if variant in ("C", "D"):
        anchor = "\nContoh rekaan pada produk lain"
        if template.count(anchor) != 1:
            raise ValueError("Anchor rubrik berubah")
        template = template.replace(anchor, "\n" + guard.strip() + "\n" + anchor, 1)
    if variant in ("B", "D"):
        anchor = "\nPOTONGAN DOKUMEN:\n"
        if template.count(anchor) != 1:
            raise ValueError("Anchor INPUT berubah")
        template = template.replace(anchor, "\n" + context.strip() + "\n\nEVIDENCE CR (ULASAN ASLI):\n{cr_evidence}\n" + anchor, 1)
    values = {"nama_produk": product, "cr": cr["cr_label"], "ec": ec,
              "chunks": chunks, "cr_evidence": json.dumps(cr["evidence_refs"], ensure_ascii=False)}
    return re.sub(r"\{(nama_produk|cr|ec|chunks|cr_evidence)\}", lambda m: values[m[1]], template)


def prepare(history, out, repeats):
    info, man, pairs, by_pair, base, docs = load_inputs(history)
    print(f"{info['product_name']} | {len(pairs)} pasangan CR–EC | {sum(map(len, by_pair.values()))} penggunaan chunk")
    print(f"Model asli: {man['models']['joint']['model']} / {man['models']['joint']['provider']}")
    print(f"{len(pairs)*len(VARIANTS)*repeats} jawaban logis, belum ada panggilan API.")
    for row in base:
        print(row["cr_id"], row["ec_id"], document_score(row), direction(row))
    out.mkdir(parents=True, exist_ok=True)
    baseline = [{"pair_id": f"{r['cr_id']}_{r['ec_id']}", "score_document": document_score(r),
                 "score_final_web": r["score"], "source_web": r["source"], "direction": direction(r)} for r in base]
    csv_write(out / "baseline_web.csv", baseline)
    labels = out / "expert_labels.csv"
    if not labels.exists():
        csv_write(labels, [{"pair_id": k, "cr": c["cr_label"], "ec": e["ec_name"], "unit": e["unit"],
                           "definition": e["ec_definition"], "measurement_object": e["measurement_object"],
                           "measurement_condition": e["measurement_condition"],
                           "score": "", "direction": "", "reason": ""} for k,(c,e) in pairs.items()])
    print(f"Label pakar (isi sebelum melihat hasil eksperimen): {labels}")
    return info, man, pairs, by_pair, docs


def run(history, out, repeats, approval):
    info, man, pairs, by_pair, docs = prepare(history, out, repeats)
    total = len(pairs) * len(VARIANTS) * repeats
    if approval != total:
        raise ValueError(f"Tidak ada panggilan API. Setelah membaca draf prompt, gunakan --setuju {total}.")
    from backend import config as cfg, llm
    from backend.hoq import ec, mapping, products, prompting, retrieval
    template = prompting.template("joint", "v0.2")
    if digest(template) != SHA:
        raise ValueError("Prompt baseline bukan v0.2 yang dikunci; berhenti.")
    context = (HERE / "context.txt").read_text(encoding="utf-8")
    guard = (HERE / "direction_guard.txt").read_text(encoding="utf-8")
    # Load exact local collection, never embed or retrieve again.
    local_docs, chunks = products.collection(info["product_id"], info["collection_version"])
    if json.loads(json.dumps(list(local_docs.values()))) != docs:
        raise ValueError("Metadata dokumen lokal berbeda dari arsip; periksa versi koleksi.")
    index = SimpleNamespace(by_id={c["chunk_id"]: c for c in chunks})
    sent = {k: [h["chunk_id"] for h in hs] for k, hs in by_pair.items()}
    if any(i not in index.by_id for ids in sent.values() for i in ids):
        raise ValueError("Chunk asli tidak lengkap; jalankan di komputer tempat analisis awal dilakukan.")
    block = lambda k: retrieval.Index.block(index, sent[k])
    model = man["models"]["joint"]
    schema = prompting.SCHEMAS["joint"]
    prompts = {(k,v): prompt_variant(template,v,info["product_name"],c,ec.text(e),block(k),context,guard)
               for k,(c,e) in pairs.items() for v in VARIANTS}
    # Local engine saves the exact filled prompt for the first 50 pairs. Here all 10 should be present.
    original_path = cfg.DATA / "hoq" / ANALYSIS / "mapping" / MAPPING / "prompt_joint.json"
    original_verified = False
    if original_path.is_file():
        original = json.loads(original_path.read_text(encoding="utf-8"))
        if original["schema"] != schema or {k: prompts[k,"A"] for k in pairs} != {j["id"]: j["prompt"] for j in original["items"]}:
            raise ValueError("Prompt A berbeda dari prompt asli yang tercatat; berhenti.")
        original_verified = True
    else:
        print("CATATAN: prompt terisi lokal tidak ditemukan; replay berdasarkan versi koleksi + urutan chunk arsip.")
    jobs = [(k,v,r) for r in range(1,repeats+1) for k in pairs for v in VARIANTS]
    random.Random(20261231).shuffle(jobs)
    fingerprint = {"analysis": ANALYSIS, "mapping": MAPPING, "ec": EC, "model": model, "repeats": repeats,
                   "seed_order": 20261231, "prompt_original_verified": original_verified,
                   "schema_sha256": digest(json.dumps(schema, ensure_ascii=False, sort_keys=True)),
                   "prompt_hashes": {f"{k}:{v}": digest(p) for (k,v),p in prompts.items()},
                   "chunk_hashes": {k: [digest(index.by_id[i]["text"]) for i in ids] for k,ids in sent.items()},
                   "jobs": jobs}
    fingerprint = json.loads(json.dumps(fingerprint, ensure_ascii=False))
    manifest = out / "manifest.json"
    if manifest.exists() and json.loads(manifest.read_text(encoding="utf-8")) != fingerprint:
        raise ValueError("Folder hasil sudah berisi konfigurasi berbeda. Gunakan --out baru.")
    write_json(manifest, fingerprint)
    # Private local output; no prompt/chunk text is copied to Git automatically.
    if not cfg.api_key():
        raise ValueError("OPENROUTER_API_KEY belum ada di .env/environment.")
    answer_dir = out / "answers"
    answer_dir.mkdir(exist_ok=True)
    log_path = out / "execution_log.jsonl"
    for n,(k,v,r) in enumerate(jobs,1):
        file = answer_dir / f"{k}_{v}_{r}.json"
        if file.exists():
            print(f"{n}/{total} {file.stem}: sudah selesai")
            continue
        full = prompts[k,v] + llm.SUFFIX + json.dumps(schema, ensure_ascii=False)
        def once(usage):
            raw, used = llm.send("joint", full, model)
            usage.update(used)
            if not str(usage["model"]).startswith(model["model"]) or usage["provider"] != model["provider"]:
                raise llm.FatalError("Model/provider berbeda dari baseline.")
            raw = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S).strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
            answer = llm.conform(json.loads(raw), schema)
            return {"pair_id": k, "variant": v, "repeat": r, "answer": answer,
                    "verified": mapping.judge(answer, sent[k], index)}
        def log(row):
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"pair_id": k, "variant": v, "repeat": r, "time": datetime.now(timezone.utc).isoformat(),
                                    **row}, ensure_ascii=False)+"\n")
        print(f"{n}/{total} {k}, {v}, repeat {r}", flush=True)
        result = llm._attempts("joint", once, log, lambda: False)
        tmp = file.with_suffix(".tmp")
        write_json(tmp, result)
        tmp.replace(file)
    evaluate(out)


def evaluate(out):
    rows = []
    for f in sorted((out / "answers").glob("*.json")):
        result = json.loads(f.read_text(encoding="utf-8"))
        x = result["verified"]
        rows.append({"pair_id": result["pair_id"], "variant": result["variant"], "repeat": result["repeat"],
                     "score_raw": x["score_llm"], "score": x["score"], "direction_raw": x["direction_llm"],
                     "direction": direction(x), "range_condition": x["range_condition"],
                     "score_issue": "; ".join(x["relationship_issues"]), "direction_issue": "; ".join(x["direction_issues"]),
                     "direction_rationale": x["direction_rationale"]})
    if not rows:
        raise ValueError("Belum ada hasil API.")
    csv_write(out / "comparison.csv", rows)
    with (out / "expert_labels.csv").open(encoding="utf-8-sig", newline="") as f:
        labels = {r["pair_id"]: r for r in csv.DictReader(f)}
    for label in labels.values():
        if label["score"] not in (*SCORES,"") or label["direction"] not in (*DIRS,""):
            raise ValueError("Label pakar tidak dikenal.")
    summary = []
    for v in VARIANTS:
        own = [r for r in rows if r["variant"] == v]
        sc = [r for r in own if labels[r["pair_id"]]["score"]]
        dr = [r for r in own if labels[r["pair_id"]]["direction"]]
        related = [r for r in dr if labels[r["pair_id"]]["score"] in ("9", "3", "1")]
        n_correct = lambda rs, k: sum(r[k] == labels[r["pair_id"]][k] for r in rs)
        summary.append({"variant": v, "responses": len(own), "score_labeled": len(sc), "score_match": n_correct(sc,"score"),
                        "direction_labeled": len(dr), "direction_match": n_correct(dr,"direction"),
                        "related_direction_labeled": len(related), "related_direction_match": n_correct(related,"direction"),
                        "unknown_direction": sum(r["direction"] == "?" for r in own),
                        "not_applicable_direction": sum(r["direction"] == "not_applicable" for r in own),
                        "invalid_direction_evidence": sum(bool(r["direction_issue"]) for r in own)})
    csv_write(out / "summary.csv", summary)
    print("Hasil:", out / "comparison.csv", out / "summary.csv")
    if not any(x["direction_labeled"] for x in summary):
        print("Belum ada label pakar: kesesuaian arah belum dapat dinilai.")
    if (out / "execution_log.jsonl").exists():
        logs = [json.loads(x) for x in (out / "execution_log.jsonl").read_text(encoding="utf-8").splitlines() if x]
        print(f"{len(logs)} percobaan API aktual, biaya tercatat USD {sum(x.get('cost_usd') or 0 for x in logs):.6f}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("plan","run","evaluate"))
    p.add_argument("--history", type=Path, default=ROOT / "riwayat")
    p.add_argument("--out", type=Path, default=ROOT / "data" / "experiments" / "ec_direction")
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--setuju", type=int)
    args = p.parse_args()
    if args.repeats < 1:
        p.error("--repeats harus positif")
    if args.mode == "plan":
        prepare(args.history,args.out,args.repeats)
    elif args.mode == "run":
        run(args.history,args.out,args.repeats,args.setuju)
    else:
        evaluate(args.out)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
