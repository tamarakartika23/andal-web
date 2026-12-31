"""Prompt HoQ bernomor versi dan skema jawabannya. Prompt yang belum disetujui peneliti tidak dapat dipakai dengan API sungguhan."""
import hashlib
import re
from pathlib import Path

from ..llm import TEXT, _array, _object

FOLDER = Path(__file__).resolve().parent / "prompts"
VERSIONS = {"ekstraksi_ec": "v0.2", "relasi_ec": "v0.1", "wakil_ec": "v0.1", "joint": "v0.2", "atap": "v0.2"}      # v0.2 memindahkan semua input ke bagian INPUT di akhir (keputusan 53); v0.1 disimpan untuk membaca hasil lama
# Isi prompt yang disetujui peneliti, dikunci dengan sha256: mengubah satu huruf saja membatalkan persetujuannya.
APPROVED = {
    "ekstraksi_ec": "f59064ce6c8e7ca4d795d728df236ffe567559f1f6a315a0eab29a741c151523",      # 31 Desember 2026, keputusan 41
    "relasi_ec": "2e2cc21a88f8101f9ef331895e6e28c0f48a8ccebba6689828e673bcefd41265",      # 31 Desember 2026, keputusan 43
    "wakil_ec": "8cfa81fa077bf986cb588a216c7f57d14d8c3a1e40e2c249b518790784e66587",      # 31 Desember 2026, keputusan 44
    "joint": "63440aef7f584303bd45fbeea445de5832eea1c3293ce4b0a460ffe716a44a7c",      # 31 Desember 2026, keputusan 46
    "atap": "9344533bed059e6aad8d6c79cb64e3046a9b532e8cae09799f83855302fc9a88",      # 31 Desember 2026, keputusan 47
}
SLOT = re.compile(r"\{(nama_produk|cr|ec|ec_a|ec_b|chunks|pairs|groups)\}")


def _enum(*values):
    return {"type": "string", "enum": list(values)}


QUOTES = {"type": "array", "items": TEXT}
SUPPORT = ("mendukung", "kondisional", "membantah")
SCHEMAS = {
    "ekstraksi_ec": _object(status=_enum("proposed", "unknown"), unknown_reason=TEXT, ecs=_array(
        ec_name=TEXT, ec_definition=TEXT, measurement_object=TEXT, measurement_condition=TEXT, unit=TEXT, scale_orientation=_enum("searah", "berlawanan"),
        chunk_id=TEXT, quotes=QUOTES, evidence_type=_enum(*SUPPORT), abstraction_note=TEXT, rationale=TEXT)),
    "relasi_ec": _object(labels=_array(pair_id=TEXT, ec_a=TEXT, ec_b=TEXT, relation=_enum("equivalent", "not_equivalent"), reason=TEXT)),
    "wakil_ec": _object(choices=_array(group_id=TEXT, representative_id=TEXT, reason=TEXT)),
    "joint": _object(
        mechanism=TEXT,
        relationship=_object(score=_enum("9", "3", "1", "0", "N/A"), evidence_type=_enum(*SUPPORT, "tidak_ada"), outcome_type=_enum("CR", "proksi", "tidak_ada"),
                             evidence_path=_enum("langsung", "lewat_respons_pengguna", "lewat_EC_lain", "tidak_ada"), chunk_id=TEXT, quotes=QUOTES, rationale=TEXT),
        direction=_object(value=_enum("↑", "↓", "◇", "?"), range_condition=TEXT, chunk_id=TEXT, quotes=QUOTES, rationale=TEXT)),
    "atap": _object(technical_correlation=_enum("+", "-", "0", "?"), condition=TEXT, chunk_id=TEXT, quotes=QUOTES, rationale=TEXT)}


def template(stage, version=None):
    return (FOLDER / f"{stage}_{(version or VERSIONS[stage]).replace('.', '_')}.txt").read_text(encoding="utf-8")


def approved(stage):
    return APPROVED.get(stage) == hashlib.sha256(template(stage).encode()).hexdigest()


def fill(stage, **values):
    """Semua tempat diisi sekaligus, supaya kurung kurawal di dalam dokumen tidak ikut diganti."""
    return SLOT.sub(lambda m: values[m[1]], template(stage))
