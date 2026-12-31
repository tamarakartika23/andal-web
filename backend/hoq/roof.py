"""Modul 4: korelasi teknis antar-EC dinilai AI dari evidence; sinergi dan trade-off dihitung kode."""
from itertools import combinations

from . import evidence, prompting, retrieval
from .ec import text

SIGN = {"↑": 1, "↓": -1}


def interaction(correlation, direction_a, direction_b):
    """(interaksi desain, dasarnya) menurut tabel §7.2. Arah ◇, conflict, dan ? tidak dipaksakan."""
    if correlation == "0":
        return "no_interaction", "tidak ada korelasi teknis"
    if correlation not in ("+", "-"):
        return "unknown", "korelasi teknis belum diketahui"
    if direction_a not in SIGN or direction_b not in SIGN:
        return "unknown", f"arah belum satu arah (A {direction_a}, B {direction_b})"
    same = SIGN[direction_a] * SIGN[direction_b] * (1 if correlation == "+" else -1)
    return ("synergy" if same > 0 else "trade_off"), f"korelasi {correlation}, A {direction_a}, B {direction_b}"


def judge(answer, sent, index):
    value = answer["technical_correlation"]
    issues = evidence.problems(value != "?", answer["chunk_id"], answer["quotes"], sent, index)
    final = "?" if issues else value
    return {"technical_correlation_llm": value, "technical_correlation": final, "condition": answer["condition"], "evidence": evidence.reference(answer["chunk_id"], answer["quotes"], index) if final != "?" else None,
            "rationale": answer["rationale"], "issues": issues, "source": "unknown" if final == "?" else "document"}


def interactions(rows, directions):
    by_ec = {d["ec_id"]: d["direction"] for d in directions}
    out = []
    for r in rows:
        kind, basis = interaction(r["technical_correlation"], by_ec[r["ec_a"]], by_ec[r["ec_b"]])
        out.append({**r, "design_interaction": kind, "interaction_basis": basis})
    return out


def run(engine, product, ecs, directions, index):
    pairs = {f"{a['ec_id']}_{b['ec_id']}": (a, b) for a, b in combinations(ecs, 2)}
    if not pairs:
        engine.save("pairs", [])
        engine.save("retrieval", [])
        return {"ec": len(ecs), "pairs": 0}
    queries = {k: f"{text(a)}\n{text(b)}" for k, (a, b) in pairs.items()}
    vectors = engine.embed("retrieval", list(queries.values()))
    hits = engine.step("retrieval", lambda: {k: index.top(q, retrieval.ROOF_TOP_K) for k, q in zip(pairs, vectors)}, len(pairs), "retrieval", config=retrieval.CONFIG["roof"])
    engine.save("retrieval", [r for k in pairs for r in retrieval.record(k, queries[k], hits[k])])
    sent = {k: [h[0] for h in v] for k, v in hits.items()}
    answers = engine.map("atap", {k: (prompting.fill("atap", nama_produk=product, ec_a=text(a), ec_b=text(b), chunks=index.block(sent[k])), lambda x: x) for k, (a, b) in pairs.items()},
                         prompting.SCHEMAS["atap"], prompting.VERSIONS["atap"])
    rows = engine.step("verifikasi_kutipan", lambda: [{"ec_a": a["ec_id"], "ec_b": b["ec_id"], **judge(answers[k], sent[k], index)} for k, (a, b) in pairs.items()], len(answers))
    rows = engine.step("interaksi_desain", lambda: interactions(rows, directions), len(rows))
    engine.save("pairs", rows)
    return counts(rows, len(ecs))


def counts(rows, ecs):
    return {"ec": ecs, "pairs": len(rows), **{k: sum(r["design_interaction"] == k for r in rows) for k in ("synergy", "trade_off", "no_interaction", "unknown")},
            "correlation_unknown": sum(r["technical_correlation"] == "?" for r in rows), "human": sum("human" in r for r in rows)}
