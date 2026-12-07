#!/usr/bin/env python3
import json
import math
from collections import defaultdict
from pathlib import Path
from datetime import datetime, timezone, timedelta

ROOT=Path(__file__).resolve().parents[1]
SIG_H=ROOT/'data/signals/history.json'
EP_H=ROOT/'data/episodes/history.json'
GATE_H=ROOT/'data/regime/gate_history.json'
OUT=ROOT/'data/validation/v1_status.json'

def read(p,default):
    try:return json.loads(p.read_text(encoding='utf-8'))
    except (OSError,ValueError):return default

def stamp(value):
    d=datetime.fromisoformat(value.replace('Z','+00:00'))
    if d.utcoffset() is None:raise ValueError('Timestamp missing timezone')
    return d.astimezone(timezone.utc)

def history_audit(runs, horizon_days=7, max_delay_days=7):
    """First-seen captured values only; descriptive, not a point-in-time price backtest."""
    ordered=sorted(runs,key=lambda r:stamp(r['built_at_utc']))
    source_runs=set(); seen=set(); per_signal=defaultdict(lambda:dict(unique_observations=0,eligible=0,stale_or_invalid=0,duplicate_observations=0,groups={}))
    series=defaultdict(dict); samples=[]
    for r in ordered:
        decision=stamp(r['built_at_utc']); source=stamp(r['source_gclri_built_at_utc'])
        if source>decision:raise ValueError('Source after decision')
        source_runs.add(source)
        for s in r['signals']:
            sid=s['signal_id']; stats=per_signal[sid]
            for d in s.get('details',[]):
                day=d.get('observation_date'); value=d.get('latest_value')
                if day and day<=decision.date().isoformat() and d.get('data_state')=='CURRENT' and isinstance(value,(float,int)) and not isinstance(value,bool) and math.isfinite(value):
                    # A later revision never overwrites the value first captured for a date.
                    series[d['series_id']].setdefault(day,(decision,value))
            d=next((x for x in s.get('details',[]) if x.get('series_id')==s.get('strongest_series')),None)
            if not d or not d.get('observation_date'):
                stats['stale_or_invalid']+=1;continue
            day=d['observation_date']; key=(sid,d['series_id'],day)
            if key in seen:
                stats['duplicate_observations']+=1;continue
            seen.add(key);stats['unique_observations']+=1
            value=d.get('latest_value'); state=s.get('signal_state'); direction=s.get('direction')
            if (d.get('data_state')!='CURRENT' or s.get('confidence') not in {'MODERATE','HIGH'} or day>decision.date().isoformat() or state not in {'WATCH','ACTIVE_CANDIDATE','NORMAL'} or direction not in {'UP','DOWN'} or not isinstance(value,(int,float)) or isinstance(value,bool) or not math.isfinite(value)):
                stats['stale_or_invalid']+=1;continue
            stats['eligible']+=1;samples.append((sid,d['series_id'],day,decision,value,state,direction))
    for sid,series_id,day,decision,value,state,direction in samples:
        g=per_signal[sid]['groups'].setdefault(state,dict(samples=0,observed=0,aligned=0,opposite=0,flat=0,pending_or_missing=0))
        g['samples']+=1
        # Outcome observation must follow the actual decision date, not merely the older input observation.
        target=(decision.date()+timedelta(days=horizon_days)).isoformat()
        limit=(decision.date()+timedelta(days=horizon_days+max_delay_days)).isoformat()
        future=sorted((d,v) for d,(captured,v) in series[series_id].items() if target<=d<=limit and captured>decision)
        if not future:
            g['pending_or_missing']+=1;continue
        move=future[0][1]-value;g['observed']+=1
        outcome='flat' if move==0 else 'aligned' if (move>0)==(direction=='UP') else 'opposite'
        g[outcome]+=1
    return {'method':'FIRST_CAPTURED_PRIMARY_OBSERVATION_DATE','unique_source_runs':len(source_runs),'raw_signal_runs':len(runs),
            'repeated_source_runs':len(runs)-len(source_runs),'horizon_calendar_days':horizon_days,'max_endpoint_delay_days':max_delay_days,
            'by_signal':dict(per_signal),'outcome_scope':'Descriptive direction from first captured primary value to first subsequently captured CURRENT value on or after decision + horizon; not independent truth labels, not investment returns, selections and revisions may bias results.',
            'false_positive_negative_status':'NOT_TESTED_NO_INDEPENDENT_EVENT_LABELS','production_eligible':False}

def main():
    sig=read(SIG_H,{'runs':[]});ep=read(EP_H,{'runs':[]});gate=read(GATE_H,{'runs':[]})
    ns=len(sig['runs']);ne=len(ep['runs']);ng=len(gate['runs'])
    checks=[{'name':name,'value':n,'required':req,'status':'PASS' if n>=req else 'INSUFFICIENT_HISTORY'} for name,n,req in [('Signal history depth',ns,60),('Episode history depth',ne,40),('Gate history depth',ng,40)]]
    audit=history_audit(sig['runs'])
    independent=audit['unique_source_runs']
    checks.append({'name':'Distinct signal source snapshots','value':independent,'required':60,'status':'PASS' if independent>=60 else 'INSUFFICIENT_HISTORY'})
    sufficient=all(c['status']=='PASS' for c in checks)
    payload={'schema_version':'1.0','built_at_utc':datetime.now(timezone.utc).isoformat(),'validation_state':'READY_FOR_HISTORICAL_CALIBRATION' if sufficient else 'INSUFFICIENT_HISTORY',
             'production_eligible':False,'framework_promotion_authorized':False,'checks':checks,'historical_audit':audit,
             'promotion_gate':{'incremental_explanatory_value_required':True,'non_redundancy_required':True,'observable_data_required':True,'lead_lag_usefulness_required':True,'decision_relevance_required':True},
             'notes':['No signal, episode, or regime-gate rule is promoted to VALIDATED solely from current live runs.','Historical false-positive / false-negative testing requires independent event labels before promotion.','Framework additions that fail parsimony checks should be downgraded or removed.']}
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'status':'SUCCESS','validation_state':payload['validation_state'],'signal_runs':ns,'episode_runs':ne,'gate_runs':ng,'unique_source_runs':independent},ensure_ascii=False))

if __name__=='__main__':main()
