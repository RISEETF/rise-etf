"""Official foreign holdings and historical rare-event coverage, not probability."""
import csv,datetime as dt,hashlib,io,json,math,re,urllib.request
from pathlib import Path
from update_intelligence_portal import write_json
TIC='https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/slt_table5.txt'
FRED='https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10'

def parse_tic(raw,today):
    lines=list(csv.reader(io.StringIO(raw.decode('utf-8-sig')),delimiter='\t'))
    if not any(r and r[0]=='Billions of dollars' for r in lines):raise ValueError('UNIT')
    idx=next(i for i,r in enumerate(lines) if r and r[0]=='Country')
    months=[x for x in lines[idx][1:] if x]
    if len(months)!=13 or len(set(months))!=13 or months!=sorted(months,reverse=True) or any(not re.fullmatch(r'\d{4}-\d{2}',x) or x>today.isoformat()[:7] for x in months):raise ValueError('PERIODS')
    data={}
    for r in lines[idx+1:]:
        if not r or not r[0]:break
        if len(r)<14 or r[0] in data:raise ValueError('ROW')
        vals=[float(x) for x in r[1:14]]
        if not all(math.isfinite(x) and x>=0 for x in vals):raise ValueError('NUMBER')
        data[r[0]]=vals
    required={'Grand Total','Of Which: Foreign Official','Japan','China, Mainland','United Kingdom','Korea, South','All Other'}
    if not required<=set(data):raise ValueError('COVERAGE')
    countries=[k for k in data if k!='Grand Total' and not k.startswith('Of Which:')]
    for i in range(13):
        if abs(sum(data[k][i] for k in countries)-data['Grand Total'][i])>2:raise ValueError('TOTAL_MISMATCH')
    return {'months':months,'series':data,'unit':'Billion USD','scope':'HOLDINGS_NOT_NET_PURCHASES_OR_BENEFICIAL_OWNER'}

def historical(raw,today):
    data={}
    for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        day=dt.date.fromisoformat(r.get('observation_date') or r['DATE'])
        if day>today:continue
        try:v=float(r['DGS10'])
        except (TypeError,ValueError):continue
        if not math.isfinite(v):continue
        if day in data:raise ValueError('DUPLICATE')
        data[day]=v
    ds=sorted(data)
    if not ds or ds[0].year!=1962 or (today-ds[-1]).days>7:raise ValueError('COVERAGE')
    hits=[d for d in ds if data[d]>=15]
    # Calendar years with a threshold event and clusters separated by > 3 calendar years.
    episodes=[]
    for d in hits:
        if not episodes or (d-dt.date.fromisoformat(episodes[-1]['last'])).days>1096:
            episodes.append({'first':d.isoformat(),'last':d.isoformat(),'days':1})
        else:
            episodes[-1]['last']=d.isoformat();episodes[-1]['days']+=1
    # Annual starting points with complete 3-year follow-up, descriptive only.
    windows=[]
    for y in range(ds[0].year,ds[-1].year-2):
        start=dt.date(y,1,1);end=dt.date(y+3,1,1)
        if end>ds[-1]:continue
        w=[data[d] for d in ds if start<=d<end]
        if len(w)>700:windows.append({'start':start.isoformat(),'end_exclusive':end.isoformat(),'hit':max(w)>=15})
    return {'start':ds[0].isoformat(),'end':ds[-1].isoformat(),'observations':len(ds),'peak_pct':max(data.values()),
        'peak_date':max(ds,key=data.get).isoformat(),'threshold_days':len(hits),'event_clusters':episodes,
        'annual_start_overlapping_windows':len(windows),'windows_with_hit':sum(w['hit'] for w in windows),
        'probability_pct':None,'calibration_status':'INSUFFICIENT_INDEPENDENT_EXTREME_EPISODES','method':'Three-year windows overlap; cluster separation >1096 days. No conditional forecast.'}

def collect(root,today):
    base=Path(root)/'data/intelligence/demand_risk'
    result={}
    for name,url,parser in [('tic',TIC,parse_tic),('history',FRED,historical)]:
        p=base/name
        try:
            with urllib.request.urlopen(url,timeout=35) as r:raw=r.read()
            d=parser(raw,today);h=hashlib.sha256(raw).hexdigest()
            doc={'schema':'DEMAND_RISK_V1','source_url':url,'raw_sha256':h,'data':d}
            e=p/'history'/(h+'.json')
            if not e.exists():write_json(e,doc)
            write_json(p/'latest.json',doc);write_json(p/'status.json',{'status':'SUCCESS'})
            result[name]='SUCCESS'
        except Exception as e:
            write_json(p/'status.json',{'status':'SOURCE_GAP','reason':str(e) if isinstance(e,ValueError) and str(e).isupper() else type(e).__name__})
            result[name]='SOURCE_GAP'
    return result
