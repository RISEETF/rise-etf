"""Historical joint ACM shock replays and fiscal sensitivity, not probabilities."""
import datetime as dt,hashlib,json,math
from pathlib import Path
from update_intelligence_portal import write_json

def phased_refinancing(m):
    """Month-start/end range for first 12 months from the MSPD reference month."""
    d=dt.date.fromisoformat(m['observation_date'])
    by_month={r['month']:r['million_usd'] for r in m['monthly_maturity']}
    if len(by_month)!=len(m['monthly_maturity']):raise ValueError('DUPLICATE_MATURITY_MONTH')
    rows=[]
    for i in range(1,13):
        n=d.year*12+d.month-1+i;month=f'{n//12:04d}-{n%12+1:02d}'
        a=by_month.get(month,0)
        if not isinstance(a,(int,float)) or not math.isfinite(a) or a<0:raise ValueError('MATURITY_AMOUNT')
        low=a*.01*(12-i)/12;high=a*.01*(13-i)/12
        rows.append({'month':month,'principal_million_usd':a,'first_year_low_million_usd_per_100bp':low,'first_year_high_million_usd_per_100bp':high,'first_year_mid_million_usd_per_100bp':(low+high)/2})
    if abs(sum(r['principal_million_usd'] for r in rows)-m['next_12_calendar_months_million_usd'])>.1:raise ValueError('LADDER_RECONCILIATION')
    return {'months':rows,'first_year_low_million_usd_per_100bp':sum(r['first_year_low_million_usd_per_100bp'] for r in rows),'first_year_high_million_usd_per_100bp':sum(r['first_year_high_million_usd_per_100bp'] for r in rows),'first_year_mid_million_usd_per_100bp':sum(r['first_year_mid_million_usd_per_100bp'] for r in rows),
            'method':'12 equal month fractions from MSPD reference month end. Refinance once at shock; maintain position through window end; month-start/end range and midpoint. No actual budget forecast.'}

def build(root,today):
    root=Path(root);base=root/'data/intelligence'
    def load(path):
        raw=path.read_bytes()
        return json.loads(raw),hashlib.sha256(raw).hexdigest()
    current,ch=load(base/'nyfed/acm/latest.json')
    if json.loads((base/'nyfed/acm/status.json').read_text())['status']!='SUCCESS':raise ValueError('ACM_SOURCE_GAP')
    full,fh=load(base/'nyfed/acm/history'/(current['raw_sha256']+'.json'))
    if full['raw_sha256']!=current['raw_sha256']:raise ValueError('ACM_VINTAGE_MISMATCH')
    rows=full['observations'];ds=[dt.date.fromisoformat(r['date']) for r in rows]
    if ds!=sorted(set(ds)) or ds[-1]>today or (today-ds[-1]).days>14 or rows[-1]!=current['observations'][-1]:raise ValueError('ACM_DATE')
    for r in rows:
        if not all(math.isfinite(r[k]) for k in ('fitted_pct','premium_pct','expected_rate_pct')) or abs(r['fitted_pct']-r['premium_pct']-r['expected_rate_pct'])>.001:raise ValueError('ACM_VALUE')
    latest=rows[-1]
    blocks=[]
    # Nonoverlapping calendar blocks from 1962. Include only complete follow-up.
    for y in range(1962,ds[-1].year-2,3):
        start,end=dt.date(y,1,1),dt.date(y+3,1,1)
        if end>ds[-1]:continue
        block=[r for r,d in zip(rows,ds) if start<=d<end]
        if len(block)<700:continue
        first=block[0];peak=max(block,key=lambda r:r['fitted_pct'])
        de=peak['expected_rate_pct']-first['expected_rate_pct'];dp=peak['premium_pct']-first['premium_pct']
        blocks.append({'start':first['date'],'peak':peak['date'],'end':end.isoformat(),'expected_shock_pp':de,'premium_shock_pp':dp,'total_shock_pp':de+dp,'replay_yield_pct':latest['fitted_pct']+de+dp})
    if len(blocks)<10:raise ValueError('INSUFFICIENT_HISTORY')
    ordered=sorted(blocks,key=lambda b:b['total_shock_pp'])
    scenarios=[]
    for name,i in [('MEDIAN_PEAK',len(ordered)//2),('UPPER_QUARTILE_PEAK',math.ceil(.75*len(ordered))-1),('HISTORICAL_MAX_PEAK',len(ordered)-1)]:
        b=ordered[i]
        scenarios.append({'id':name,**b,'reaches_threshold':b['replay_yield_pct']>=15,'gap_to_15_pp':15-b['replay_yield_pct']})
    fiscal=None
    try:
        m,mh=load(base/'treasury/maturity/latest.json')
        if json.loads((base/'treasury/maturity/status.json').read_text())['status']!='SUCCESS':raise ValueError('MATURITY_GAP')
        amount=m['next_12_calendar_months_million_usd']
        if not math.isfinite(amount) or amount<=0 or not 0<=(today-dt.date.fromisoformat(m['observation_date'])).days<=75:raise ValueError('MATURITY_INVALID')
        fiscal={'observation_date':m['observation_date'],'maturity_million_usd':amount,'source_sha256':mh,
            'annualized_incremental_interest_million_usd_per_100bp':amount*.01,
            'phase_in':phased_refinancing(m),
            'assumption':'All maturing principal refinanced at +100bp for a full year; excludes new borrowing, timing, coupon composition, TIPS effects and policy response.'}
    except (OSError,ValueError,KeyError,TypeError):pass
    defense=None
    try:
        f,fh2=load(base/'fiscal/latest.json');h,hh=load(base/'policy/debt_limit/latest.json')
        if f.get('amount_unit')!='USD' or f.get('status')!='SUCCESS' or json.loads((base/'fiscal/status.json').read_text())['status']!='SUCCESS' or json.loads((base/'policy/debt_limit/status.json').read_text())['status']!='SUCCESS':raise ValueError('FISCAL_SOURCE_GAP')
        annual=[x for x in f['observations'] if x['observation_date'].endswith('-09-30')][-1]
        current_limit=h['data'][-1];income=annual['receipts_usd'];outlays=annual['outlays_usd'];interest=annual['net_interest_usd'];headroom=current_limit['headroom_million_usd']
        if not fiscal or not all(math.isfinite(x) for x in (income,outlays,interest,headroom)) or min(income,outlays)<=0 or interest<0:raise ValueError('FISCAL_INVALID')
        defense={'fiscal_year':annual['fiscal_year'],'fiscal_reference_date':annual['observation_date'],'receipts_usd':income,'outlays_usd':outlays,'net_interest_usd':interest,'deficit_usd':outlays-income,'headroom_million_usd':headroom,'headroom_date':current_limit['date'],'source_hashes':{'fiscal':fh2,'debt_limit':hh},'sensitivity':[]}
        for bp in (100,200,500):
            extra=fiscal['phase_in']['first_year_mid_million_usd_per_100bp']*bp/100*1e6
            defense['sensitivity'].append({'shock_bp':bp,'extra_interest_usd':extra,'illustrative_interest_to_receipts_pct':100*(interest+extra)/income,'illustrative_deficit_usd':outlays-income+extra})
        defense['assumption']='Prior completed FY receipts and noninterest spending fixed; add first-year maturity timing sensitivity. Different periods; comparison only. Headroom is legal balance, not available cash or forecast.'
    except (OSError,ValueError,KeyError,TypeError,IndexError):pass
    return {'schema':'GCLRI_STRESS_REPLAY_V1','decision_date':today.isoformat(),'model_version':'ACM_JOINT_BLOCK_REPLAY_V1','probability_pct':None,
        'probability_status':'NOT_CALIBRATED','baseline':latest,'source_hashes':{'acm_latest':ch,'acm_archive':fh},'block_count':len(blocks),'blocks':blocks,
        'scenarios':scenarios,'fiscal_sensitivity':fiscal,'fiscal_defense':defense,'method':'Apply paired ACM components at each completed nonoverlapping 3-year block peak relative to that block start; not conditional forecasts or probabilities. Historical fitted yields differ from observed DGS10.'}
def collect(root,today):
    root=Path(root);p=root/'data/intelligence/stress_replay'
    try:
        doc=build(root,today);h=hashlib.sha256(json.dumps(doc,sort_keys=True,allow_nan=False).encode()).hexdigest();doc['vintage']=h
        history=p/'history'/today.isoformat()/(h+'.json')
        if not history.exists():write_json(history,doc)
        write_json(p/'latest.json',doc);write_json(p/'status.json',{'status':'SUCCESS'})
        return 'SUCCESS'
    except (OSError,ValueError,KeyError,TypeError) as e:
        write_json(p/'status.json',{'status':'SOURCE_GAP','reason':type(e).__name__});return 'SOURCE_GAP'
