"""Collect FRED H.15 nominal constant maturity yields with auditable source bytes."""
import base64,csv,datetime as dt,hashlib,io,json,math,urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

SERIES=('DGS2','DGS10','DGS30')
START=dt.date(2026,5,1)
ROOT=Path(__file__).resolve().parents[1]
def parse(raw,sid,asof):
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    if not reader.fieldnames or sid not in reader.fieldnames:raise ValueError('SERIES_SCHEMA')
    date_key='observation_date' if 'observation_date' in reader.fieldnames else 'DATE' if 'DATE' in reader.fieldnames else None
    if not date_key:raise ValueError('DATE_SCHEMA')
    rows={}
    for r in reader:
        day=dt.date.fromisoformat(r[date_key]);v=r[sid]
        if day>asof or day<START or v in ('','.','NA'):continue
        value=float(v)
        if not math.isfinite(value) or not -5<value<50:raise ValueError('INVALID_YIELD')
        if day.isoformat() in rows and rows[day.isoformat()]!=value:raise ValueError('CONFLICTING_DUPLICATE')
        rows[day.isoformat()]=value
    if not rows:raise ValueError('NO_OBSERVATIONS')
    return rows

def combine(captures,asof):
    parsed={sid:parse(captures[sid],sid,asof) for sid in SERIES}
    dates=sorted(set.intersection(*(set(v) for v in parsed.values())))
    if len(dates)<2:raise ValueError('INSUFFICIENT_COMMON_DATES')
    if (asof-dt.date.fromisoformat(dates[-1])).days>7:raise ValueError('STALE_COMMON_DATE')
    return [{'observation_date':d,**{s:parsed[s][d] for s in SERIES}} for d in dates]

def fetch(sid):
    url='https://fred.stlouisfed.org/graph/fredgraph.csv?id='+sid+'&cosd='+START.isoformat()
    req=urllib.request.Request(url,headers={'User-Agent':'RISE-ETF-Research/0.6 (+public GitHub research collector)'})
    with urllib.request.urlopen(req,timeout=30) as response:return response.read(),url

def build(asof,fetcher=fetch):
    captures={};evidence={}
    for sid in SERIES:
        raw,url=fetcher(sid);captures[sid]=raw
        evidence[sid]={'url':url,'sha256':hashlib.sha256(raw).hexdigest(),'raw_base64':base64.b64encode(raw).decode('ascii'),'retrieved_at':dt.datetime.now(dt.timezone.utc).isoformat()}
    rows=combine(captures,asof)
    return {'schema':'FRED_H15_NOMINAL_BRIDGE_V1','source_role':'OFFICIAL_FRED_H15','asof':asof.isoformat(),'built_at':dt.datetime.now(dt.timezone.utc).isoformat(),'observation_date':rows[-1]['observation_date'],'rows':rows,'sources':evidence,'no_forward_fill':True,'latest_vintage_not_pit':True}

def main():
    target=ROOT/'data/intelligence/rates_h15';target.mkdir(parents=True,exist_ok=True)
    now=dt.datetime.now(dt.timezone.utc);asof=now.astimezone(ZoneInfo('Asia/Seoul')).date()
    def write(path,data):
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n');tmp.replace(path)
    try:
        doc=build(asof)
        old=json.loads((target/'latest.json').read_text()) if (target/'latest.json').exists() else None
        if old and doc['observation_date']<old['observation_date']:raise ValueError('REGRESSED_OBSERVATION')
        write(target/'latest.json',doc);write(target/'status.json',{'status':'SUCCESS','observation_date':doc['observation_date'],'attempted_at':now.isoformat(),'rows':len(doc['rows'])});print('SUCCESS',doc['observation_date'],len(doc['rows']))
    except Exception as exc:
        write(target/'status.json',{'status':'SOURCE_GAP','attempted_at':now.isoformat(),'reason':type(exc).__name__+': '+str(exc)[:120],'last_success_preserved':True});print('SOURCE_GAP',type(exc).__name__);raise SystemExit(2)

if __name__=='__main__':main()
