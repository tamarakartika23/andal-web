#!/usr/bin/env python3
"""Lossless, joinable ANDAL stage CSV exports (no new semantic decisions)."""
import argparse,csv,json,shutil,collections
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('run_dir',type=Path);p.add_argument('output_dir',type=Path)
a=p.parse_args();r=a.run_dir;o=a.output_dir
if o.exists() and any(o.iterdir()):raise SystemExit('Output directory must be empty; do not overwrite exports')
o.mkdir(parents=True,exist_ok=True)
def read(n):return json.loads((r/(n+'.json')).read_text(encoding='utf-8-sig'))
def scalar(x):return json.dumps(x,ensure_ascii=False,separators=(',',':')) if isinstance(x,(dict,list)) else x
index=[]
def export(name,rows,fields=None,unit='record'):
    rows=list(rows)
    if fields is None:fields=list(dict.fromkeys(k for x in rows for k in x))
    if not fields:raise ValueError('Missing schema '+name)
    path=o/(name+'.csv')
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='raise');w.writeheader()
        for x in rows:w.writerow({k:scalar(v) for k,v in x.items()})
    with path.open(encoding='utf-8-sig',newline='') as f:assert sum(1 for _ in csv.DictReader(f))==len(rows)
    index.append(dict(file=path.name,rows=len(rows),unit=unit))
def without(x,*keys):return {k:v for k,v in x.items() if k not in keys}
def ids(x,k):return {k:x[k]}
reviews=read('reviews');extraction=read('extraction');polarity=read('polarity');candidates=read('exact_candidates');master=read('master_cr');mapping=read('source_to_master')
reviews_by={str(x['review_id']):x for x in reviews};ex_by={str(x['review_id']):x for x in extraction}; maps={x['id_cr_lokal']:x for x in mapping}
assert len(reviews_by)==len(reviews)==len(ex_by)==len(extraction) and reviews_by.keys()==ex_by.keys()
export('01_reviews',reviews,unit='review')
if (r/'preprocessing.json').exists():export('00_preprocessing',read('preprocessing'),unit='review')
crs=[];evs=[];empty=[];loc={};ev_index={}
for v in reviews:
 rid=str(v['review_id']);cs=ex_by[rid]['cr']
 if not cs:empty.append(dict(review_id=rid,status='NO_CR' if v['review_text'].strip() else 'NO_FREE_TEXT'))
 for n,c in enumerate(cs,1):
  cid=c['id_cr_lokal'];assert cid not in loc;loc[cid]=c
  crs.append(dict(review_id=rid,no_cr=n,**without(c,'evidence')))
  for e in c['evidence']:
   k=(cid,e['id_evidence']);assert k not in ev_index and str(e['review_id'])==rid and e['kutipan'] in v['review_text'];ev_index[k]=e
   evs.append(dict(id_cr_lokal=cid,rumusan_cr=c['rumusan_cr'],aspect_type=c['aspect_type'],**e))
export('02_extraction_cr',crs,['review_id','no_cr','id_cr_lokal','rumusan_cr','aspect_type'],unit='local CR')
export('03_extraction_evidence',evs,['id_cr_lokal','rumusan_cr','aspect_type','review_id','id_asal','id_evidence','kutipan'],unit='evidence')
export('04_reviews_without_cr',empty,['review_id','status'],unit='review')
excluded=read('excluded_cr')
export('05_excluded_cr',[dict(**without(x,'evidence'),jumlah_evidence=len(x['evidence'])) for x in excluded],['id_cr_lokal','rumusan_cr','aspect_type','alasan_exclusion','jumlah_evidence'],unit='excluded local CR')
pseen=set();polrows=[];pol_index={}
for p in polarity:
 key=(p['id_cr_lokal'],p['id_evidence']);assert key not in pseen and key in ev_index;pseen.add(key)
 pol_index[key]=p; e=ev_index[key];c=loc[key[0]];assert c['aspect_type']=='product' and type(p['dinilai']) is bool and (p['dinilai'] or p['skor']==0)
 polrows.append(dict(**p,skor_digunakan=p['skor'] if p['dinilai'] else None,review_id=e['review_id'],rumusan_cr=c['rumusan_cr'],kutipan=e['kutipan'],id_candidate=maps[key[0]]['id_candidate'],id_master=maps[key[0]]['id_master']))
assert pseen=={k for k in ev_index if loc[k[0]]['aspect_type']=='product'}
export('06_polarity',polrows,['id_cr_lokal','id_evidence','review_id','rumusan_cr','kutipan','dinilai','skor','skor_digunakan','alasan','id_candidate','id_master'],unit='product evidence')
export('07_exact_candidates',[dict(**without(c,'source_ids','evidence'),jumlah_cr_asal=len(c['source_ids'])) for c in candidates],['id_candidate','rumusan_cr','aspect_type','jumlah_cr_asal'],unit='candidate')
export('08_candidate_members',[dict(id_candidate=c['id_candidate'],id_cr_lokal=i) for c in candidates for i in c['source_ids']],['id_candidate','id_cr_lokal'],unit='candidate membership')
export('09_pair_labels',read('pair_labels'),['pair_id','id_cr_a','id_cr_b','relation','perlu_review','alasan'],unit='classified pair')
reps=read('representative_choices')
export('10_representative_choices',reps,['id_kelompok','id_wakil','member_ids','alasan'],unit='group decision')
conflicts=read('equivalence_conflicts')
export('11_equivalence_conflicts',conflicts,list(dict.fromkeys(k for x in conflicts for k in x)) or ['pair_id','id_cr_a','id_cr_b','relation','perlu_review','alasan'],unit='conflict')
export('12_master_cr',[dict(**without(m,'evidence','member_ids'),jumlah_kandidat=len(m['member_ids']),jumlah_review_pendukung=len({str(e['review_id']) for e in m['evidence']})) for m in master],['id_master','rumusan_cr','aspect_type','id_wakil','jumlah_kandidat','jumlah_review_pendukung'],unit='Master CR')
export('13_master_members',[dict(id_master=m['id_master'],id_candidate=c,wakil=c==m['id_wakil']) for m in master for c in m['member_ids']],['id_master','id_candidate','wakil'],unit='master membership')
m_ev=[];seen=set()
for m in master:
 for e in m['evidence']:
  k=(e['id_asal'],e['id_evidence']);assert k not in seen and k in ev_index and maps[k[0]]['id_master']==m['id_master'];seen.add(k)
  assert e['kutipan']==ev_index[k]['kutipan']
  p=pol_index[k];assert (p['dinilai'],p['skor'])==(e['dinilai'],e['skor'])
  m_ev.append(dict(id_master=m['id_master'],id_candidate=maps[k[0]]['id_candidate'],**e))
assert seen==pseen and len(maps)==len(mapping)==len({k[0] for k in pseen})
export('14_master_evidence',m_ev,['id_master','id_candidate','review_id','id_asal','id_evidence','kutipan','dinilai','skor','alasan'],unit='product evidence')
export('15_source_to_master',mapping,['id_cr_lokal','id_candidate','id_master'],unit='local product CR')
for i,n in [('16','prioritisasi_cr'),('17','kandidat_hoq')]:
 src=r/'run_results'/(n+'.csv');dest=o/(i+'_'+n+'.csv');shutil.copyfile(src,dest)
 with dest.open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
 if n=='prioritisasi_cr':assert len(rows)==len(master)
 else:assert all(x['wilayah_opportunity']=='underserved' for x in rows)
 index.append(dict(file=dest.name,rows=len(rows),unit='Master CR'))
# Preserve nested metadata with JSON-encoded values for exact reconstruction.
for i,n,target in [('18','run_manifest',r/'run_manifest.json'),('19','evaluation_report',r/'run_results/evaluation_report.json')]:
 data=json.loads(target.read_text(encoding='utf-8-sig'))
 export(i+'_'+n,[dict(key=k,value_json=json.dumps(v,ensure_ascii=False,separators=(',',':'))) for k,v in data.items()],['key','value_json'],unit='metadata field')
if (r/'plot_points.json').exists():export('20_plot_points',read('plot_points'),unit='plot point')
if (r/'pair_similarity.json').exists():export('21_pair_similarity',read('pair_similarity'),['pair_id','id_cr_a','id_cr_b','cosine_similarity','peringkat','status'],unit='pair')
export('INDEX',index,['file','rows','unit'],unit='CSV inventory')
print(json.dumps(dict(csv_files=len(index),review=len(reviews),local_cr=len(crs),evidence=len(evs),product_evidence=len(m_ev),master=len(master)),ensure_ascii=False))
