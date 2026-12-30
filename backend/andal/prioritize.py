#!/usr/bin/env python3
"""Portable ANDAL flat prioritization; no network calls or external dependencies."""
import argparse
import csv
import hashlib
import json
import math
import statistics as stats
from collections import defaultdict
from pathlib import Path

TOL = 1e-12
SCORES = {-1, -.5, 0, .5, 1}
COLS = ["id_master", "rumusan_cr", "jumlah_evidence", "frekuensi",
        "jumlah_review_dinilai", "polaritas_rata_rata", "importance", "satisfaction",
        "opportunity", "ranking", "opportunity_threshold", "kategori_opportunity",
        "wilayah_opportunity", "kategori_ipa_kano", "status_evidence", "evidence_terbatas",
        "kandidat_hoq"]
UNDEF = "tidak terdefinisi"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def mean_or_none(values):
    values = [v for v in values if v is not None]
    return stats.mean(values) if values else None

def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def calculate(master, reviews=None):
    require(isinstance(master, list), "Master CR must be a list")
    texts = None
    if reviews is not None:
        require(isinstance(reviews, list), "Reviews must be a list")
        texts = {}
        for r in reviews:
            rid, txt = r["review_id"], r["review_text"]
            require(isinstance(rid,str) and bool(rid) and isinstance(txt,str), "Invalid review ID or text")
            require(rid not in texts, f"Duplicate review ID {rid}")
            texts[rid] = txt

    rows, pooled_n, pooled_ss = [], 0, 0.0
    seen_master, seen_evidence, source_to_master = set(), set(), {}
    for m in master:
        mid = m["id_master"]
        require(isinstance(mid,str) and bool(mid) and mid not in seen_master, f"Invalid or duplicate Master ID {mid}")
        seen_master.add(mid)
        require(m["aspect_type"] == "product", f"Non-product Master CR {mid}")
        require(isinstance(m["rumusan_cr"],str) and bool(m["rumusan_cr"].strip()), f"No CR wording {mid}")
        ev = m["evidence"]
        require(isinstance(ev,list) and bool(ev), f"No evidence {mid}")
        by_review = defaultdict(list)
        for e in ev:
            rid, orig, eid = e["review_id"], e["id_asal"], e["id_evidence"]
            require(all(isinstance(i,str) and bool(i) for i in (rid,orig,eid)), f"Invalid evidence IDs {mid}")
            key = (rid, orig, eid)
            require(key not in seen_evidence, f"Duplicate evidence {key}")
            seen_evidence.add(key)
            require(source_to_master.setdefault((rid,orig),mid)==mid, f"Source CR split across masters {orig}")
            quote, rated, score = e["kutipan"], e["dinilai"], e["skor"]
            require(isinstance(quote,str) and bool(quote.strip()), f"No quote {key}")
            if texts is not None:
                require(rid in texts and quote in texts[rid], f"Quote not literal in source {key}")
            require(type(rated) is bool and type(score) in (int,float) and score in SCORES, f"Invalid polarity {key}")
            require(rated or score==0, f"Unassessed placeholder must be 0 {key}")
            by_review[rid]
            if rated:
                by_review[rid].append(score)
        rated_reviews = [stats.mean(v) for v in by_review.values() if v]
        n = len(rated_reviews)
        if n>=2:
            pooled_n += n-1
            pooled_ss += stats.variance(rated_reviews)*(n-1)
        rows.append(dict(id_master=mid,rumusan_cr=m["rumusan_cr"],jumlah_evidence=len(ev),
                         frekuensi=len(by_review),jumlah_review_dinilai=n,
                         polaritas_rata_rata=mean_or_none(rated_reviews)))

    sigma = math.sqrt(pooled_ss/pooled_n) if pooled_n else None
    k = math.ceil((1.96*sigma/.25)**2) if sigma is not None and sigma>0 else None
    f = [r["frekuensi"] for r in rows]
    fmin,fmax = (min(f),max(f)) if f else (None,None)
    equal = bool(f) and fmin==fmax
    for r in rows:
        r["importance"] = None if equal else (r["frekuensi"]-fmin)/(fmax-fmin)
    valid_s = [r for r in rows if r["polaritas_rata_rata"] is not None]
    reference = [r for r in valid_s if k is not None and r["jumlah_review_dinilai"]>=k]
    fallback = not bool(reference)
    if fallback:
        reference = valid_s
    sv = [r["polaritas_rata_rata"] for r in reference]
    smin,smax = (min(sv),max(sv)) if sv else (None,None)
    zero_range = bool(sv) and smin==smax
    for r in rows:
        s,i = r["polaritas_rata_rata"],r["importance"]
        s = None if s is None else .5 if zero_range else min(1,max(0,(s-smin)/(smax-smin)))
        r["satisfaction"] = s
        r["opportunity"] = None if i is None or s is None else i+max(i-s,0)
        n=r["jumlah_review_dinilai"]
        r["status_evidence"]="tidak ada skor" if n==0 else "cukup" if k is not None and n>=k else "terbatas"
        r["evidence_terbatas"]=r["status_evidence"]!="cukup"
    a,b=(mean_or_none(r[key] for r in rows) for key in ("importance","satisfaction"))
    ib,sb=(mean_or_none(r[key] for r in reference) for key in ("importance","satisfaction"))
    threshold=mean_or_none(r["opportunity"] for r in rows)
    rounds=sorted((round(r["opportunity"],12) for r in rows if r["opportunity"] is not None),reverse=True)
    rank={}
    for ix,o in enumerate(rounds,1):
        rank.setdefault(o,ix)
    for r in rows:
        i,s,o=r["importance"],r["satisfaction"],r["opportunity"]
        r["ranking"]=rank[round(o,12)] if o is not None else None
        r["opportunity_threshold"]=threshold
        r["kategori_opportunity"]="belum dapat ditentukan" if o is None else "high opportunity" if o>threshold+TOL else "low or equal opportunity"
        region=UNDEF if None in (i,s,a,b) else "underserved" if i>=a+s*(1-a)-TOL else "overserved" if s>b+i*(1-b)+TOL else "appropriately served"
        r["wilayah_opportunity"]=region
        r["kandidat_hoq"]=region=="underserved"
        r["kategori_ipa_kano"]=UNDEF if None in (i,s,ib,sb) else (
            "must-be" if s>=sb else "one-dimensional") if i>=ib else ("attractive" if s>=sb else "indifferent")
    rows.sort(key=lambda r:(r["ranking"] is None,r["ranking"] or 0,-r["frekuensi"],r["id_master"]))
    warnings=[]
    if not rows: warnings.append("No product Master CR; no prioritization.")
    if equal: warnings.append("Uniform frequency: importance, opportunity and IPA-Kano undefined.")
    if fallback: warnings.append("No CR met evidence threshold; all valid scored CR used as fallback satisfaction reference.")
    if zero_range: warnings.append("Zero satisfaction reference range: S=0.5 for scored CR.")
    if not valid_s: warnings.append("No assessed polarity; satisfaction and opportunity undefined.")
    if texts is None: warnings.append("Literal evidence not verified against original reviews.")
    if any(r["importance"]==0 for r in rows): warnings.append("Minimum frequency yields I=0 and O=0 where score is valid regardless of severity.")
    if any(r["importance"]==1 for r in rows): warnings.append("Maximum frequency yields underserved whenever satisfaction is valid.")
    report={"status":"calculated; not externally validated","mode":"portable flat prioritization",
            "jumlah_master_cr":len(rows),"jumlah_evidence":len(seen_evidence),
            "jumlah_kandidat_hoq":sum(r["kandidat_hoq"] for r in rows),
            "jumlah_opportunity_valid":len(rounds),"frekuensi_min":fmin,"frekuensi_maks":fmax,
            "k_min_evidence":k,"sigma_gabungan":sigma,"acuan_satisfaction_cadangan":fallback,
            "jumlah_cr_acuan_satisfaction":len(reference),"s_min_acuan":smin,"s_max_acuan":smax,
            "garis_importance_ipa_kano":ib,"garis_satisfaction_ipa_kano":sb,
            "batas_a_wilayah_jeong":a,"batas_b_wilayah_jeong":b,"opportunity_threshold":threshold,
            "warnings":warnings}
    return rows, report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("master",type=Path)
    p.add_argument("--out-dir",required=True,type=Path)
    p.add_argument("--reviews",type=Path)
    args=p.parse_args()
    rows,report=calculate(load(args.master),load(args.reviews) if args.reviews else None)
    report["input_sha256"]={"master_cr":hash_file(args.master),"reviews":hash_file(args.reviews) if args.reviews else None}
    args.out_dir.mkdir(parents=True,exist_ok=True)
    names=["prioritisasi_cr.csv","kandidat_hoq.csv","evaluation_report.json"]
    require(not any((args.out_dir/n).exists() for n in names),"Output already exists; choose a new run directory")
    for name,data in zip(names,[rows,[r for r in rows if r["kandidat_hoq"]]]):
        with (args.out_dir/name).open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=COLS);w.writeheader();w.writerows(data)
    (args.out_dir/names[-1]).write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))

if __name__=="__main__":
    main()

