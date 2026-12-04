"""Supplementary policy constraints: no inferred policy capacity score."""
import csv,datetime as dt,hashlib,io,json,math,urllib.parse,urllib.request,zipfile
from pathlib import Path
from update_intelligence_portal import write_json

FRED='https://fred.stlouisfed.org/graph/fredgraph.csv?id=IORB,SOFR,RRPONTSYD,WALCL,WTREGEN,WRESBAL&cosd=2021-07-29'
LIMIT='https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/debt/mspd/mspd_table_2'
META={'IORB':['Percent','Daily 7-day'],'SOFR':['Percent','Business day'],'RRPONTSYD':['Billions USD','Business day'],'WALCL':['Millions USD','Wednesday level'],'WTREGEN':['Millions USD','Week average'],'WRESBAL':['Millions USD','Week average']}
def policy(raw,today):
    files=[]
    if raw.startswith(b'PK'):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            files=[z.read(n) for n in z.namelist() if n.endswith('.csv')]
    else:files=[raw]
    data={k:{} for k in META}
    for b in files:
        for r in csv.DictReader(io.StringIO(b.decode('utf-8-sig'))):
            d=dt.date.fromisoformat(r.get('observation_date') or r['DATE'])
            if d>today:continue
            for k in META:
                try:v=float(r.get(k,''))
                except (ValueError,TypeError):continue
                if math.isfinite(v):
                    if d in data[k] and data[k][d]!=v:raise ValueError('DUPLICATE_CONFLICT')
                    data[k][d]=v
    if any(not r for r in data.values()):raise ValueError('SERIES_MISSING')
    results={}
    for k,rows in data.items():
        ds=sorted(rows);last=ds[-1]
        results[k]={'unit':META[k][0],'frequency':META[k][1],'date':last.isoformat(),'value':rows[last],
            'fresh':(today-last).days<=(14 if k in ('WALCL','WTREGEN','WRESBAL') else 7),
            'observations':[{'date':d.isoformat(),'value':rows[d]} for d in ds if d>=dt.date(2021,7,29)]}
    common=sorted(set(data['IORB'])&set(data['SOFR']))
    d=common[-1];results['SOFR_IORB']={'unit':'bp','frequency':'Common observation date','date':d.isoformat(),'value':100*(data['SOFR'][d]-data['IORB'][d]),'fresh':(today-d).days<=7}
    return results

def debt(rows):
    groups={}
    for r in rows:groups.setdefault(r['record_date'],[]).append(r)
    out=[]
    for day,rs in sorted(groups.items()):
        def val(label):
            x=[r for r in rs if r['debt_limit_class1_desc']==label]
            if len(x)!=1:raise ValueError('DEBT_IDENTITY')
            v=x[0]['total_mil_amt']
            return None if v in ('null','',None,'*') else float(v)
        limit=val('Statutory Debt Limit');subject=val('Total Public Debt Subject to Limit');balance=val('Balance of Statutory Debt Limit')
        if all(x is not None for x in (limit,subject,balance)):
            if not all(map(math.isfinite,(limit,subject,balance))) or abs(limit-subject-balance)>1.01:raise ValueError('DEBT_RECONCILIATION')
        out.append({'date':day,'limit_million_usd':limit,'subject_million_usd':subject,'headroom_million_usd':balance,'reconciliation_residual_million_usd':limit-subject-balance if all(x is not None for x in (limit,subject,balance)) else None})
    return out

def collect(root,today):
    base=Path(root)/'data/intelligence/policy'
    results={}
    def run(name,url,parser):
        p=base/name
        try:
            with urllib.request.urlopen(url,timeout=40) as r:raw=r.read()
            payload=parser(raw)
            digest=hashlib.sha256(raw).hexdigest()
            doc={'schema':'POLICY_CONSTRAINT_V1','source_url':url,'raw_sha256':digest,'data':payload}
            e=p/'history'/(digest+'.json')
            if not e.exists():write_json(e,doc)
            write_json(p/'latest.json',doc);write_json(p/'status.json',{'status':'SUCCESS'})
            results[name]='SUCCESS'
        except Exception as e:
            write_json(p/'status.json',{'status':'SOURCE_GAP','reason':type(e).__name__})
            results[name]='SOURCE_GAP'
    def parse_debt(raw):
        d=json.loads(raw)
        if d['meta']['total-pages']!=1 or len(d['data'])!=d['meta']['total-count']:raise ValueError('INCOMPLETE')
        rows=debt(d['data'])
        if not rows or any(dt.date.fromisoformat(r['date'])>today for r in rows):raise ValueError('INVALID_DATE')
        return rows
    url=LIMIT+'?'+urllib.parse.urlencode({'filter':f'record_date:gte:{today.replace(year=today.year-1,day=1)},record_date:lte:{today}','page[size]':500})
    run('debt_limit',url,parse_debt);run('liquidity',FRED,lambda raw:policy(raw,today))
    return results
