"""Supplementary macro observations from FRED, independent of existing signal gate."""
import csv,datetime as dt,hashlib,io,json,math,urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from update_intelligence_portal import write_json

META={
'CPIAUCSL':('CPI','monthly','Index SA','yoy', 'BLS'),
'PCEPI':('PCE','monthly','Index SA','yoy','BEA'),
'PCEPILFE':('Core PCE','monthly','Index SA','yoy','BEA'),
'GDP':('Nominal GDP','quarterly','Billion USD SAAR','yoy','BEA'),
'GDPC1':('Real GDP','quarterly','Billion chained USD SAAR','yoy','BEA'),
'A023RC1Q027SBEA':('GNI','quarterly','Billion USD SAAR','yoy','BEA'),
'BUSLOANS':('C&I loans','monthly','Billion USD SA','yoy','Federal Reserve'),
'DRTSCILM':('C&I standards large/medium','quarterly','Percent net','diff','Federal Reserve'),
'DRTSCIS':('C&I standards small','quarterly','Percent net','diff','Federal Reserve'),
'DRSDCILM':('C&I demand large/medium','quarterly','Percent net','diff','Federal Reserve'),
'RIFSPPNA2P2D30NB':('A2/P2 30-day nonfinancial CP','daily','Percent','diff','Federal Reserve'),
'DCPN30':('AA 30-day nonfinancial CP','daily','Percent','diff','Federal Reserve')}
def parse(raw,k,today):
    data={}
    for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        d=dt.date.fromisoformat(r.get('observation_date') or r['DATE'])
        if d>today:continue
        try:v=float(r[k])
        except (TypeError,ValueError):continue
        if not math.isfinite(v):continue
        if d in data:raise ValueError('DUPLICATE_DATE')
        data[d]=v
    if not data:raise ValueError('EMPTY')
    return data

def summarize(k,data,today):
    name,freq,unit,mode,org=META[k];dates=sorted(data);d=dates[-1];v=data[d]
    p=d.replace(year=d.year-1) if mode=='yoy' else (dates[-2] if len(dates)>1 else None)
    prior=data.get(p);change=None if prior is None else ((100*(v/prior-1) if prior!=0 else None) if mode=='yoy' else v-prior)
    return {'id':k,'name':name,'frequency':freq,'unit':unit,'source_org':org,'source_url':'https://fred.stlouisfed.org/series/'+k,'date':d.isoformat(),'value':v,
        'change':change,'change_type':'YOY_PCT' if mode=='yoy' else 'PRIOR_OBSERVATION_PP','comparison_date':p.isoformat() if p in data else None,
        'state':'CURRENT' if (today-d).days<={'daily':7,'monthly':75,'quarterly':160}[freq] else 'DATED_CONTEXT',
        'observations':[{'date':x.isoformat(),'value':data[x]} for x in dates[-120:]]}

def collect(root,today):
    root=Path(root)/'data/intelligence/macro_extended'
    def get(k):
        url='https://fred.stlouisfed.org/graph/fredgraph.csv?id='+k
        try:
            with urllib.request.urlopen(url,timeout=30) as r:raw=r.read()
            data=parse(raw,k,today);s=summarize(k,data,today);h=hashlib.sha256(raw).hexdigest()
            s['raw_sha256']=h
            return k,s,data
        except Exception as e:return k,{'id':k,'name':META[k][0],'state':'SOURCE_GAP','reason':type(e).__name__},None
    with ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(get,META))
    series={k:s for k,s,_ in results}
    for k,s,data in results:
        if data is None:continue
        path=root/'history'/k/(s['raw_sha256']+'.json')
        if not path.exists():write_json(path,{'id':k,'source_url':s['source_url'],'observations':[{'date':d.isoformat(),'value':v} for d,v in sorted(data.items())]})
    lookup={k:data for k,_,data in results}
    a,b=lookup['RIFSPPNA2P2D30NB'],lookup['DCPN30']
    if a and b:
        common=sorted(set(a)&set(b));d=common[-1] if common else None
        if d:series['CP_SPREAD']={'id':'CP_SPREAD','name':'A2/P2 minus AA 30-day CP','unit':'bp','frequency':'daily','date':d.isoformat(),'value':100*(a[d]-b[d]),'state':'CURRENT' if (today-d).days<=7 else 'DATED_CONTEXT','observations':[{'date':x.isoformat(),'value':100*(a[x]-b[x])} for x in common[-120:]]}
    status='SUCCESS' if all(v['state']!='SOURCE_GAP' for v in series.values()) else 'PARTIAL'
    write_json(root/'latest.json',{'schema':'MACRO_EXTENDED_V1','status':status,'asof_date':today.isoformat(),'series':series})
    return status
