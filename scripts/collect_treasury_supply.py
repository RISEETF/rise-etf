"""Official Treasury outstanding-maturity ladder and original 10Y auction results."""
import datetime as dt, hashlib, json, math, re, urllib.parse, urllib.request
from collections import defaultdict
from pathlib import Path
from update_intelligence_portal import write_json

MSPD='https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/debt/mspd/mspd_table_3_market'
AUCTION='https://www.treasurydirect.gov/TA_WS/securities/auctioned?format=json&type=Note&term=10-Year'
TOTALS={'Bills Maturity Value':'Total Unmatured Treasury Bills','Notes':'Total Unmatured Treasury Notes','Bonds':'Total Unmatured Treasury Bonds','Inflation-Protected Securities':'Total Treasury TIPS','Floating Rate Notes':'Total Unmatured Treasury Floating Rate Notes'}

def number(v):
    x=float(v)
    if not math.isfinite(x) or x<0:raise ValueError('INVALID_VALUE')
    return x

def get(url):
    with urllib.request.urlopen(url,timeout=40) as r:raw=r.read()
    return json.loads(raw),hashlib.sha256(raw).hexdigest()

def maturity(rows,day):
    if not rows or any(r['record_date']!=day.isoformat() for r in rows):raise ValueError('DATE_MISMATCH')
    totals=defaultdict(float); ladder=defaultdict(float); seen=set()
    for r in rows:
        kind=r['security_class1_desc'];cusip=r['security_class2_desc']
        if kind not in TOTALS or not re.fullmatch(r'[0-9A-Z]{9}',cusip):continue
        if r['outstanding_amt'] in (None,'null',''):continue
        amt=number(r['outstanding_amt']);m=dt.date.fromisoformat(r['maturity_date'])
        if m<=day or cusip in seen:raise ValueError('INVALID_MATURITY_OR_DUPLICATE')
        seen.add(cusip);totals[kind]+=amt;ladder[m.isoformat()[:7]]+=amt
    for kind,label in TOTALS.items():
        match=[r for r in rows if r['security_class1_desc']==kind and r['security_class2_desc']==label]
        reported = number(match[0]['outstanding_amt']) if len(match) == 1 else None
        if reported is None or abs(totals[kind] - reported) > 0.1:
            print(json.dumps({'date': day.isoformat(), 'security_class': kind,
                              'subtotal_rows': len(match), 'reported_million': reported,
                              'computed_million': totals[kind]}))
            raise ValueError('SUBTOTAL_MISMATCH')
    horizon_month=f'{day.year+1:04d}-{day.month:02d}'
    due=sum(v for month,v in ladder.items() if month<=horizon_month)
    return {'observation_date':day.isoformat(),'unmatured_million_usd':sum(totals.values()),'next_12_calendar_months_million_usd':due,'security_count':len(seen),'monthly_maturity':[{'month':m,'million_usd':v} for m,v in sorted(ladder.items())]}

def auctions(rows,today):
    out={}
    for r in rows:
        if r.get('securityType')!='Note' or r.get('originalSecurityTerm')!='10-Year' or r.get('inflationProtected')!='No':continue
        day=dt.date.fromisoformat(r['competitiveAuctionCloseDate'][:10])
        if day>today or not r.get('bidToCoverRatio'):continue
        bid=number(r['bidToCoverRatio']);y=number(r['highYield'])
        key=(day.isoformat(),r['cusip'])
        item={'date':key[0],'cusip':key[1],'term':r['securityTerm'],'bid_to_cover':bid,'high_yield_pct':y}
        if key in out and out[key]!=item:raise ValueError('AUCTION_DUPLICATE_CONFLICT')
        out[key]=item
    return [out[k] for k in sorted(out)]

def collect(root,today):
    root=Path(root)/'data/intelligence/treasury'
    results={}
    def save(name,fn):
        path=root/name
        try:
            doc=fn()
            evidence=path/'history'/(doc['raw_sha256']+'.json')
            if not evidence.exists():write_json(evidence,doc)
            write_json(path/'latest.json',doc);write_json(path/'status.json',{'status':'SUCCESS'})
            results[name]='SUCCESS'
        except Exception as e:
            write_json(path/'status.json',{'status':'SOURCE_GAP','reason':str(e) if isinstance(e,ValueError) and str(e).isupper() else type(e).__name__})
            results[name]='SOURCE_GAP'
    def m():
        meta,_=get(MSPD+'?sort=-record_date&page%5Bsize%5D=1')
        day=dt.date.fromisoformat(meta['data'][0]['record_date'])
        if day>today or (today-day).days>75:raise ValueError('STALE_OR_FUTURE')
        url=MSPD+'?'+urllib.parse.urlencode({'filter':'record_date:eq:'+day.isoformat(),'page[size]':10000})
        d,h=get(url)
        if d['meta']['total-pages']!=1 or len(d['data'])!=d['meta']['total-count']:raise ValueError('INCOMPLETE')
        return {'schema':'TREASURY_MATURITY_V1','source_url':url,'raw_sha256':h,**maturity(d['data'],day)}
    def a():
        d,h=get(AUCTION);rows=auctions(d,today)
        if not rows or (today-dt.date.fromisoformat(rows[-1]['date'])).days>60:raise ValueError('STALE_OR_EMPTY')
        return {'schema':'TREASURY_AUCTION_V1','source_url':AUCTION,'raw_sha256':h,'observations':rows}
    save('maturity',m);save('auction',a)
    return results
