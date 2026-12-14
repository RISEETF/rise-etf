"""GCLRI five-layer observation synthesis. No calibrated probability or regime promotion."""
import datetime as dt
import hashlib,json,math
from pathlib import Path
from update_intelligence_portal import write_json

def build(root,today):
    root=Path(root);sources={};gaps=[]
    def load(name,path,schema,status_path=None):
        try:
            raw=(root/path).read_bytes();doc=json.loads(raw)
            if doc.get('schema')!=schema:raise ValueError('SCHEMA')
            if status_path and json.loads((root/status_path).read_text()).get('status')!='SUCCESS':raise ValueError('SOURCE_GAP')
            sources[name]={'path':path,'sha256':hashlib.sha256(raw).hexdigest()}
            return doc
        except (OSError,ValueError,KeyError):gaps.append(name);return {}
    base='data/intelligence/'
    f=load('fiscal',base+'fiscal/latest.json','MTS_FISCAL_BURDEN_V1',base+'fiscal/status.json')
    m=load('maturity',base+'treasury/maturity/latest.json','TREASURY_MATURITY_V1',base+'treasury/maturity/status.json')
    a=load('auction',base+'treasury/auction/latest.json','TREASURY_AUCTION_V1',base+'treasury/auction/status.json')
    p=load('policy',base+'policy/liquidity/latest.json','POLICY_CONSTRAINT_V1',base+'policy/liquidity/status.json')
    h=load('debt_limit',base+'policy/debt_limit/latest.json','POLICY_CONSTRAINT_V1',base+'policy/debt_limit/status.json')
    r=load('rates',base+'rate_components/latest.json','RATE_COMPONENTS_V1',base+'rate_components/status.json')
    tic=load('tic',base+'demand_risk/tic/latest.json','DEMAND_RISK_V1',base+'demand_risk/tic/status.json').get('data',{})
    acm=load('acm',base+'nyfed/acm/latest.json','NYFED_EVIDENCE_V1',base+'nyfed/acm/status.json')
    pd=load('dealer',base+'nyfed/dealer/latest.json','NYFED_EVIDENCE_V1',base+'nyfed/dealer/status.json')
    macro_doc=load('macro',base+'macro_extended/latest.json','MACRO_EXTENDED_V1')
    x=macro_doc.get('series',{})
    def last(d,k='observations'):
        return (d.get(k) or [{}])[-1]
    def prev(d,k='observations'):
        return (d.get(k) or [])[-2] if len(d.get(k,[]))>1 else {}
    def delta(a,b):
        return a-b if isinstance(a,(int,float)) and isinstance(b,(int,float)) and math.isfinite(a) and math.isfinite(b) else None
    def item(label,datum,key,unit,change=None,ref='',rule='CONTEXT',age=75,date_key='date',note=''):
        day=datum.get(date_key);v=datum.get(key)
        try:usable=0<=(today-dt.date.fromisoformat(day)).days<=age and isinstance(v,(int,float)) and math.isfinite(v) and datum.get('state')!='SOURCE_GAP' and datum.get('fresh',True)
        except (TypeError,ValueError):usable=False
        direction='UNAVAILABLE'
        if usable:
            direction='CONTEXT' if rule=='CONTEXT' or change is None else ('UNCHANGED' if abs(change)<1e-8 else ('PRESSURE_UP' if (change>0)==(rule=='UP') else 'PRESSURE_DOWN'))
        return {'label':label,'value':v if usable else None,'unit':unit,'date':day,'change':change if usable else None,'direction':direction,'source':ref,'note':note}
    ff=last(f);hh=last(h,'data');rr=last(r);rp=prev(r);aa=last(a);ap=prev(a)
    def macro(k,label,rule='CONTEXT',note=''):
        d=x.get(k,{})
        age = 160 if d.get('frequency') == 'quarterly' else 75 if d.get('frequency') == 'monthly' else 7
        if k == 'GDPC1':
            # FRED labels GDP by quarter start. Require a dated, available snapshot.
            age = -1
            try:
                start = dt.date.fromisoformat(d['date'])
                asof = dt.date.fromisoformat(macro_doc['asof_date'])
                if start.day == 1 and start.month in (1, 4, 7, 10):
                    end = dt.date(start.year + (start.month == 10), (start.month + 2) % 12 + 1, 1) - dt.timedelta(days=1)
                    if end < asof <= today and macro_doc.get('status') == 'SUCCESS':
                        age = (end - start).days + 120
            except (KeyError, TypeError, ValueError):
                pass
        return item(label,d,'value',d.get('unit',''),d.get('change'),'macro',rule,age,note=note)
    def layer(id,label,items,missing):
        ds={i['direction'] for i in items};state='MIXED' if {'PRESSURE_UP','PRESSURE_DOWN'}<=ds else 'PRESSURE_UP' if 'PRESSURE_UP' in ds else 'PRESSURE_DOWN' if 'PRESSURE_DOWN' in ds else 'UNRESOLVED'
        return {'id':id,'name':label,'state':state,'items':items,'missing':missing,'coverage':sum(i['direction']!='UNAVAILABLE' for i in items),'total':len(items)}
    tm=tic.get('months',[]);tv=tic.get('series',{}).get('Grand Total',[])
    ticrow={'date':tm[0]+'-01','value':tv[0]} if tm and tv else {}
    layers=[
      layer('FISCAL','재정 여력·부담',[
        item('순이자/세입',ff,'interest_to_receipts_pct','%',delta(ff.get('interest_to_receipts_pct'),ff.get('prior_interest_to_receipts_pct')),'fiscal','UP',date_key='observation_date',note='전년 동일 회계연도 누계 대비 %p'),
        item('순이자/총지출',ff,'interest_to_outlays_pct','%',delta(ff.get('interest_to_outlays_pct'),ff.get('prior_interest_to_outlays_pct')),'fiscal','UP',date_key='observation_date',note='같은 재정 원인 계열, 독립 경보 아님'),
        item('향후 12개월 만기액',m,'next_12_calendar_months_million_usd','백만 USD',ref='maturity',date_key='observation_date',note='예정 만기액, 순발행 아님'),
        item('법정 한도 잔여액',hh,'headroom_million_usd','백만 USD',delta(hh.get('headroom_million_usd'),prev(h,'data').get('headroom_million_usd')),'debt_limit','DOWN',note='법정 여유 감소는 재정 제약; 금리 방향 자체는 불명')],
        ['국채 발행계획·차환 비용','부채한도 법안 및 특별조치']),
      layer('CREDIT','민간 신용 창출·스트레스',[
        macro('BUSLOANS','기업대출 잔액',note='전년 동기 증가율; 신규 대출과 다름'),
        macro('DRTSCILM','중대형 대출기준','UP','전분기 순비율 상승은 신용 긴축'),
        macro('DRSDCILM','중대형 대출수요',note='수요 약화는 긴축 및 경기 둔화 대안 설명'),
        macro('CP_SPREAD','A2/P2−AA CP 스프레드',note='변화 산출 전 수준만 관찰')],
        ['대출 신규 취급·부도율','기업별 차환 비용']),
      layer('LIQUIDITY','자금조달·시장 유동성',[
        item('SOFR−IORB',p.get('data',{}).get('SOFR_IORB',{}),'value','bp',ref='policy',age=7,note='동일일 조달 비용 차이'),
        item('지급준비금',p.get('data',{}).get('WRESBAL',{}),'value','백만 USD',ref='policy',age=14),
        item('해외 국채 보유',ticrow,'value','십억 USD',delta(tv[0],tv[1]) if len(tv)>1 else None,'tic',age=120,note='보유잔액 변화; 순매매 아님'),
        item('딜러 국채 순포지션',last(pd),'net_position_million_usd','백만 USD',delta(last(pd).get('net_position_million_usd'),prev(pd).get('net_position_million_usd')),'dealer',age=21,note='순포지션 수준과 변화; 수용 여력 자체는 아님'),
        item('10년물 응찰배율',aa,'bid_to_cover','배',delta(aa.get('bid_to_cover'),ap.get('bid_to_cover')),'auction','DOWN',60,note='직전 입찰 비교; 발행 조건 차이 가능')],
        ['딜러의 실제 흡수 여력·시장 깊이','해외 순매매(TIC)']),
      layer('POLICY','정책 반응·제약',[
        macro('PCEPILFE','근원 PCE',note='전년 대비 변화율; 물가 제약의 맥락'),
        macro('GDPC1','실질 GDP',note='전년 대비 성장률'),
        item('IORB',p.get('data',{}).get('IORB',{}),'value','%',ref='policy',age=7),
        item('연준 총자산',p.get('data',{}).get('WALCL',{}),'value','백만 USD',ref='policy',age=14)],
        ['의회·정치·전쟁 사건 근거','통화정책 수단의 실제 실행 가능성']),
      layer('MARKET','시장 확인',[
        item('ACM 10년 기간 프리미엄',last(acm),'premium_pct','%p',delta(last(acm).get('premium_pct'),prev(acm).get('premium_pct')),'acm',age=14,note='모형 추정치, 독립 확인으로 합산하지 않음'),
        item('10년 명목금리',rr,'nominal_pct','%',delta(rr.get('nominal_pct'),rp.get('nominal_pct')),'rates','UP',7,note='15% 시나리오의 결과 변수'),
        item('10년 실질금리',rr,'real_pct','%',delta(rr.get('real_pct'),rp.get('real_pct')),'rates','UP',7,note='명목 분해 구성 요소; 독립 신호 아님'),
        item('10년 손익분기 물가',rr,'breakeven_pct','%',delta(rr.get('breakeven_pct'),rp.get('breakeven_pct')),'rates','UP',7,note='물가 기대 및 프리미엄; 독립 신호 아님')],
        ['교차시장·자금흐름 독립 확인'])]
    return {'schema':'GCLRI_INTEGRATED_V1','decision_date':today.isoformat(),'model_version':'FIVE_LAYER_EVIDENCE_V1','probability_pct':None,'probability_status':'NOT_CALIBRATED','scenario_horizon_years':3,'threshold_pct':15,'layers':layers,'sources':sources,'source_gaps':gaps,'regime_status':'UNRESOLVED','method':'Direction describes channel-specific pressure only; no additive score, causal attribution or probability. Context is not confirmation.'}

def collect(root,today):
    root=Path(root);target=root/'data/intelligence/gclri_integrated'
    doc=build(root,today)
    fingerprint=hashlib.sha256(json.dumps(doc,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    doc['vintage']=fingerprint
    path=target/'history'/today.isoformat()/(fingerprint+'.json')
    if not path.exists():write_json(path,doc)
    write_json(target/'latest.json',doc)
    index=target/'index.json'
    old=json.loads(index.read_text()) if index.exists() else {'schema':'GCLRI_INTEGRATED_INDEX_V1','records':[]}
    if not any(r['vintage']==fingerprint for r in old['records']):
        old['records'].append({'date':today.isoformat(),'vintage':fingerprint,'path':str(path.relative_to(root)),'states':{l['id']:l['state'] for l in doc['layers']},'probability_pct':None})
        write_json(index,old)
    return {'layers':len(doc['layers']),'source_gaps':doc['source_gaps']}
