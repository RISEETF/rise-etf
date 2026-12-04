"""Treasury MTS Table 9: fiscal-year-to-date burden, no forecasts."""
import datetime as dt
import hashlib
import json
import math
import urllib.parse
import urllib.request
from pathlib import Path

from update_intelligence_portal import write_json

URL = 'https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/mts/mts_table_9'

def parse(rows):
    groups = {}
    for r in rows:
        groups.setdefault(r['record_date'], []).append(r)
    results = []
    for day, group in sorted(groups.items()):
        dt.date.fromisoformat(day)
        def one(code, label):
            matches = [r for r in group if r['line_code_nbr'] == code and r['classification_desc'] == label]
            if len(matches) != 1: raise ValueError('MTS_IDENTITY_MISMATCH')
            return matches[0]
        receipts, outlays = one('120','Total'), one('340','Total')
        interest, root = one('320','Net Interest'), one('130','Net Outlays')
        def num(r,k):
            v = float(r[k])
            if not math.isfinite(v): raise ValueError('MTS_NONFINITE')
            return v
        if any(r['parent_id'] != root['classification_id'] for r in (interest,outlays)):
            raise ValueError('MTS_HIERARCHY_MISMATCH')
        functions = [r for r in group if r['parent_id'] == root['classification_id'] and 140 <= int(r['line_code_nbr']) <= 320]
        expected = {str(n) for n in range(140, 301, 10)} | {'320'}
        if len(functions) != len(expected) or {r['line_code_nbr'] for r in functions} != expected:
            raise ValueError('MTS_FUNCTION_COVERAGE')
        k='current_fytd_rcpt_outly_amt'
        i, a, b = num(interest,k), num(receipts,k), num(outlays,k)
        if min(a,b)<=0 or i<0: raise ValueError('MTS_INVALID_DENOMINATOR')
        rank = 1+sum(num(r,k)>i for r in functions)
        pk='prior_fytd_rcpt_outly_amt'
        pi,pa,pb=num(interest,pk),num(receipts,pk),num(outlays,pk)
        results.append({'observation_date':day,'fiscal_year':interest['record_fiscal_year'],
            'receipts_usd':a,'outlays_usd':b,'net_interest_usd':i,
            'interest_to_receipts_pct':100*i/a,'interest_to_outlays_pct':100*i/b,
            'prior_interest_to_receipts_pct':100*pi/pa if pa>0 else None,
            'prior_interest_to_outlays_pct':100*pi/pb if pb>0 else None,
            'interest_rank':rank,'function_count':len(functions),
            'rank_scope':'NET_OUTLAY_FUNCTIONS_EXCLUDING_OFFSETTING_RECEIPTS_AND_TOTAL',
            'ranked_functions':[{'name':r['classification_desc'],'share_of_net_outlays_pct':100*num(r,k)/b} for r in sorted(functions,key=lambda x:num(x,k),reverse=True)]})
    return results

def collect(root, today):
    root=Path(root)
    target=root/'data/intelligence/fiscal'
    # Recent 24 calendar months, bounded; exclude future report dates.
    start=today.replace(year=today.year-2,day=1)
    url=URL+'?'+urllib.parse.urlencode({'filter':f'record_date:gte:{start},record_date:lte:{today}','page[size]':1000})
    try:
        with urllib.request.urlopen(url,timeout=35) as response: raw=response.read()
        d=json.loads(raw)
        if d['meta']['total-pages']!=1 or len(d['data'])!=d['meta']['total-count']:raise ValueError('MTS_INCOMPLETE')
        rows=parse(d['data'])
        if not rows:raise ValueError('MTS_EMPTY')
        digest=hashlib.sha256(raw).hexdigest()
        target.mkdir(parents=True,exist_ok=True)
        evidence=target/'history'/f'{digest}_amounts_v1.json'
        write_json(evidence,{'schema':'MTS_FISCAL_BURDEN_V1','source_url':url,'sha256':digest,
            'amount_unit':'USD','observations':rows,'retrieved_at_utc':dt.datetime.now(dt.timezone.utc).isoformat()})
        write_json(target/'latest.json',{'schema':'MTS_FISCAL_BURDEN_V1','status':'SUCCESS',
            'source_url':url,'sha256':digest,'amount_unit':'USD','observations':rows})
        write_json(target/'status.json',{'status':'SUCCESS','observation_date':rows[-1]['observation_date']})
        return 'SUCCESS'
    except Exception as exc:
        write_json(target/'status.json',{'status':'SOURCE_GAP','reason':str(exc) if isinstance(exc,ValueError) and str(exc).startswith('MTS_') else type(exc).__name__,'last_success_preserved':True})
        return 'SOURCE_GAP'
