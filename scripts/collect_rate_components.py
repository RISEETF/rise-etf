"""Same-date nominal, real and breakeven yields; no implied probability."""
import csv, datetime as dt, hashlib, io, json, math, urllib.request
from pathlib import Path
from update_intelligence_portal import write_json

URL='https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10,DFII10,T10YIE'
def parse(raw,today):
    out={}
    for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        day=dt.date.fromisoformat(r.get('observation_date') or r['DATE'])
        if day>today: continue
        try: n,real,be=(float(r[k]) for k in ('DGS10','DFII10','T10YIE'))
        except (ValueError,TypeError): continue
        if not all(map(math.isfinite,(n,real,be))) or abs(n-real-be)>0.021: continue
        if day in out: raise ValueError('DUPLICATE_DATE')
        out[day]={'date':day.isoformat(),'nominal_pct':n,'real_pct':real,'breakeven_pct':be}
    return [out[d] for d in sorted(out)]

def collect(root,today):
    path=Path(root)/'data/intelligence/rate_components'
    try:
        with urllib.request.urlopen(URL,timeout=35) as response:raw=response.read()
        rows=parse(raw,today)
        if not rows or (today-dt.date.fromisoformat(rows[-1]['date'])).days>7:raise ValueError('STALE_OR_EMPTY')
        digest=hashlib.sha256(raw).hexdigest()
        doc={'schema':'RATE_COMPONENTS_V1','source_url':URL,'raw_sha256':digest,
             'retrieved_at':dt.datetime.now(dt.timezone.utc).isoformat(),'observations':rows}
        evidence=path/'history'/f'{digest}.json'
        if not evidence.exists():write_json(evidence,doc)
        write_json(path/'latest.json',doc)
        write_json(path/'status.json',{'status':'SUCCESS','observation_date':rows[-1]['date']})
        return 'SUCCESS'
    except Exception as e:
        write_json(path/'status.json',{'status':'SOURCE_GAP','reason':type(e).__name__,'last_success_preserved':True})
        return 'SOURCE_GAP'
