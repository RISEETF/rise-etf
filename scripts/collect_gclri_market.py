#!/usr/bin/env python3
import csv, io, json, math, time, urllib.request
from datetime import datetime, timezone, date
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
REG=ROOT/'data/gclri/series_registry.json'
OUT=ROOT/'data/gclri/latest.json'
HIST=ROOT/'data/gclri/history.json'
UA={'User-Agent':'RISE-ETF-Research/0.6 (+public GitHub research collector)'}

def source_url(sid):return f'https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}'

def fetch_csv(series_id):
    req=urllib.request.Request(source_url(series_id),headers=UA)
    with urllib.request.urlopen(req,timeout=30) as r:
        return r.read().decode('utf-8-sig','replace')

def parse_series(text, series_id):
    rows={}
    for row in csv.DictReader(io.StringIO(text)):
        ds=row.get('DATE') or row.get('observation_date');raw=row.get(series_id)
        if not ds or raw in (None,'','.'):
            continue
        try:v=float(raw);day=date.fromisoformat(ds).isoformat()
        except ValueError:continue
        if not math.isfinite(v):continue
        if day in rows and rows[day]!=v:raise ValueError('Conflicting duplicate observation date')
        rows[day]=v
    return [{'date':d,'value':v} for d,v in sorted(rows.items())]

def collect(reg, prior_history, prior_latest, fetcher=fetch_csv, now=None, pause=time.sleep):
    clock=(lambda:now) if now is not None else (lambda:datetime.now(timezone.utc))
    now=clock()
    today=now.astimezone(ZoneInfo('Asia/Seoul')).date()
    history={k:list(v) for k,v in prior_history.get('series',{}).items()};latest={};errors=[];success=0
    for meta in reg['series']:
        sid=meta['id']; previous=history.get(sid,[]); previous_end=max((r['date'] for r in previous),default=None)
        try:
            for attempt in range(1,4):
                try:
                    incoming=parse_series(fetcher(sid),sid)
                    if not incoming:raise RuntimeError('no numeric observations')
                    if date.fromisoformat(incoming[-1]['date'])>today:raise ValueError('future observation')
                    if previous_end and incoming[-1]['date']<previous_end:raise ValueError('source history regressed')
                    break
                except Exception:
                    if attempt==3:raise
                    pause(attempt*2)
            # Keep observations outside the incoming rolling window. Revisions are
            # captured by Git history; a provider outage must never erase prior rows.
            merged={r['date']:r['value'] for r in previous}
            merged.update({r['date']:r['value'] for r in incoming[-800:]})
            rows=[{'date':d,'value':v} for d,v in sorted(merged.items())]
            history[sid]=rows;last=rows[-1];prev=rows[-2] if len(rows)>1 else None
            age=(today-date.fromisoformat(last['date'])).days
            latest[sid]={**meta,'retrieved_at_utc':clock().isoformat(),'collection_status':'SUCCESS','source_url':source_url(sid),
                'observation_date':last['date'],'value':last['value'],'prior_observation_date':prev['date'] if prev else None,
                'prior_value':prev['value'] if prev else None,'change_1obs':last['value']-prev['value'] if prev else None,
                'age_calendar_days':age,'data_state':'CURRENT' if age<=int(meta.get('stale_after_days',7)) else 'STALE'}
            success+=1
        except Exception as exc:
            error=type(exc).__name__+': '+str(exc)[:300];errors.append({'series_id':sid,'error':error})
            old=prior_latest.get('series',{}).get(sid,{})
            last=previous[-1] if previous else None
            latest[sid]={**meta,'source_url':source_url(sid),'attempted_at_utc':clock().isoformat(),'collection_status':'FAILED_RETAINED' if last else 'FAILED',
                'retrieved_at_utc':old.get('retrieved_at_utc'),'observation_date':last['date'] if last else None,'value':last['value'] if last else None,
                'age_calendar_days':(today-date.fromisoformat(last['date'])).days if last else None,'data_state':'STALE' if last else 'UNAVAILABLE','error':error}
    status='SUCCESS' if not errors else 'PARTIAL' if success else 'FAILED'
    return ({'schema_version':'0.6','built_at_utc':clock().isoformat(),'status':status,'series':latest,'errors':errors,
             'methodology':{'raw_not_regime_score':True,'no_forward_fill':True,'missing_policy':'UNAVAILABLE_OR_STALE_NOT_ZERO','source_note':'FRED distribution endpoints; originating organizations preserved in registry metadata. Failed reads retain prior observations but cannot qualify as CURRENT.'}},
            {'schema_version':'0.6','series':history})

def read(path,default):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default

def main():
    payload,history=collect(read(REG,{}),read(HIST,{'series':{}}),read(OUT,{'series':{}}))
    OUT.parent.mkdir(parents=True,exist_ok=True)
    for path,value in ((HIST,history),(OUT,payload)):
        temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)
    print(json.dumps({'status':payload['status'],'series_ok':len(payload['series'])-len(payload['errors']),'errors':len(payload['errors'])},ensure_ascii=False))
    if payload['status']!='SUCCESS':raise SystemExit(2)

if __name__=='__main__':main()
