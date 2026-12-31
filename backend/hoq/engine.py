"""Pelaksana bersama modul HoQ: folder run modul, panggilan API dengan cache, dan execution log."""
import base64
import json
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import numpy as np

from .. import config as cfg
from .. import llm, runs
from ..runs import UserError
from .products import now

ALGORITHM_VERSION = "hoq-0.1"
ANALYSIS_ID = re.compile(r"^H-[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$")
MODULES = ("ec", "mapping", "roof", "priority")
RUN_ID = re.compile(r"^(?:ec|mapping|roof|priority)-[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$")
STAGE_MODELS = {"ec": ["ekstraksi_ec", "relasi_ec", "wakil_ec"], "mapping": ["joint", "usulan_nol"], "roof": ["atap"], "priority": []}


def analysis_folder(analysis_id):
    path = cfg.DATA / "hoq" / analysis_id
    if not ANALYSIS_ID.match(analysis_id) or not (path / "hoq.json").is_file():
        raise UserError("Analisis HoQ tidak ditemukan.")
    return path


def new_id(prefix):
    return f"{prefix}-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"


def run_folder(analysis_id, run_id):
    path = analysis_folder(analysis_id) / run_id.split("-")[0] / run_id
    if not RUN_ID.match(run_id) or not (path / "manifest.json").is_file():
        raise UserError(f"Run modul {run_id} tidak ditemukan.")
    return path


def output(analysis_id, run_id, name):
    """Keluaran modul yang sudah selesai. Versi terkoreksi adalah run tersendiri, jadi versinya mengikuti run yang dipilih."""
    path = run_folder(analysis_id, run_id)
    manifest = runs.read_json(path / "manifest.json")
    if manifest["status"] != "done":
        raise UserError(f"Run modul {run_id} belum selesai.")
    version = manifest["output_version"]
    file = path / version / f"{name}.json"
    if not file.is_file():
        raise UserError(f"Keluaran {name} versi {version} tidak ada di {run_id}.")
    return runs.read_json(file)


def vector_file(text):
    key = runs.sha([cfg.EMBEDDING["model"], text])
    return cfg.DATA / "vektor" / key[:2] / f"{key}.json"


class Engine:
    """Satu run modul. Jawaban yang lolos disimpan per analisis menurut model, setelan, dan prompt lengkap (yang memuat evidence dan skema)."""

    def __init__(self, analysis_id, path, trigger="first_run", use_cache=True, stop=None, report=None):
        self.path, self.trigger, self.use_cache, self.stop = path, trigger, use_cache, stop or threading.Event()
        self.manifest = runs.read_json(path / "manifest.json")
        self.report = report or (lambda substage, done, total: None)      # kemajuan untuk layar
        self.cache, self.lock = analysis_folder(analysis_id) / "cache", threading.Lock()

    def log(self, substage, kind, **row):
        base = {"run_id": self.manifest["module_run_id"], "module": self.manifest["module"], "substage": substage, "execution_id": uuid.uuid4().hex[:12], "kind": kind, "item": None,
                "model": None, "provider": None, "params": None, "prompt_version": None, "input_tokens": None, "cached_tokens": None, "output_tokens": None, "reasoning_tokens": None,
                "total_tokens": None, "cost_usd": None, "started": None, "ended": now(), "seconds": None, "attempt": None, "cache": None, "status": "ok", "error": None, "trigger": self.trigger}
        row = base | row
        if row["input_tokens"] is not None or row["output_tokens"] is not None:      # cache dan reasoning sudah termasuk di dalamnya
            row["total_tokens"] = (row["input_tokens"] or 0) + (row["output_tokens"] or 0)
        with self.lock, open(self.path / "log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def step(self, substage, work, count_in, kind="deterministic", **extra):
        """Jalankan tahap tanpa LLM dan catat jumlah masuk dan keluarnya."""
        begun, t = now(), time.perf_counter()
        try:
            result = work()
        except Exception as e:
            self.log(substage, kind, started=begun, seconds=round(time.perf_counter() - t, 3), status="failed", error=f"{type(e).__name__}: {e}"[:300], algorithm=ALGORITHM_VERSION, count_in=count_in)
            raise
        self.log(substage, kind, started=begun, seconds=round(time.perf_counter() - t, 3), algorithm=ALGORITHM_VERSION, count_in=count_in,
                 count_out=len(result) if hasattr(result, "__len__") else None, **extra)
        return result


    def _api_log(self, substage, item, **extra):
        def write(row):
            begun = datetime.fromtimestamp(time.time() - row["seconds"]).astimezone().isoformat(timespec="seconds")
            used = {k: row.get(k) for k in ("model", "provider", "input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens", "cost_usd")}
            self.log(substage, extra.get("kind", "llm"), item=item, started=begun, seconds=row["seconds"], attempt=row["attempt"], cache="miss", status="failed" if row["error"] else "ok",
                     error=row["error"], **used, **{k: v for k, v in extra.items() if k != "kind"})
        return write

    def ask(self, substage, item, prompt, schema, check, prompt_version):
        m = self.manifest["models"][substage]
        full = prompt + llm.SUFFIX + json.dumps(schema, ensure_ascii=False)
        key = runs.cache_key(m, full)
        file = self.cache / key[:2] / f"{key}.json"
        if self.use_cache and file.is_file():
            self.log(substage, "llm", item=item, model=m["model"], params=m["params"], prompt_version=prompt_version, cache="hit")
            return check(runs.read_json(file))

        def once(info):
            text, used = llm.send(substage, full, m)
            info.update(used)
            if not str(info["model"]).startswith(m["model"]) or info["provider"] != m["provider"]:
                raise llm.FatalError(f"Yang menjawab {info['model']} di {info['provider']}, bukan {m['model']} di {m['provider']}.")
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip())
            answer = llm.conform(json.loads(text), schema)
            return answer, check(answer)
        answer, result = llm._attempts(substage, once, self._api_log(substage, item, params=m["params"], prompt_version=prompt_version), self.stop.is_set)
        runs.write_json(file, answer)
        return result

    def map(self, substage, jobs, schema, prompt_version):
        """{kunci: (prompt, check)} dijalankan paralel. Berhenti dengan pesan bila ada yang gagal; yang berhasil tetap tersimpan."""
        self.save(f"../prompt_{substage}", {"prompt_version": prompt_version, "schema": schema, "calls": len(jobs), "items": [{"id": k, "prompt": j[0]} for k, j in list(jobs.items())[:50]]})
        results, failed = {}, {}
        self.report(substage, 0, len(jobs))
        pool = ThreadPoolExecutor(cfg.PARALLEL)
        todo = {pool.submit(self.ask, substage, k, prompt, schema, check, prompt_version): k for k, (prompt, check) in jobs.items()}
        try:
            for f in as_completed(todo):
                try:
                    results[todo[f]] = f.result()
                except ValueError as e:
                    failed[todo[f]] = str(e)
                self.report(substage, len(results) + len(failed), len(jobs))
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        if self.stop.is_set():
            raise InterruptedError
        if failed:
            raise UserError(f"{len(failed)} dari {len(jobs)} panggilan {substage} gagal: {next(iter(failed.values()))} Jalankan lagi; yang berhasil tidak diulang.")
        return {k: results[k] for k in jobs}

    def embed(self, substage, texts):
        """Matriks vektor ternormalisasi sesuai urutan texts. Vektor disimpan per teks dan dipakai bersama semua analisis,
        jadi dokumen yang tidak berubah tidak di-embedding ulang."""
        files = {}
        for t in dict.fromkeys(texts):
            files[t] = vector_file(t)
        new = [t for t, f in files.items() if not f.is_file()]
        if len(files) > len(new):
            self.log(substage, "embedding", model=cfg.EMBEDDING["model"], cache="hit", count_in=len(files) - len(new))
        for i in range(0, len(new), 64):
            part = new[i:i + 64]
            self.report(substage, i, len(new))
            try:
                vectors = llm.embed(part, self._api_log(substage, f"{i + 1}-{i + len(part)}", kind="embedding", count_in=len(part)), self.stop.is_set)
            except ValueError as e:
                raise UserError(f"Embedding gagal: {e} Jalankan lagi; yang berhasil tidak diulang.") from e
            for t, v in zip(part, vectors):
                runs.write_json(files[t], base64.b64encode(np.asarray(v, dtype="<f4").tobytes()).decode())
        out = np.stack([np.frombuffer(base64.b64decode(runs.read_json(files[t])), dtype="<f4") for t in texts])
        return out / np.linalg.norm(out, axis=1, keepdims=True)

    def save(self, name, value):
        runs.write_json(self.path / self.manifest["output_version"] / f"{name}.json", value)


def read_log(path):
    f = path / "log.jsonl"
    text = f.read_text(encoding="utf-8", errors="ignore") if f.is_file() else ""
    return [json.loads(x) for x in text.split("\n")[:-1]]      # baris terakhir yang belum ditutup sedang ditulis


def summarize(rows):
    """Ringkasan per subtahap. Token cache dan reasoning sudah termasuk di input dan output, jadi tidak dijumlahkan lagi.
    None berarti tidak berlaku untuk subtahap itu."""
    out = []
    for name in dict.fromkeys(r["substage"] for r in rows):
        mine = [r for r in rows if r["substage"] == name]
        api = [r for r in mine if r["kind"] in ("llm", "embedding")]
        sent = [r for r in api if r["cache"] != "hit"]
        total = lambda k: sum(r[k] or 0 for r in sent) if api else None
        out.append({"substage": name, "kind": mine[0]["kind"], "calls": len(sent) if api else None, "cached": sum(r["cache"] == "hit" for r in api) if api else None,
                    "failed": sum(r["status"] == "failed" for r in mine), "input_tokens": total("input_tokens"), "output_tokens": total("output_tokens"), "cost_usd": total("cost_usd"),
                    "seconds": round(sum(r["seconds"] or 0 for r in mine), 3)})
    return out
