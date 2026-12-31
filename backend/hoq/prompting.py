"""Prompt HoQ bernomor versi dan skema jawabannya. Prompt yang belum disetujui peneliti tidak dapat dipakai dengan API sungguhan."""
import hashlib
import re
from pathlib import Path

from ..llm import TEXT, _array, _object

FOLDER = Path(__file__).resolve().parent / "prompts"
VERSIONS = {"ekstraksi_ec": "v0.2", "relasi_ec": "v0.1", "wakil_ec": "v0.1", "joint": "v0.2", "usulan_nol": "v0.1", "atap": "v0.2"}      # v0.2 memindahkan semua input ke bagian INPUT di akhir (keputusan 53); v0.1 disimpan untuk membaca hasil lama
# Isi prompt yang disetujui peneliti, dikunci dengan sha256: mengubah satu huruf saja membatalkan persetujuannya.
APPROVED = {
    "usulan_nol": "3de32f3bcdbc6ba4dfcb68d9aeaa22bc854aee417abb3ed68931f4ee9153c08d",      # 31 Desember 2026, keputusan 60
    "ekstraksi_ec": "1f70cc6be94757e6383b753d71b2068173595e0a329297f56541b5698e3102e0",      # v0.2: 31 Desember 2026, keputusan 54
    "relasi_ec": "2e2cc21a88f8101f9ef331895e6e28c0f48a8ccebba6689828e673bcefd41265",      # 31 Desember 2026, keputusan 43
    "wakil_ec": "8cfa81fa077bf986cb588a216c7f57d14d8c3a1e40e2c249b518790784e66587",      # 31 Desember 2026, keputusan 44
    "joint": "4523ae9cf5a2afdc5e2fc2a64ecc1f0caf5ea91260bc562b9e1fd46baddb6aa5",      # v0.2: 31 Desember 2026, keputusan 54
    "atap": "65f6282d9b662a624e8dea37bf75bd95c083bda0882a20803aa15be80985e6f1",      # v0.2: 31 Desember 2026, keputusan 54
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
    "usulan_nol": _object(direct_path=TEXT, indirect_path=TEXT, status=_enum("tidak_ada_mekanisme", "mungkin_ada"), reason=TEXT),
    "atap": _object(technical_correlation=_enum("+", "-", "0", "?"), condition=TEXT, chunk_id=TEXT, quotes=QUOTES, rationale=TEXT)}


def template(stage, version=None):
    return (FOLDER / f"{stage}_{(version or VERSIONS[stage]).replace('.', '_')}.txt").read_text(encoding="utf-8")


def approved(stage):
    return APPROVED.get(stage) == hashlib.sha256(template(stage).encode()).hexdigest()


def fill(stage, **values):
    """Semua tempat diisi sekaligus, supaya kurung kurawal di dalam dokumen tidak ikut diganti."""
    return SLOT.sub(lambda m: values[m[1]], template(stage))
