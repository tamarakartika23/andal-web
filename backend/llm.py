"""Pemanggil OpenRouter. API key tidak pernah ditulis ke log, hasil run, atau dikirim balik ke browser."""
import json
import re
import time

import httpx

from . import config as cfg


class FatalError(Exception):
    """Galat yang akan berulang (key salah, saldo habis, model berbeda). Seluruh run dihentikan."""


def _object(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _array(**properties):
    return {"type": "array", "items": _object(**properties)}


TEXT, BOOL = {"type": "string"}, {"type": "boolean"}
RELATIONS = ["equivalent", "a_parent_of_b", "b_parent_of_a", "related", "unrelated"]
SCHEMAS = {
    "ekstraksi": _object(customer_requirements=_array(
        rumusan_cr=TEXT, aspect_type={"type": "string", "enum": ["product", "non_product", "uncertain"]},
        evidence=_array(review_id=TEXT, kutipan=TEXT))),
    "polaritas": _object(penilaian_polaritas=_array(
        id_cr_lokal=TEXT, id_evidence=TEXT, dinilai=BOOL, alasan=TEXT,
        skor={"type": "string", "enum": ["-1", "-0.5", "0", "0.5", "1"]})),
    "relasi": _object(hasil_klasifikasi=_array(
        pair_id=TEXT, id_cr_a=TEXT, id_cr_b=TEXT, relation={"type": "string", "enum": RELATIONS}, perlu_review=BOOL, alasan=TEXT)),
    "wakil": _object(hasil=_array(id_kelompok=TEXT, id_wakil=TEXT, alasan=TEXT)),
}
SUFFIX = """

BENTUK JSON
Jawab hanya dengan satu objek JSON yang memenuhi skema di bawah, tanpa teks lain dan tanpa blok kode. Nilai yang bertipe string,
termasuk pilihan enum berupa angka, ditulis di dalam tanda kutip.
"""
PROMPT_FILES = {"ekstraksi": "01_ekstraksi.txt", "polaritas": "03_polaritas.txt",
                "relasi": "05_klasifikasi_relasi_v0_1.txt", "wakil": "06_pemilihan_wakil_v1_0.txt"}


def prompt_text(stage):
    return (cfg.PROMPTS / PROMPT_FILES[stage]).read_text(encoding="utf-8")


def fill(stage, **values):
    """Isi semua placeholder sekaligus, supaya kurung kurawal di dalam ulasan tidak ikut diganti."""
    return re.sub(r"\{(nama_produk|blok_ulasan|blok_cr|daftar_pasangan|daftar_kelompok)\}",
                  lambda m: values[m[1]], prompt_text(stage))


def conform(value, schema, path="jawaban"):
    """Cocokkan jawaban dengan skema. Angka yang sama dengan pilihan enum diubah menjadi teksnya (0.5 -> "0.5")."""
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict) or set(value) != set(schema["required"]):
            raise ValueError(f"{path}: field tidak sesuai skema")
        return {k: conform(value[k], s, f"{path}.{k}") for k, s in schema["properties"].items()}
    if kind == "array":
        if not isinstance(value, list):
            raise ValueError(f"{path}: bukan daftar")
        return [conform(v, schema["items"], f"{path}[{i}]") for i, v in enumerate(value)]
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{path}: bukan true/false")
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool) and "enum" in schema:
        value = f"{value:g}"
    if not isinstance(value, str) or value not in schema.get("enum", [value]):
        raise ValueError(f"{path}: nilai tidak sah")
    return value


def parse(text, stage):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    return conform(json.loads(text), SCHEMAS[stage])      # JSONDecodeError adalah ValueError


def _post(path, body, timeout):
    key = cfg.api_key()
    if not key:
        raise FatalError("API key OpenRouter belum diisi. Isi di halaman Run ANDAL atau Riwayat run, lalu lanjutkan.")
    r = httpx.post(f"{cfg.API_URL}/{path}", json=body, headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    if r.status_code in (400, 401, 402, 403, 404):
        hint = {401: "API key ditolak", 402: "Saldo OpenRouter habis", 404: "Model atau penyedia tidak tersedia"}
        raise FatalError(f"{hint.get(r.status_code, 'Permintaan ditolak')} (HTTP {r.status_code}): {r.text[:200]}")
    if r.status_code != 200:
        raise httpx.HTTPError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json()


def send(stage, prompt, m):
    """Satu permintaan ke model m. Mengembalikan (teks jawaban, info pemakaian). Diganti tiruan pada pengujian."""
    d = _post("chat/completions", {
        "model": m["model"], "messages": [{"role": "user", "content": prompt}], **m["params"], "usage": {"include": True},
        "provider": {"order": [m["tag"]], "allow_fallbacks": False, "require_parameters": True}}, m["timeout"])
    if not d.get("choices"):
        raise httpx.HTTPError(f"Galat penyedia: {str(d.get('error'))[:200]}")
    u = d.get("usage") or {}
    info = {"model": d.get("model"), "provider": d.get("provider"), "finish_reason": d["choices"][0].get("finish_reason"),
            "input_tokens": u.get("prompt_tokens"), "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
            "output_tokens": u.get("completion_tokens"),
            "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"), "cost_usd": u.get("cost")}
    return d["choices"][0]["message"].get("content"), info


def send_embedding(texts):
    """Satu permintaan embedding. Mengembalikan (daftar vektor sesuai urutan teks, info pemakaian). Diganti tiruan pada pengujian."""
    m = cfg.EMBEDDING
    d = _post("embeddings", {"model": m["model"], "input": texts, "encoding_format": "float",
                             "provider": {"order": [m["tag"]], "allow_fallbacks": False}}, m["timeout"])
    if not isinstance(d.get("data"), list):
        raise httpx.HTTPError(f"Galat penyedia: {str(d.get('error'))[:200]}")
    u = d.get("usage") or {}
    cost = u.get("cost")
    if cost is None and u.get("prompt_tokens") is not None:
        cost = u["prompt_tokens"] * m["usd_per_token"]
    info = {"model": d.get("model"), "provider": d.get("provider"), "input_tokens": u.get("prompt_tokens"), "cost_usd": cost}
    return [x["embedding"] for x in sorted(d["data"], key=lambda x: x["index"])], info


def _attempts(stage, once, log, stopped):
    """Ulangi once(info) sampai berhasil, atau lempar ValueError setelah MAX_ATTEMPTS. once mengisi info supaya percobaan gagal pun tercatat pemakaiannya."""
    error = None
    for attempt in range(1, cfg.MAX_ATTEMPTS + 1):
        if stopped():
            raise InterruptedError
        start, info, wait = time.time(), {}, False
        try:
            result, error = once(info), None
            return result
        except FatalError as e:
            error = str(e)
            raise
        except httpx.HTTPError as e:
            error, wait = f"{type(e).__name__}: {e}"[:300], True
        except ValueError as e:
            error = str(e)[:300]
            if info.get("finish_reason") == "length":
                error = "Jawaban terpotong. " + error
        finally:
            log({"stage": stage, "attempt": attempt, "seconds": round(time.time() - start, 2), "error": error, **info})
        if wait and attempt < cfg.MAX_ATTEMPTS:
            time.sleep(2 * 2 ** (attempt - 1))
    raise ValueError(error)


def call(stage, prompt, check, log, stopped, m):
    """Panggil sampai jawaban lolos `check`. Mengembalikan hasil check, atau melempar ValueError setelah MAX_ATTEMPTS."""
    full = prompt + SUFFIX + json.dumps(SCHEMAS[stage], ensure_ascii=False)

    def once(info):
        text, used = send(stage, full, m)
        info.update(used)
        if not str(info["model"]).startswith(m["model"]) or info["provider"] != m["provider"]:
            raise FatalError(f"Yang menjawab {info['model']} di {info['provider']}, bukan {m['model']} di {m['provider']}.")
        if m["params"].get("reasoning") == {"enabled": False} and (info.get("reasoning_tokens") or 0) > 0:
            raise FatalError("Reasoning tetap aktif meskipun diminta mati.")
        return check(parse(text, stage))
    return _attempts(stage, once, log, stopped)


def embed(texts, log, stopped):
    """Vektor untuk setiap teks, sesuai urutannya."""
    m = cfg.EMBEDDING

    def once(info):
        vectors, used = send_embedding(texts)
        info.update(used)
        if m["model"].split("/")[-1] not in str(info["model"]):
            raise FatalError(f"Yang menjawab {info['model']}, bukan {m['model']}.")
        if len(vectors) != len(texts) or any(len(v) != m["dimensions"] for v in vectors):
            raise ValueError("Jumlah atau ukuran vektor embedding tidak sesuai")
        return vectors
    return _attempts("embedding", once, log, stopped)


def test_connection():
    """Memeriksa key tanpa biaya."""
    key = cfg.api_key()
    if not key:
        return {"ok": False, "message": "API key OpenRouter belum diisi."}
    try:
        r = httpx.get(f"{cfg.API_URL}/key", headers={"Authorization": f"Bearer {key}"}, timeout=20)
    except httpx.HTTPError as e:
        return {"ok": False, "message": f"OpenRouter tidak dapat dihubungi ({type(e).__name__}). Periksa internet, proxy, atau firewall."}
    if r.status_code != 200:
        return {"ok": False, "message": f"OpenRouter menolak key ini (HTTP {r.status_code})."}
    left = r.json().get("data", {}).get("limit_remaining")
    return {"ok": True, "message": "Terhubung ke OpenRouter." + (f" Sisa batas key: ${left:.2f}." if isinstance(left, (int, float)) else "")}
