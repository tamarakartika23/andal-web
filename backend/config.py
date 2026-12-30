"""Pengaturan ANDAL Web. Model, penyedia, parameter, dan ukuran batch mengikuti run riset Revisi ANDAL 2.0."""
import os
import re
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("ANDAL_DATA", ROOT / "data"))
HISTORY = Path(os.environ.get("ANDAL_HISTORY", ROOT / "riwayat"))      # cadangan run yang selesai; ikut ke Git
MAX_HISTORY = 95 * 10**6      # GitHub menolak file di atas 100 MB
DIST = ROOT / "frontend" / "dist"
SCRIPTS = ROOT / "backend" / "andal"
PROMPTS = ROOT / "backend" / "prompts"

ENV_FILE = ROOT / ".env"
KEY_NAME = "OPENROUTER_API_KEY"
API_URL = "https://openrouter.ai/api/v1"

# Setelan setiap model disalin dari run riset. cost = USD dan detik per satuan: ulasan (ekstraksi, polaritas) atau pasangan dan panggilan (relasi).
# measured = False berarti tahap itu belum pernah dijalankan dengan model ini, jadi angkanya hanya taksiran dari harga dan pola token.
_QWEN = {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "frequency_penalty": 0, "presence_penalty": 0, "repetition_penalty": 1.0}


def _cost(usd, seconds, measured=True):
    return {"usd": usd, "seconds": seconds, "measured": measured}


CATALOG = {
    "qwen": {
        "name": "Qwen3.5 397B (non-thinking)", "model": "qwen/qwen3.5-397b-a17b", "tag": "deepinfra/fp8", "provider": "DeepInfra",
        "params": {"reasoning": {"enabled": False}, **_QWEN}, "timeout": 600,
        "notes": {"relasi": "Pada riset, arah parent-child sering terbalik. Penggabungan CR tidak memakai arah itu."},
        "cost": {"ekstraksi": _cost(0.0357 / 30, 4), "polaritas": _cost(0.0266 / 23, 3), "relasi": _cost(0.3342 / 926, 46)}},
    "qwen_thinking": {
        "name": "Qwen3.5 397B (thinking)", "model": "qwen/qwen3.5-397b-a17b", "tag": "deepinfra/fp8", "provider": "DeepInfra",
        "params": {"reasoning": {"enabled": True}, **_QWEN}, "timeout": 1800,
        "notes": {"semua": "Paling mahal dan paling lambat, terutama untuk relasi."},
        "cost": {"ekstraksi": _cost(0.1873 / 10, 85), "polaritas": _cost(0.1607 / 9, 78), "relasi": _cost(0.006, 600, False)}},
    "deepseek": {
        "name": "DeepSeek V4.1 Flash", "model": "deepseek/deepseek-v4.1-flash", "tag": "deepinfra/fp8", "provider": "DeepInfra",
        "params": {}, "timeout": 600, "notes": {},
        "cost": {"ekstraksi": _cost(0.0413 / 30, 13), "polaritas": _cost(0.0202 / 23, 9), "relasi": _cost(0.2921 / 946, 55)}},
    "llama": {
        "name": "Llama 4 Maverick", "model": "meta-llama/llama-4-maverick", "tag": "parasail/fp8", "provider": "Parasail",
        "params": {"temperature": 1.0, "top_p": 1.0, "top_k": 0, "frequency_penalty": 0, "presence_penalty": 0, "repetition_penalty": 1.0}, "timeout": 600,
        "notes": {"semua": "Temperature 1, jadi hasil antar-run dapat lebih berubah-ubah."},
        "cost": {"ekstraksi": _cost(0.0043 / 10, 2), "polaritas": _cost(0.0089 / 23, 2), "relasi": _cost(0.00016, 30, False)}},
}
STAGES = ["ekstraksi", "polaritas", "relasi", "wakil"]
CHOOSABLE = STAGES[:3]      # rumusan wakil selalu memakai model relasi
DEFAULTS = {"ekstraksi": "qwen", "polaritas": "deepseek", "relasi": "deepseek"}

SEED = 20261221          # mengacak ID kandidat dan urutan pasangan, sama dengan riset
PAIRS_PER_CALL = 20

# Penyaring pasangan. Model, top-k, dan ambang = baseline riset (Konsolidasi dan Hierarki, notebook 04): recall equivalent 11 dari 12 terhadap label semua pasangan.
EMBEDDING = {"name": "OpenAI text-embedding-3-large", "model": "openai/text-embedding-3-large", "tag": "openai", "dimensions": 3072,
             "usd_per_token": 0.13 / 1e6, "timeout": 120, "top_k": 10, "threshold": 0.50}
EMBED_PER_CALL = 256
PAIRINGS = ["embedding", "semua"]
DEFAULT_PAIRING = "embedding"      # run dari versi sebelum ada pilihan ini memakai "semua"
GROUPS_PER_CALL = 10
MAX_ATTEMPTS = 3
PARALLEL = 4


_session_key = ""      # key dari halaman web yang tidak disimpan ke file


def key_info():
    """(key, asalnya). Urutan: diisi di web, .env folder ini, environment, lalu .env di folder induk. Dibaca ulang setiap kali."""
    sources = [(_session_key, "web, hanya sampai aplikasi ditutup"), (dotenv_values(ENV_FILE).get(KEY_NAME), "file .env ANDAL Web"),
               (os.environ.get(KEY_NAME), "environment komputer"), *((dotenv_values(p / ".env").get(KEY_NAME), f"file .env di {p.name}") for p in list(ROOT.parents)[:2])]
    return next(((k.strip(), where) for k, where in sources if k and k.strip()), ("", ""))


def api_key():
    return key_info()[0]


def set_key(key, remember):
    """Simpan key di memori, atau di .env folder ini (diabaikan Git). key kosong = lupakan. Baris lain di .env tidak diubah."""
    global _session_key
    _session_key = "" if remember else key
    if not remember and key:
        return
    old = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.is_file() else []
    lines = [x for x in old if not re.match(rf"\s*(?:export\s+)?{KEY_NAME}\s*=", x)] + ([f"{KEY_NAME}={key}"] if key else [])
    if lines == old:
        return
    fd = os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("".join(x + "\n" for x in lines))
