"""Prompt HoQ bernomor versi dan skema jawabannya. Status: DRAF, menunggu persetujuan peneliti sebelum dipakai dengan API sungguhan."""
import re
from pathlib import Path

from ..llm import TEXT, _array, _object

FOLDER = Path(__file__).resolve().parent / "prompts"
VERSIONS = dict.fromkeys(("ekstraksi_ec", "relasi_ec", "wakil_ec", "joint", "atap"), "v0.1")
APPROVED = set()      # {(tahap, versi)} yang sudah disetujui peneliti; yang lain ditolak pelaksana kecuali untuk pengujian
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


def template(stage):
    return (FOLDER / f"{stage}_{VERSIONS[stage].replace('.', '_')}.txt").read_text(encoding="utf-8")


def fill(stage, **values):
    """Semua tempat diisi sekaligus, supaya kurung kurawal di dalam dokumen tidak ikut diganti."""
    return SLOT.sub(lambda m: values[m[1]], template(stage))
