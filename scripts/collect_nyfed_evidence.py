"""NY Fed ACM model estimates and primary dealer net positions."""
import datetime as dt,hashlib,json,math,urllib.request
from pathlib import Path
from update_intelligence_portal import write_json
ACM='https://www.newyorkfed.org/medialibrary/media/research/data_indicators/ACMTermPremium.xlsx'
PD='https://markets.newyorkfed.org/api/pd/get/SBN2024/timeseries/PDPOSGST-TOT.json'
def acm(raw,today):
    import xlrd
    s=xlrd.open_workbook(file_contents=raw).sheet_by_name('ACM Daily')
    cols={k:i for i,k in enumerate(s.row_values(0))}
    rows=[];seen=set()
    for i in range(1,s.nrows):
        r=s.row_values(i);d=dt.datetime.strptime(r[cols['DATE']],'%d-%b-%Y').date()
        if d>today:continue
        y,tp,ex=(float(r[cols[k]]) for k in ('ACMY10','ACMTP10','ACMRNY10'))
        if not all(map(math.isfinite,(y,tp,ex))) or abs(y-tp-ex)>0.001 or d in seen:raise ValueError('ACM_RECONCILIATION')
        seen.add(d);rows.append({'date':d.isoformat(),'fitted_pct':y,'premium_pct':tp,'expected_rate_pct':ex})
    return sorted(rows,key=lambda x:x['date'])
def dealer(raw,today):
    rows=[];seen=set()
    for r in json.loads(raw)['pd']['timeseries']:
        if r['keyid']!='PDPOSGST-TOT':raise ValueError('IDENTITY')
        d=dt.date.fromisoformat(r['asofdate'])
        if d>today:continue
        try:v=float(r['value'])
        except (TypeError,ValueError):continue
        if not math.isfinite(v) or d in seen:raise ValueError('DEALER_VALUE')
        seen.add(d);rows.append({'date':d.isoformat(),'net_position_million_usd':v})
    return sorted(rows,key=lambda x:x['date'])
def collect(root,today):
    base=Path(root)/'data/intelligence/nyfed';result={}
    for name,url,parse,maxage in [('acm',ACM,acm,14),('dealer',PD,dealer,21)]:
        p=base/name
        try:
            with urllib.request.urlopen(url,timeout=50) as r:raw=r.read()
            rows=parse(raw,today)
            if not rows or (today-dt.date.fromisoformat(rows[-1]['date'])).days>maxage:raise ValueError('STALE_OR_EMPTY')
            h=hashlib.sha256(raw).hexdigest()
            doc={'schema':'NYFED_EVIDENCE_V1','source_url':url,'raw_sha256':h,'observations':rows}
            e=p/'history'/(h+'.json')
            if not e.exists():write_json(e,doc)
            # retain all observations in content-addressed archive; compact current view
            write_json(p/'latest.json',{**doc,'total_observations':len(rows),'history_start':rows[0]['date'],'observations':rows[-750:]})
            write_json(p/'status.json',{'status':'SUCCESS'});result[name]='SUCCESS'
        except Exception as e:
            write_json(p/'status.json',{'status':'SOURCE_GAP','reason':type(e).__name__});result[name]='SOURCE_GAP'
    return result
