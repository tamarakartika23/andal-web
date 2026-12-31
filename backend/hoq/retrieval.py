"""Pencarian evidence di koleksi dokumen produk. Parameter mengikuti baseline pipeline_seamless (keputusan 35).

Pencarian eksak dengan numpy; hasilnya sama dengan FAISS IndexFlatIP atas vektor ternormalisasi (keputusan 38)."""
import numpy as np

EC_TOP_K, MMR_LAMBDA, MMR_POOL, MAPPING_TOP_K, ROOF_TOP_K = 8, 0.5, 50, 6, 8
CONFIG = {"ec": f"MMR top_k={EC_TOP_K}, lambda={MMR_LAMBDA}, pool={MMR_POOL}", "mapping": f"top_k={MAPPING_TOP_K} + chunk asal EC", "roof": f"top_k={ROOF_TOP_K}", "threshold": None}


class Index:
    def __init__(self, engine, chunks):
        self.chunks, self.by_id = chunks, {c["chunk_id"]: c for c in chunks}
        self.position = {c["chunk_id"]: n for n, c in enumerate(chunks)}
        self.matrix = engine.embed("indeks", [c["text"] for c in chunks])

    def _order(self, similarity):
        return np.argsort(-similarity, kind="stable")

    def top(self, query, k, always=()):
        """k chunk teratas, ditambah chunk `always` yang belum termasuk. Mengembalikan [(chunk_id, kemiripan, peringkat global)]."""
        s = self.matrix @ query
        order = self._order(s)
        rank = {int(i): r for r, i in enumerate(order, 1)}
        chosen = [int(i) for i in order[:k]]
        chosen += [self.position[c] for c in dict.fromkeys(always) if self.position[c] not in chosen]
        return [(self.chunks[i]["chunk_id"], round(float(s[i]), 4), rank[i]) for i in chosen]

    def mmr(self, query):
        """Maximal marginal relevance, sama dengan select_mmr di notebook 08: mencegah satu dokumen memenuhi semua tempat."""
        s = self.matrix @ query
        order = self._order(s)
        rank, pool = {int(i): r for r, i in enumerate(order, 1)}, [int(i) for i in order[:MMR_POOL]]
        chosen = [pool.pop(0)]
        while pool and len(chosen) < EC_TOP_K:
            repeat = (self.matrix[pool] @ self.matrix[chosen].T).max(axis=1)
            chosen.append(pool.pop(int(np.argmax(MMR_LAMBDA * s[pool] - (1 - MMR_LAMBDA) * repeat))))
        return [(self.chunks[i]["chunk_id"], round(float(s[i]), 4), rank[i]) for i in chosen]

    def block(self, chunk_ids):
        return "\n\n".join(f'<chunk id="{c}">\n{self.by_id[c]["text"]}\n</chunk>' for c in chunk_ids)


def record(item, query, hits):
    return [{"item": item, "query": query, "rank": n, "chunk_id": c, "similarity": s, "global_rank": g} for n, (c, s, g) in enumerate(hits, 1)]
