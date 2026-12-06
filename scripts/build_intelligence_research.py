#!/usr/bin/env python3
"""Deterministic evidence brief; never an approved FULL report or recommendation."""
from datetime import date
import hashlib
import json
import math
from urllib.parse import quote

from update_intelligence_portal import write_json

# Explicit name matching is a research queue, not holdings/exposure verification.
LINKS = {
    'SIG-RATE-001': ('미국채', '장기 금리 변화에 따른 듀레이션 민감도 설명 준비',
                     '듀레이션·환헤지·파생 구조를 공식 자료로 확인'),
    'SIG-RATE-002': ('국채', '수익률곡선 변화에 따른 만기별 위험 설명 준비',
                     '국가·만기·통화가 해당 신호와 일치하는지 확인'),
    'SIG-CREDIT-001': ('회사채', '신용스프레드 변화와 이자수익의 상충 관계 점검',
                       '신용등급·만기·유동성·국가 차이를 확인'),
}
GAPS = [
    '레짐 신뢰도·흡수력 점수: 승인된 산출 근거가 없어 미산정',
    '투자자 수급: 투자자 유형별 원천·시장폭·집중도·지속성 검증 필요',
    '경쟁상품: 동일 노출의 보수·유동성·추적오차·자금유입 비교 미완료',
    '신상품: 기존 상품 중복·수요·지수 구현·거래비용 검증 전 점수 및 출시 판단 보류',
    '정식 FULL 보고서: 외부 근거와 반론을 검토한 최종 판단 패키지 필요',
]


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)



def movement_context(inputs, sid, row, delta):
    # Match the exact observation vintage. Prior 60 differences exclude current move.
    series=inputs.get('market_history',{}).get('series',{}).get(sid,[])
    try:
        pairs=sorted((date.fromisoformat(x['date']),x['value']) for x in series if finite(x.get('value')))
        current=date.fromisoformat(row['observation_date']);prior=date.fromisoformat(row['prior_observation_date'])
        pairs=[x for x in pairs if x[0]<=current]
        if len(pairs)<62 or pairs[-1]!=(current,row['value']) or pairs[-2]!=(prior,row['prior_value']) or delta is None:raise ValueError()
        baseline=[abs(pairs[i][1]-pairs[i-1][1]) for i in range(len(pairs)-61,len(pairs)-1)]
        percentile=100*sum(v<=abs(delta) for v in baseline)/len(baseline)
        return {'normal_range_status':'LARGE_RELATIVE_MOVE' if percentile>=95 and abs(delta)>0 else 'WITHIN_REFERENCE_RANGE','reference_count':len(baseline),'absolute_move_percentile':percentile,'reference_method':'60 previous absolute observation differences; not a probability or seasonal attribution'}
    except (ValueError,TypeError,KeyError,IndexError):return {'normal_range_status':'INSUFFICIENT_MATCHED_HISTORY'}


def daily_comments(inputs):
    comments = []
    for sid, row in sorted(inputs['market'].get('series', {}).items()):
        value, prior = row.get('value'), row.get('prior_value')
        valid = finite(value) and finite(prior)
        delta = value - prior if valid else None
        unit = row.get('unit', '')
        description = ('변화 없음' if delta == 0 else ('상승' if delta > 0 else '하락')) if valid else '비교 자료 부족'
        observed = row.get('observation_date')
        comments.append({
            'series_id': sid, 'observation_date': observed,
            'prior_observation_date': row.get('prior_observation_date'),
            'value': value if finite(value) else None, 'change_1obs': delta,
            'change_unit': 'percentage_points' if unit == 'Percent' else unit,
            'observation_comment': description + (' · 전 관측 대비 ' + format(delta, '.6g') + ('%p' if unit == 'Percent' else ' ' + unit) if valid else ''),
            'cause_status': 'NOT_ATTRIBUTED',
            'cause_comment': '수치 변화만으로 원인을 확정하지 않음. 동일 시점 공식 발표·정책·입찰·시장 사건의 근거 연결 필요.',
            **movement_context(inputs,sid,row,delta),
            'scheduled_events': [e for e in inputs.get('release_calendar',{}).get('events',[]) if e['date_et']==observed] if row.get('frequency')=='Daily' else [],
            'seasonality_status': 'NOT_EVALUATED',
            'seasonality_comment': '월말·분기말·세금·휴장 효과는 다년 이력과 달력 비교 전 미확인.',
            'strategic_interpretation_status': 'RESEARCH_QUESTION_ONLY',
            'unverified_hypothesis_status': 'NO_EVIDENCE_LINKED',
            'scenario_15pct_impact': 'UNRESOLVED',
            'freshness': row.get('data_state', 'UNAVAILABLE'),
            'source_url': row.get('source_url'),
            'next_check': '발표·사건 시각과 관측일 정렬, 대안 설명 및 반증 확인',
        })
    return comments


def build(inputs):
    today = date.fromisoformat(inputs['asof_date'])
    observations = []
    for key, row in sorted(inputs['market'].get('series', {}).items()):
        try:
            age = (today - date.fromisoformat(row['observation_date'])).days
            fresh = (row.get('data_state') == 'CURRENT' and
                     0 <= age <= inputs['series_registry'][key]['stale_after_days'] and
                     finite(row.get('value')))
        except (KeyError, TypeError, ValueError):
            fresh = False
        observations.append({
            'series_id': key, 'name': row.get('name'),
            'observation_date': row.get('observation_date'),
            'value': row.get('value') if finite(row.get('value')) else None,
            'unit': row.get('unit'), 'fresh_for_report': fresh,
            'source_url': 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=' + quote(key, safe=''),
        })
    observed = {row['series_id']: row for row in observations}
    signals = []
    for signal in inputs['signals'].get('signals', []):
        details = signal.get('details', [])
        # A signal is usable only when all contributing observations match the current source.
        usable = bool(details) and all(
            d.get('series_id') in observed and observed[d['series_id']]['fresh_for_report'] and
            d.get('observation_date') == observed[d['series_id']]['observation_date'] and
            finite(d.get('latest_value')) and d['latest_value'] == observed[d['series_id']]['value']
            for d in details)
        if inputs['publication_blockers']:
            usable = False  # a blocked global vintage cannot support a new marketing conclusion
        signals.append({
            'signal_id': signal['signal_id'], 'state': signal.get('signal_state'),
            'direction': signal.get('direction'), 'strongest_series': signal.get('strongest_series'),
            'usable_for_research': usable, 'production_eligible': False,
        })
    inventory = inputs['rise_inventory']
    matches = []
    try:
        inventory_current = 0 <= (today - date.fromisoformat(inventory['observed_on'])).days <= 5
    except (KeyError, TypeError, ValueError):
        inventory_current = False
    if inventory_current:
        for signal in signals:
            if not signal['usable_for_research'] or signal['state'] not in {'WATCH', 'ACTIVE_CANDIDATE'}:
                continue
            rule = LINKS.get(signal['signal_id'])
            if not rule:
                continue
            token, message, verification = rule
            for product in sorted(inventory.get('products', []), key=lambda x: x['code']):
                if (product.get('status') == 'OBSERVED' and token in product['name'] and
                        product.get('last_observed_on') == inventory['observed_on']):
                    matches.append({'code': product['code'], 'name': product['name'],
                                    'inventory_asof': inventory['observed_on'],
                                    'signal_id': signal['signal_id'], 'matched_name_token': token,
                                    'basis': 'NAME_ONLY_UNVERIFIED_EXPOSURE',
                                    'internal_discussion_topic': message, 'required_check': verification})
    gate = inputs['regime_gate']
    return {
        'schema_version': '1.0', 'document_type': 'RESEARCH_DRAFT',
        'asof_date': inputs['asof_date'], 'production_eligible': False,
        'publication_eligible': False, 'source_hashes': inputs['source_hashes'],
        'publication_blockers': inputs['publication_blockers'],
        'observations': observations, 'signals': signals,
        'daily_commentary': daily_comments(inputs),
        'release_calendar': inputs.get('release_calendar',{}),
        'gate_observation': {'state': gate.get('gate_state'),
                             'independent_persistent_channels': gate.get('independent_persistent_channel_count'),
                             'usable': not bool(inputs['publication_blockers'])},
        'validation_state': inputs['validation'].get('validation_state'),
        'rise_inventory_current': inventory_current, 'rise_research_candidates': matches,
        'unresolved': GAPS,
        'counterchecks': [
            '같은 원천 시계열을 공유하는 신호는 독립된 시장 확인으로 합산하지 않는다.',
            '금리 하락만으로 성장 둔화와 인플레이션 완화를 구분할 수 없다. 신용·수급 등 독립 근거가 필요하다.',
            '관측 지연·수정과 서로 다른 관측일은 동일 시점 시장 움직임으로 해석하지 않는다.',
        ],
        'next_actions': [
            '차단 원천의 새 관측값을 수집하고 전체 체인을 다시 실행',
            '후보 ETF 공식 투자설명서의 실제 노출·환헤지·듀레이션 확인',
            'FULL 패키지의 수치·외부 근거·반론 검토 후 기존 게시 검증 실행',
        ],
    }


def render(draft):
    lines = [f"# RISE 자동 연구 초안 — {draft['asof_date']}",
             '검토용 · 정식 보고서 아님 · 투자판단 및 외부 마케팅 사용 불가',
             '\n## 게시 차단 사유', *(draft['publication_blockers'] or ['원천 차단 없음; FULL 검토 별도 필요']),
             '\n## 원천 관측 (발행일과 구분)']
    for row in draft['observations']:
        lines.append(f"- {row['series_id']} | {row['observation_date']} | {row['value']} {row['unit']} | "
                     f"{'신선도 통과' if row['fresh_for_report'] else '최신 근거로 사용 불가'} | {row['source_url']}")
    lines += ['\n## 기존 엔진 신호 (새 판단 아님)']
    for row in draft['signals']:
        lines.append(f"- {row['signal_id']}: {row['state']} / {row['direction']} / "
                     f"연구 연결 {'가능' if row['usable_for_research'] else '보류'}")
    lines += ['\\n## 지표별 데일리 코멘트 · 자동 관측 요약']
    for item in draft.get('daily_commentary', []):
        lines.append(f"- {item['series_id']} ({item['observation_date']}): {item['observation_comment']} | 원인: {item['cause_status']} | 계절성: {item['seasonality_status']}")
        lines.append('  ' + item['cause_comment'] + ' ' + item['seasonality_comment'])
    lines += [f"관문 원본: {draft['gate_observation']} / 검증: {draft['validation_state']}",
              '\n## RISE 상품 조사 목록 (상품명 일치만 확인; 추천 순위 아님)']
    for row in draft['rise_research_candidates']:
        lines.append(f"- {row['code']} {row['name']} ({row['inventory_asof']}) ← {row['signal_id']}: "
                     f"{row['internal_discussion_topic']}; 필요 확인: {row['required_check']}")
    if not draft['rise_research_candidates']:
        lines.append('현재 검증된 연결 후보 없음. 입력 차단·목록 관측일·신호 상태를 확인한다.')
    for title, key in [('반론·오판 점검', 'counterchecks'), ('미완료 평가', 'unresolved'), ('다음 조치', 'next_actions')]:
        lines += ['\n## ' + title, *('- ' + item for item in draft[key])]
    return '\n'.join(lines) + '\n'


def save(root, draft):
    body = render(draft)
    payload = json.dumps(draft, ensure_ascii=False, sort_keys=True, allow_nan=False)
    fingerprint = hashlib.sha256((payload + '\n' + body).encode()).hexdigest()
    target = root / 'data/intelligence/research' / draft['asof_date'] / fingerprint
    target.mkdir(parents=True, exist_ok=True)
    write_json(target / 'draft.json', draft)
    (target / 'report.md').write_text(body, encoding='utf-8')
    # Content-addressed paths preserve same-date revisions and make identical reruns idempotent.
    result = {'status': 'RESEARCH_DRAFT', 'path': str(target.relative_to(root)), 'sha256': fingerprint}
    # Append one immutable decision vintage per distinct research draft.
    risk_path = root / 'data/intelligence/risk_15_history.json'
    history = json.loads(risk_path.read_text()) if risk_path.exists() else {'schema_version': '1.0', 'records': []}
    if history.get('schema_version') != '1.0' or not isinstance(history.get('records'), list):
        raise ValueError('RISK_HISTORY_INVALID')
    yield_row = next((r for r in draft['observations'] if r['series_id'] == 'DGS10'), {})
    record = {'decision_date': draft['asof_date'], 'vintage': fingerprint,
              'model_version': 'OBSERVATION_ONLY_V1', 'horizon_years': 3,
              'threshold_pct': 15, 'probability_pct': None,
              'probability_status': 'NOT_CALIBRATED', 'yield_pct': yield_row.get('value'),
              'yield_observation_date': yield_row.get('observation_date'),
              'yield_fresh': yield_row.get('fresh_for_report', False),
              'signals': draft['signals'], 'blockers': draft['publication_blockers'],
              'research_path': str(target.relative_to(root))}
    if not any(r['vintage'] == fingerprint for r in history['records']):
        history['records'].append(record)
        write_json(risk_path, history)
    write_json(root / 'data/intelligence/research_latest.json', result)
    return result
