"""Pemeriksaan hasil HoQ oleh manusia, dan versi terkoreksinya. Keluaran otomatis tidak pernah diubah.

pemeriksaan.json di folder run modul = {"updated", "marks": {kunci: tanda}, "added": [EC tambahan], "finished": [unique_id yang selesai diperiksa]}. Tanda selalu melekat pada run otomatis,
juga ketika versi terkoreksinya yang sedang dibuka. Kunci tanda:
  ec:<unique_id>        {"v", "action": ubah|keluarkan, ...}           tahap ekstraksi; ubah = field EC baru
  grup:<ec_id>          {"v", "out": [unique_id], "into": ec_id|""}    tahap konsolidasi: anggota yang dipisah, atau EC lain yang seharusnya digabung
  skor:<cr>_<ec>        {"v", "score", "direction"}                    benar menurut dokumen? direction hanya bila hubungan baru muncul dari koreksi
  nol:<cr>_<ec>         {"v", "score", "direction"}                    nilai untuk HoQ pada sel yang tidak dibahas dokumen (usulan 0 atau N/A)
  arah:<cr>_<ec>        {"v", "direction"}
  atap:<ec>_<ec>        {"v", "correlation"}
v = ok (setuju), no (tidak setuju), hm (tinjau ulang). Tanda "no" memuat reason, why, dan by = {"role", "info"} (keputusan 55)."""
from datetime import datetime

from .. import config as cfg
from .. import evaluation, runs
from ..runs import UserError
from . import engine, history, mapping, pipeline, products, roof

EMPTY = {"updated": "", "marks": {}, "added": [], "finished": []}
ROLES = {"peneliti": "Peneliti", "pakar": "Pakar"}
SCORES, DIRECTIONS, CORRELATIONS = ("9", "3", "1", "0", "N/A"), ("↑", "↓", "◇", "?"), ("+", "-", "0", "?")
FIELDS = ("ec_name", "ec_definition", "measurement_object", "unit")
REASONS = {
    "ec": {"kutipan": "Kutipan tidak mendukung", "rumusan": "Nama, definisi, atau satuannya kurang tepat", "bukan_terukur": "Bukan besaran yang dapat diukur pada produk", "respons": "Respons pengguna, bukan karakteristik produk",
           "tidak_berlaku": "Tidak berlaku untuk produk ini"},
    "grup": {"beda_besaran": "Besarannya berbeda", "beda_objek": "Objek ukurnya berbeda", "beda_kondisi": "Kondisi ukurnya berbeda", "sama": "Mengukur hal yang sama dengan EC lain"},
    "skor": {"kutipan": "Kutipan tidak mendukung", "rubrik": "Rubrik 9/3/1/0 diterapkan keliru", "tidak_berlaku": "Dokumen tidak berlaku untuk produk ini", "terlewat": "Dokumen membahasnya, tetapi AI melewatkannya"},
    "nol": {"tidak_ada_mekanisme": "Tidak ada mekanisme yang menghubungkan", "ada_mekanisme": "Ada mekanisme yang menghubungkan", "pengalaman": "Pengalaman atau pengetahuan penilai"},
    "arah": {"kutipan": "Kutipan tidak mendukung", "terbalik": "Arahnya terbalik", "optimum": "Ada nilai optimum", "tidak_berlaku": "Dokumen tidak berlaku untuk produk ini", "tanpa_dokumen": "Dokumen tidak membahasnya"},
    "atap": {"kutipan": "Kutipan tidak mendukung", "terbalik": "Tandanya terbalik", "tidak_berlaku": "Dokumen tidak berlaku untuk produk ini", "tanpa_dokumen": "Dokumen tidak membahasnya"}}
SECTIONS = {"ec": "Ekstraksi EC", "grup": "Konsolidasi EC", "skor": "Skor menurut dokumen", "nol": "Sel tanpa bukti dokumen", "arah": "Arah perbaikan", "atap": "Korelasi atap"}


# ---------- menyimpan ----------

def _manifest(analysis_id, run_id):
    return runs.read_json(engine.run_folder(analysis_id, run_id) / "manifest.json")


def root(analysis_id, run_id):
    """Run otomatis asal sebuah run."""
    while parent := _manifest(analysis_id, run_id).get("parent"):
        run_id = parent
    return run_id


def _backup(analysis_id, run_id):
    return cfg.HISTORY / "hoq" / f"{analysis_id}__{run_id}_pemeriksaan.json"


def load(analysis_id, run_id):
    value = EMPTY | runs._optional(engine.run_folder(analysis_id, run_id) / "pemeriksaan.json", {})
    if any(k.startswith("ec:EC") for k in value["marks"]) or any(e.startswith("EC") for e in value["finished"]):      # versi lama menandai Master EC, sekarang rumusan wakilnya
        rep = {e["ec_id"]: e["representative_id"] for e in engine.output(analysis_id, run_id, "master_ec")}
        value["marks"] = {f"ec:{rep[k[3:]]}" if k.startswith("ec:EC") else k: m for k, m in value["marks"].items() if m.get("action") != "gabung" and (not k.startswith("ec:EC") or k[3:] in rep)}
        value["finished"] = sorted(rep.get(e, e) for e in value["finished"])
    return value


def store(analysis_id, run_id, value):
    value = value | {"updated": datetime.now().astimezone().isoformat()}
    runs.write_json(engine.run_folder(analysis_id, run_id) / "pemeriksaan.json", value)
    try:
        runs.write_json(_backup(analysis_id, run_id), value)
    except OSError:
        pass
    return value


def sync():
    """Samakan pemeriksaan di data/ dan riwayat/hoq/; yang terakhir diubah menang."""
    stamp = lambda x: datetime.fromisoformat(x["updated"]) if x else None
    for f in (cfg.DATA / "hoq").glob("H-*/*/*/manifest.json"):
        here, there = f.parent / "pemeriksaan.json", _backup(f.parents[2].name, f.parent.name)
        try:
            a, b = (runs._optional(p, None) for p in (here, there))
            if b and (not a or stamp(b) > stamp(a)):
                runs.write_json(here, b)
            elif a and (not b or stamp(a) > stamp(b)):
                runs.write_json(there, a)
        except (ValueError, KeyError, TypeError, OSError) as e:
            print(f"riwayat/hoq/{there.name} dilewati: {type(e).__name__}")


# ---------- membaca dan menandai ----------

def _ec_of(analysis_id, run_id):
    return next(i["run_id"] for i in _manifest(analysis_id, run_id)["inputs"] if i["module"] == "ec")


def content(analysis_id, run_id):
    """Keluaran otomatis yang diperiksa."""
    module, out = _manifest(analysis_id, run_id)["module"], lambda r, n: engine.output(analysis_id, r, n)
    if module == "ec":
        return {"ec": out(run_id, "master_ec"), "unique": out(run_id, "unique"), "candidates": out(run_id, "candidates")}
    if module == "mapping":
        return {"ec": out(_ec_of(analysis_id, run_id), "master_ec"), "cells": out(run_id, "cells")}
    if module == "roof":
        return {"ec": out(_ec_of(analysis_id, run_id), "master_ec"), "pairs": out(run_id, "pairs")}
    raise UserError("Prioritas dihitung kode, jadi tidak ada yang perlu diperiksa.")


def keys(data):
    """Semua kunci yang dapat ditandai."""
    if "cells" in data:
        return [k for c in data["cells"] for k in (f"skor:{c['cr_id']}_{c['ec_id']}", *((f"nol:{c['cr_id']}_{c['ec_id']}",) if mapping.document_score(c) == "N/A" else ()), *((f"arah:{c['cr_id']}_{c['ec_id']}",) if c["direction"] is not None else ()))]
    if "pairs" in data:
        return [f"atap:{p['ec_a']}_{p['ec_b']}" for p in data["pairs"]]
    return [f"ec:{u['unique_id']}" for u in data["unique"]] + ([f"grup:{e['ec_id']}" for e in data["ec"]] if len(data["unique"]) > 1 else [])


def view(analysis_id, run_id):
    origin = root(analysis_id, run_id)
    data = content(analysis_id, origin)
    return {"root": origin, "module": _manifest(analysis_id, origin)["module"], **data, "keys": keys(data), **load(analysis_id, origin), "reasons": REASONS, "roles": ROLES,
            "cr": runs.read_json(engine.analysis_folder(analysis_id) / "cr.json")["items"]}


def _reviewer(by):
    by = by or {}
    if by.get("role") not in ROLES:
        raise UserError("Pilih dulu siapa penilainya: peneliti atau pakar.")
    return {"role": by["role"], "info": str(by.get("info") or "").strip()[:200]}


def _fields(x):
    out = {k: str(x.get(k) or "").strip()[:600] for k in FIELDS}
    if not all(out[k] for k in ("ec_name", "ec_definition", "unit")):
        raise UserError("Nama, definisi, dan satuan EC wajib diisi.")
    return out


def _correction(kind, item, mark, data):
    """Isi koreksi yang sah untuk satu item, atau UserError."""
    if kind == "ec":
        action = mark.get("action")
        if action == "keluarkan":
            return {"action": action}
        if action == "ubah":
            new, old = _fields(mark), next(u for u in data["unique"] if u["unique_id"] == item)
            if all(new[k] == old[k] for k in FIELDS):
                raise UserError("Belum ada yang diubah.")
            return {"action": action, **new}
        raise UserError("Pilih apa yang harus dilakukan dengan EC ini.")
    if kind == "grup":
        members, out, into = next(e for e in data["ec"] if e["ec_id"] == item)["member_ids"], mark.get("out") or [], mark.get("into") or ""
        if into and into not in {e["ec_id"] for e in data["ec"]} - {item}:
            raise UserError("EC tujuan penggabungan tidak dikenal.")
        if not out and not into:
            raise UserError("Pilih anggota yang dipisah, atau EC lain yang seharusnya digabung.")
        if out and not set(out) < set(members):
            raise UserError("Sisakan paling sedikit satu anggota.")
        return {"out": [m for m in members if m in out], "into": into}
    if kind == "atap":
        old = next(p for p in data["pairs"] if f"{p['ec_a']}_{p['ec_b']}" == item)["technical_correlation"]
        if mark.get("correlation") not in CORRELATIONS or mark["correlation"] == old:
            raise UserError("Pilih korelasi yang berbeda dari jawaban AI.")
        return {"correlation": mark["correlation"], "needs_why": old == "?"}
    cell = next(c for c in data["cells"] if f"{c['cr_id']}_{c['ec_id']}" == item)
    if kind == "arah":
        if mark.get("direction") not in DIRECTIONS or mark["direction"] == cell["direction"]:
            raise UserError("Pilih arah yang berbeda dari jawaban AI.")
        return {"direction": mark["direction"], "needs_why": cell["direction"] == "?"}
    before = cell["score"] if kind == "nol" else mapping.document_score(cell)
    if mark.get("score") not in SCORES or mark["score"] == before:
        raise UserError("Pilih skor yang berbeda dari jawaban AI.")
    extra = {}
    if mark["score"] in mapping.RELATED and cell["direction"] is None:
        if mark.get("direction") not in DIRECTIONS:
            raise UserError("Pilih juga arah perbaikannya, atau ? bila belum diketahui.")
        extra = {"direction": mark["direction"]}
    return {"score": mark["score"], **extra, "needs_why": kind == "nol" or before == "N/A"}


def set_mark(analysis_id, run_id, key, mark, by=None):
    origin = root(analysis_id, run_id)
    data, saved = content(analysis_id, origin), load(analysis_id, origin)
    if key not in keys(data):
        raise UserError("Item yang ditandai tidak dikenal.")
    marks = dict(saved["marks"])
    if mark is None:
        marks.pop(key, None)
        return store(analysis_id, origin, saved | {"marks": marks, "finished": [e for e in saved["finished"] if e != key.split(":", 1)[1]]})      # EC yang tandanya dihapus belum selesai lagi
    if mark.get("v") not in ("ok", "no", "hm"):
        raise UserError("Penilaian tidak dikenal.")
    kind, item = key.split(":", 1)
    value = {"v": mark["v"], "by": _reviewer(by)}
    if mark["v"] == "no":
        fix, why = _correction(kind, item, mark, data), str(mark.get("why") or "").strip()[:1000]
        if mark.get("reason") not in REASONS[kind]:
            raise UserError("Pilih alasannya.")
        if fix.pop("needs_why", False) and not why:
            raise UserError("Tuliskan kutipan dan halamannya." if kind == "skor" else "Nilai ini tidak didukung dokumen, jadi tuliskan dasar penilaian Anda.")
        value |= fix | {"reason": mark["reason"], "why": why}
    marks[key] = value
    return store(analysis_id, origin, saved | {"marks": marks})


def set_finished(analysis_id, run_id, ec_id, value):
    """Centang satu EC hasil ekstraksi sebagai selesai diperiksa. EC itu harus sudah ditandai."""
    origin = root(analysis_id, run_id)
    data, saved = content(analysis_id, origin), load(analysis_id, origin)
    mine = [k for k in keys(data) if k == f"ec:{ec_id}"]
    if not mine:
        raise UserError("EC tidak dikenal.")
    if value and any(k not in saved["marks"] for k in mine):
        raise UserError("Tandai dulu EC ini.")
    done = [e for e in saved["finished"] if e != ec_id] + ([ec_id] if value else [])
    return store(analysis_id, origin, saved | {"finished": sorted(done)})


def set_added(analysis_id, run_id, items, by=None):
    """EC yang terlewat, ditambahkan manusia."""
    origin = root(analysis_id, run_id)
    data = view(analysis_id, origin)
    if data["module"] != "ec":
        raise UserError("EC hanya dapat ditambahkan di tahap EC Discovery.")
    crs, out = {c["cr_id"] for c in data["cr"]}, []
    for x in items:
        origins = [c for c in x.get("origin_cr_ids") or [] if c in crs]
        if not origins:
            raise UserError("Pilih kebutuhan pelanggan yang dijawab EC ini.")
        why = str(x.get("why") or "").strip()[:1000]
        if not why:
            raise UserError("EC ini tidak berasal dari dokumen, jadi tuliskan dasarnya.")
        out.append(_fields(x) | {"origin_cr_ids": origins, "why": why, "by": x["by"] if x in data["added"] else _reviewer(by)})
    return store(analysis_id, origin, load(analysis_id, origin) | {"added": out})


def carry(analysis_id, run_id):
    """Pindahkan tanda dari run sebelumnya ke item yang jawabannya sama persis, sehingga tidak perlu diperiksa dua kali setelah EC dikoreksi."""
    if (engine.run_folder(analysis_id, run_id) / "pemeriksaan.json").is_file():
        return
    proposal = []      # usulan 0 run lama, lalu run baru

    def index(r):
        data = content(analysis_id, r)
        ec = {e["ec_id"]: [e[k] for k in FIELDS] for e in data["ec"]}
        proposal.append({f"{x['cr_id']}_{x['ec_id']}": x.get("proposal") for x in data.get("cells", [])})
        rows = data.get("cells") or data.get("pairs") or []
        return {(f"{x['cr_id']}_{x['ec_id']}" if "cr_id" in x else f"{x['ec_a']}_{x['ec_b']}"):
                runs.sha([{k: v for k, v in x.items() if k not in ("design_interaction", "interaction_basis", "proposal", "source", "flags")} | ({"score": mapping.document_score(x)} if "cr_id" in x else {}), [ec[x[k]] for k in ("ec_id", "ec_a", "ec_b") if k in x]]) for x in rows}
    module = _manifest(analysis_id, run_id)["module"]
    for old in reversed(pipeline.module_runs(analysis_id)):
        marks = {} if old["module"] != module or old["module_run_id"] == run_id or old["status"] != "done" else load(analysis_id, old["module_run_id"])["marks"]
        if marks:
            a, b = index(old["module_run_id"]), index(run_id)
            same = {k: m | {"carried": True} for k, m in marks.items() if (not k.startswith("nol:") or proposal[0].get(k[4:]) == proposal[1].get(k[4:])) and b.get(k.split(":", 1)[1]) and a.get(k.split(":", 1)[1]) == b[k.split(":", 1)[1]]}
            if same:
                store(analysis_id, run_id, EMPTY | {"marks": same})
            return


# ---------- versi terkoreksi ----------

def _derive(analysis_id, source, inputs, outputs, counts, version, note):
    """Run modul baru yang dihitung kode dari run `source`. Setelan, prompt, dan modelnya tetap tercatat."""
    old, module = _manifest(analysis_id, source), _manifest(analysis_id, source)["module"]
    fingerprint = runs.sha([source, inputs, outputs, version])
    same = next((m for m in pipeline.module_runs(analysis_id) if m["fingerprint"] == fingerprint and m["status"] == "done"), None)
    if same:
        return same["module_run_id"]
    run_id = engine.new_id(module)
    path = engine.analysis_folder(analysis_id) / module / run_id
    manifest = old | {"module_run_id": run_id, "output_version": version, "parent": source, "created": products.now(), "stamp": pipeline.stamp(), "status": "running", "message": "", "inputs": inputs, "human_input": True,
                      "fingerprint": fingerprint, "approved_calls": 0, "counts": counts, "correction": note}
    runs.write_json(path / "manifest.json", manifest)
    worker = engine.Engine(analysis_id, path, "human_correction")
    for name, value in outputs.items():
        worker.save(name, value)
    worker.log("koreksi_manusia", "human", count_in=note["changes"], reviewers=note["reviewers"], algorithm=engine.ALGORITHM_VERSION)
    runs.write_json(path / "manifest.json", manifest | {"status": "done", "finished": products.now()})
    history.save(analysis_id, run_id)
    return run_id


def _note(marks, added=()):
    used = [m for m in marks.values() if m["v"] == "no"] + list(added)
    if not used:
        raise UserError("Belum ada koreksi. Tandai Tidak setuju dan isi nilai yang benar dulu.")
    return {"changes": len(used), "reviewers": sorted({m["by"]["role"] for m in used})}


def _human(mark, before):
    return {"before": before, "reason": mark.get("reason", ""), "why": mark["why"], "by": mark["by"]}


def corrected_ec(data, marks, added):
    """Master EC setelah koreksi. EC yang tidak disentuh mempertahankan ID dan isinya, sehingga penilaian mapping-nya dapat dipakai lagi."""
    fix = {k: m for k, m in marks.items() if m["v"] == "no"}
    unique, proof = {u["unique_id"]: dict(u) for u in data["unique"]}, {x["ec_candidate_id"]: x for e in data["ec"] for x in e["evidence"]}
    dropped, last = set(), max((int(e["ec_id"][2:]) for e in data["ec"]), default=0)

    def new_id():
        nonlocal last
        last += 1
        return f"EC{last:02d}"
    for k, m in fix.items():      # 1. koreksi ekstraksi
        if k.startswith("ec:"):
            if m["action"] == "keluarkan":
                dropped.add(k[3:])
            else:
                unique[k[3:]] |= {f: m[f] for f in FIELDS}
    groups, split, note = {}, [], {}
    for e in data["ec"]:      # 2. koreksi konsolidasi: pisahkan anggota
        out = fix.get(f"grup:{e['ec_id']}", {}).get("out", [])
        stay = [u for u in e["member_ids"] if u not in out and u not in dropped]
        if stay:
            groups[e["ec_id"]] = stay
        split += [(e, u) for u in out if u not in dropped]
        note[e["ec_id"]] = [_human(fix[k], f"{next(x['ec_name'] for x in data['unique'] if x['unique_id'] == u)}") for u in e["member_ids"] if (k := f"ec:{u}") in fix] + ([_human(fix[f"grup:{e['ec_id']}"], "penggabungan AI")] if out else [])
    for e, u in split:
        i = new_id()
        groups[i], note[i] = [u], [_human(fix[f"grup:{e['ec_id']}"], f"bagian dari {e['ec_id']}")]
    target = {k[5:]: m["into"] for k, m in fix.items() if k.startswith("grup:") and m.get("into") and k[5:] in groups}
    for source, into in target.items():      # 3. gabungkan; rantai diikuti sampai EC yang bertahan
        seen = {source}
        while into in target and into not in seen:
            seen.add(into)
            into = target[into]
        if into in seen:
            raise UserError(f"{source} dan {into} saling digabungkan. Pilih satu yang dipertahankan.")
        if into not in groups:
            raise UserError(f"{source} digabung ke {into}, padahal {into} dikeluarkan.")
        groups[into] = groups[into] + groups.pop(source)
        note[into] = note[into] + [_human(fix[f"grup:{source}"], f"{into} dan {source} terpisah")]
    old, result = {e["ec_id"]: e for e in data["ec"]}, []
    for i, members in groups.items():
        e = old.get(i)
        if e and not note[i] and members == e["member_ids"]:
            result.append(e)
            continue
        rep = e["representative_id"] if e and e["representative_id"] in members else members[0]
        ids = [c for u in members for c in unique[u]["candidate_ids"]]
        result.append({"ec_id": i, "representative_id": rep, "member_ids": members, "candidate_ids": ids, **{k: unique[rep][k] for k in (*FIELDS, "measurement_condition", "scale_orientation")},
                       "origin_cr_ids": list(dict.fromkeys(proof[c]["origin_cr_id"] for c in ids)), "evidence": [proof[c] for c in ids], "flags": e["flags"] if e and rep == e["representative_id"] else [], "human": note[i]})
    for x in added:
        i = new_id()
        result.append({"ec_id": i, "representative_id": "", "member_ids": [], "candidate_ids": [], **{k: x[k] for k in FIELDS}, "measurement_condition": "", "scale_orientation": "searah", "origin_cr_ids": x["origin_cr_ids"], "evidence": [],
                       "flags": ["ditambahkan manusia, tanpa bukti dokumen"], "human": [_human(x, "tidak ditemukan AI")]})
    return result, list(unique.values())


def corrected_cells(cells, marks):
    out = []
    for c in cells:
        name = f"{c['cr_id']}_{c['ec_id']}"
        s, z, d = (m if (m := marks.get(f"{k}:{name}")) and m["v"] == "no" else None for k in ("skor", "nol", "arah"))
        own = not s and z      # nilai dari penilaian manusia, bukan dari dokumen
        s = s or z
        if not s and not d:
            out.append(c)
            continue
        n = dict(c, human={})
        if s:
            n |= {"score": s["score"], "human": {"score": _human(s, c["score"] + (" (usulan AI)" if c["source"] == "reasoning" else ""))}}
            n["direction"] = None if s["score"] not in mapping.RELATED else c["direction"] if c["direction"] is not None else s["direction"]
        if d and n["direction"] is not None:
            n |= {"direction": d["direction"], "human": n["human"] | {"direction": _human(d, c["direction"])}}
        n["source"] = "unknown" if n["score"] == "N/A" else "human" if s and not c["relationship_evidence"] else c["source"]
        n["flags"] = mapping.flags(n) + ([f"skor dari penilaian {s['by']['role']}, tanpa bukti dokumen"] if own and n["score"] != "N/A" else [f"skor dikoreksi {s['by']['role']} dari {c['score']}"] if s else []) \
            + ([f"arah dikoreksi {d['by']['role']} dari {c['direction']}"] if "direction" in n["human"] else [])
        out.append(n)
    return out


def corrected_pairs(pairs, marks):
    out = []
    for p in pairs:
        m = marks.get(f"atap:{p['ec_a']}_{p['ec_b']}")
        out.append(p if not m or m["v"] != "no" else p | {"technical_correlation": m["correlation"], "source": "unknown" if m["correlation"] == "?" else p["source"] if p["evidence"] else "human", "human": _human(m, p["technical_correlation"])})
    return out


def _lineage(analysis_id, inputs, module, run_id, value):
    entry = {"module": module, "run_id": run_id, "output_version": _manifest(analysis_id, run_id)["output_version"], "sha256": runs.sha(value)}
    return [entry if i["module"] == module else i for i in inputs]


def create_corrected(analysis_id, run_id):
    """Versi terkoreksi dari tanda yang ada. Mapping terkoreksi langsung diikuti prioritas dan atapnya, semuanya tanpa AI."""
    origin = root(analysis_id, run_id)
    saved, data, first, viewed = load(analysis_id, origin), content(analysis_id, origin), _manifest(analysis_id, origin), _manifest(analysis_id, run_id)
    marks = saved["marks"]
    note, out = _note(marks, saved["added"]), lambda n: engine.output(analysis_id, origin, n)
    if first["module"] == "ec":
        master, unique = corrected_ec(data, marks, saved["added"])
        if not master:
            raise UserError("Semua EC dikeluarkan, jadi tidak ada yang dapat dipetakan.")
        names = [n for n in ("retrieval", "candidates", "cr_status", "unique", "pair_labels", "conflicts", "representative_choices") if (engine.run_folder(analysis_id, origin) / "otomatis" / f"{n}.json").is_file()]
        return _derive(analysis_id, origin, first["inputs"], {n: out(n) for n in names} | {"unique": unique, "master_ec": master}, first["counts"] | {"master_ec": len(master)}, "terkoreksi", note)
    if first["module"] == "mapping":
        cells = corrected_cells(data["cells"], marks)
        directions = mapping.aggregate(cells, [e["ec_id"] for e in data["ec"]])
        new = _derive(analysis_id, origin, first["inputs"], {"cells": cells, "ec_directions": directions, "retrieval": out("retrieval")}, mapping.counts(cells, directions, first["counts"]["cr"]), "terkoreksi", note)
        pipeline.start(analysis_id, "priority", {"mapping": new}, approved_calls=0, reuse=True)
        family = {m["module_run_id"] for m in pipeline.module_runs(analysis_id) if m["module"] == "mapping" and root(analysis_id, m["module_run_id"]) == origin} - {new}
        roofs = [m for m in pipeline.module_runs(analysis_id) if m["module"] == "roof" and m["status"] == "done" and any(i["run_id"] in family for i in m["inputs"])]
        if roofs:      # korelasi teknis tidak bergantung pada arah; hanya sinergi dan trade-off yang dihitung ulang
            old = roofs[-1]
            pairs = roof.interactions(engine.output(analysis_id, old["module_run_id"], "pairs"), directions)
            searched = engine.output(analysis_id, root(analysis_id, old["module_run_id"]), "retrieval") if pairs else []
            _derive(analysis_id, root(analysis_id, old["module_run_id"]), _lineage(analysis_id, old["inputs"], "mapping", new, [cells, directions]), {"pairs": pairs, "retrieval": searched}, roof.counts(pairs, len(data["ec"])), old["output_version"], note)
        return new
    directions = engine.output(analysis_id, next(i["run_id"] for i in viewed["inputs"] if i["module"] == "mapping"), "ec_directions")
    pairs = roof.interactions(corrected_pairs(data["pairs"], marks), directions)
    return _derive(analysis_id, origin, viewed["inputs"], {"pairs": pairs, "retrieval": out("retrieval") if pairs else []}, roof.counts(pairs, len(data["ec"])), "terkoreksi", note)


# ---------- evaluasi ----------

def compute(analysis_id, run_ids):
    """Persetujuan per bagian atas keluaran otomatis. Tanda yang terbawa dari run sebelumnya tidak dihitung dua kali."""
    rows, matrix, roles, added, finished = {s: [] for s in SECTIONS}, [[0] * 5 for _ in SCORES], {}, [], 0
    cr = {c["cr_id"]: c["cr_label"] for c in runs.read_json(engine.analysis_folder(analysis_id) / "cr.json")["items"]}
    for run_id in filter(None, run_ids):
        origin = root(analysis_id, run_id)
        data, saved = content(analysis_id, origin), load(analysis_id, origin)
        ec, raw, unique = {e["ec_id"]: e for e in data["ec"]}, {u["unique_id"]: u for u in data.get("unique", [])}, {u["unique_id"]: u["ec_name"] for u in data.get("unique", [])}
        proof = {c["ec_candidate_id"]: c["evidence"] for c in data.get("candidates", [])}
        added += saved["added"]
        finished += len(saved["finished"])
        items = {f"{x['cr_id']}_{x['ec_id']}" if "cr_id" in x else f"{x['ec_a']}_{x['ec_b']}": x for x in data.get("cells") or data.get("pairs") or []}
        for key in keys(data):
            kind, item = key.split(":", 1)
            m = saved["marks"].get(key, {})
            carried, x = m.get("carried", False), items.get(item)
            m = {} if carried else m
            if kind == "ec":
                u = raw[item]
                label, ai, quote = u["ec_name"], f"{u['ec_name']} [{u['unit']}]", [proof[c] for c in u["candidate_ids"]]
                human = {"keluarkan": "dikeluarkan", "ubah": f"{m.get('ec_name')} [{m.get('unit')}]"}.get(m.get("action"), "")
            elif kind == "grup":
                label, ai, quote = ec[item]["ec_name"], " | ".join(unique[u] for u in ec[item]["member_ids"]), []
                human = "; ".join(filter(None, ["dipisah: " + " | ".join(unique[u] for u in m["out"]) if m.get("out") else "", f"digabung ke {ec[m['into']]['ec_name']}" if m.get("into") else ""]))
            elif kind == "atap":
                label, ai, human, quote = f"{ec[x['ec_a']]['ec_name']} ↔ {ec[x['ec_b']]['ec_name']}", x["technical_correlation"], m.get("correlation", ""), [x["evidence"]]
            else:
                field = "direction" if kind == "arah" else "score"
                label, ai, human, quote = f"{cr[x['cr_id']]} × {ec[x['ec_id']]['ec_name']}", mapping.document_score(x) if kind == "skor" else x[field], m.get(field, ""), [x["direction_evidence" if kind == "arah" else "relationship_evidence"]]
                if kind == "nol" and x["source"] == "reasoning":
                    ai = "0 (usulan AI)"
                if kind == "skor" and m.get("v") in ("ok", "no"):
                    matrix[SCORES.index(ai)][SCORES.index(human if m["v"] == "no" else ai)] += 1
            if m:
                roles[m["by"]["role"]] = roles.get(m["by"]["role"], 0) + 1
            rows[kind].append({"id": item, "label": label, "ai": ai, "human": human, "v": m.get("v"), "carried": carried, "reason": REASONS[kind].get(m.get("reason"), ""), "why": m.get("why", ""), "role": ROLES.get(m.get("by", {}).get("role"), ""),
                               "info": m.get("by", {}).get("info", ""), "quote": " | ".join(q for e in quote if e for q in e["quotes"])})
    sections = {}
    for s, items in rows.items():
        n = {v: sum(x["v"] == v for x in items) for v in ("ok", "no", "hm")}
        sections[s] = {**n, "label": SECTIONS[s], "total": len(items), "carried": sum(x["carried"] for x in items), "agreement": evaluation.rate(n["ok"], n["ok"] + n["no"])}
    count = {}
    for s, items in rows.items():
        for x in items:
            if x["reason"]:
                count[s, x["reason"]] = count.get((s, x["reason"]), 0) + 1
    return {"sections": sections, "matrix": matrix, "scores": SCORES, "roles": {ROLES[k]: n for k, n in roles.items()}, "reasons": [{"section": SECTIONS[s], "label": r, "n": n} for (s, r), n in sorted(count.items(), key=lambda x: -x[1])],
            "added": [{**{k: x[k] for k in (*FIELDS, "why")}, "cr": "; ".join(cr[c] for c in x["origin_cr_ids"]), "role": ROLES[x["by"]["role"]]} for x in added], "rows": rows, "finished": finished, "any": bool(roles or added)}


def excel(analysis_id, run_ids):
    d, book = compute(analysis_id, run_ids), evaluation.Workbook()
    book.remove(book.active)
    get = lambda k: lambda r: r[k]
    done = [(x["label"], x["agreement"], f"{x['ok']} setuju, {x['no']} tidak setuju, {x['hm']} tinjau ulang, {x['total'] - x['ok'] - x['no'] - x['hm']} belum ditandai atau terbawa dari run sebelumnya") for x in d["sections"].values() if x["total"]]
    ws = evaluation._sheet(book, "Ringkasan", [("Bagian", 34, lambda r: r[0]), ("Persen setuju", 14, lambda r: r[1]["value"]), ("Jumlah", 10, lambda r: r[1]["k"]), ("Dari", 10, lambda r: r[1]["n"]),
                                               ("95% bawah", 12, lambda r: (r[1]["range"] or [None])[0]), ("95% atas", 12, lambda r: (r[1]["range"] or [None, None])[1]), ("Keterangan", 70, lambda r: r[2])], done)
    for row in ws.iter_rows(min_row=2, max_row=len(done) + 1):
        for i in (1, 4, 5):
            row[i].number_format = "0.0%"
    ws.append([])
    for text in (f"Analisis {analysis_id}, {pipeline.get(analysis_id)['product_name']}", "Penilai: " + (", ".join(f"{k} ({n} item)" for k, n in d["roles"].items()) or "belum ada"), "Persetujuan penilai yang melihat jawaban AI, bukan akurasi.",
                 "Rentang 95% memakai metode Wilson dan menganggap setiap item saling independen. Sel dengan CR atau EC yang sama tidak sepenuhnya independen."):
        ws.append([text])
        ws.cell(ws.max_row, 1).data_type = "s"
    for s, name in (("ec", "Ekstraksi EC"), ("grup", "Konsolidasi EC"), ("skor", "Skor menurut dokumen"), ("nol", "Sel tanpa bukti"), ("arah", "Arah"), ("atap", "Atap")):
        if d["rows"][s]:
            evaluation._sheet(book, name, [("id", 18, get("id")), ("item", 46, get("label")), ("jawaban_ai", 34, get("ai")), ("kutipan", 60, get("quote")), ("penilaian", 16, lambda r: "Terbawa dari run sebelumnya" if r["carried"] else evaluation.VERDICT[r["v"]]),
                                           ("nilai_manusia", 34, get("human")), ("jenis_alasan", 32, get("reason")), ("alasan", 44, get("why")), ("penilai", 12, get("role")), ("keterangan_penilai", 26, get("info"))], d["rows"][s])
    if d["added"]:
        evaluation._sheet(book, "EC ditambahkan", [("ec", 34, get("ec_name")), ("definisi", 50, get("ec_definition")), ("satuan", 14, get("unit")), ("kebutuhan", 40, get("cr")), ("dasar", 50, get("why")), ("penilai", 12, get("role"))], d["added"])
    out = evaluation.io.BytesIO()
    book.save(out)
    return out.getvalue()


def zero_status(analysis_id, run_id, cells):
    """Tandai setiap usulan 0: "confirmed" bila sudah disetujui manusia, selain itu "proposed". Mengembalikan jumlah yang belum diperiksa."""
    marks = load(analysis_id, root(analysis_id, run_id))["marks"]
    for c in cells:
        if c["source"] == "reasoning":
            c["zero"] = "confirmed" if marks.get(f"nol:{c['cr_id']}_{c['ec_id']}", {}).get("v") == "ok" else "proposed"
    return sum(c.get("zero") == "proposed" for c in cells)
