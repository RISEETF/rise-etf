'use strict';
const byId=id=>document.getElementById(id);
const set=(id,value)=>{byId(id).textContent=value;};
const formatTime=value=>Number.isFinite(Date.parse(value))?new Date(value).toLocaleString('ko-KR',{timeZone:'Asia/Seoul',hour12:false}):'시각 미확인';
const failures=[];
async function load(path,render,onError){try{const r=await fetch(path,{cache:'no-store'});if(!r.ok)throw new Error(r.status);render(await r.json());}catch(e){onError();failures.push(path);set('loadError',`${failures.length}개 자료를 불러오지 못했습니다. 상세 페이지에서 확인해 주세요.`);}}
set('today',new Date().toLocaleDateString('ko-KR',{timeZone:'Asia/Seoul',year:'numeric',month:'long',day:'numeric',weekday:'long'}));
load('intelligence/data/latest.json',d=>{set('reportDate',d.asof_date||'미확인');set('reportType',d.schema_version==='1.2'?'자동 연구 보고서 · 자료별 기준일 명시':d.schema_version==='1.1'?'자동 연구 보고서 · '+(d.coverage?.state==='PARTIAL'?'일부 분석 제외':'원천 신선도 통과'):d.snapshot_type==='SUMMARY_ONLY'?'요약본 · 정식 보고서와 구분':'정식 보고서');set('briefAsOf',`${d.asof_date} 보고서 기준${d.regime_assessment==='CARRIED_FORWARD_NOT_RECONFIRMED'?' · 레짐 판단 이월':''}`);const labels={VIXCLS:'미국 변동성 VIX',DGS10:'미국 10년 금리',BAMLH0A0HYM2:'하이일드 스프레드'};
const highlights=['VIXCLS','DGS10','BAMLH0A0HYM2'].map(id=>(d.observations||[]).find(r=>r.series_id===id&&Number.isFinite(r.value))).filter(Boolean);
set('topChange',highlights.length?highlights.map(r=>labels[r.series_id]+' '+r.value.toLocaleString('ko-KR',{maximumFractionDigits:2})+(r.unit==='Percent'?'%':'')+' ('+r.observation_date+')').join(' · '):d.top_change||'핵심 변화 미제공');set('topRisk',d.top_risk?`핵심 위험 · ${d.top_risk}`:'위험 판단 미제공');},()=>{set('reportDate','확인 불가');set('reportType','자료 불러오기 실패');set('topChange','최근 보고서를 불러올 수 없습니다.');});
load('data/signals/latest.json',d=>{if(!Array.isArray(d.signals))throw new Error('signals');set('signalCount',`${d.signals.filter(x=>['WATCH','ACTIVE_CANDIDATE'].includes(x.signal_state)).length}개`);const dates=d.signals.flatMap(s=>(s.details||[]).map(v=>v.observation_date).filter(Boolean));const newest=dates.length?dates.sort().at(-1):'미확인';set('signalDate',`원자료 최근 관측 ${newest} · 계산 ${formatTime(d.built_at_utc)} · 연구용`);},()=>{set('signalCount','확인 불가');set('signalDate','자료 불러오기 실패');});
// Keep the last observed exchange count distinct from current collection health.
function inventorySummary(d,status){
  const validDate=v=>typeof v==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(v)&&Number.isFinite(Date.parse(v));
  if(!Number.isInteger(d.observed_count)||d.observed_count<0||!validDate(d.observed_on)||!Array.isArray(d.products))throw new Error('inventory');
  const observed=d.products.filter(p=>p.status==='OBSERVED');
  if(observed.length!==d.observed_count||new Set(observed.map(p=>p.code)).size!==observed.length||observed.some(p=>typeof p.code!=='string'||!/^[0-9A-Z]{6}$/.test(p.code)))throw new Error('inventory count');
  const matches=status?.status==='SUCCESS'&&status.observation_date===d.observed_on&&status.raw_sha256&&status.raw_sha256===d.raw_sha256;
  const health=matches?'최근 수집 성공':status?.status==='SUCCESS'?'수집본 대조 필요':status?.status==='FAILED'?'최근 수집 실패 · 이전 관측 유지':'최근 수집 상태 미확인';
  return {count:`${d.observed_count}개`,date:`${d.observed_on} KRX 관측 · ${health} · 현재 상장 수와 다를 수 있음`};
}
async function loadInventory(){
  let status=null;
  try{const r=await fetch('data/krx_collection_status.json',{cache:'no-store'});if(r.ok)status=await r.json();}catch(e){/* last observed count remains available */}
  await load('data/quality/krx_rise_inventory.json',d=>{const result=inventorySummary(d,status);set('etfCount',result.count);set('etfDate',result.date);},()=>{set('etfCount','확인 불가');set('etfDate','자료 불러오기 실패 또는 원장 불일치');});
}
loadInventory();
load('data/operations/intelligence.json',d=>{const labels={BLOCKED:'발행 보류',FAILED:'실행 실패',PUBLISHED:'게시 완료',UNCHANGED:'변경 없음'};const result=d.status==='PUBLISHED'?'생성 성공 · 배포 미확인':labels[d.status]||'상태 확인 필요';set('publishState',result);set('runDate',`실행 ${formatTime(d.finished_at_utc)}`);set('runStamp',d.note||'계산·게시·원격 배포 결과는 별도로 확인해야 합니다.');const list=byId('blockers');list.replaceChildren();const reasons=(d.blockers||[]).map(x=>x==='FULL_INPUT_PACKAGE_MISSING'?'정식 보고서 입력 미준비':x.startsWith('STALE_OR_UNAVAILABLE:')?`관측 자료 지연 · ${x.split(':')[1]}`:x);for(const x of d.coverage_exclusions||[])reasons.push(`보고서 분석 제외 · ${x.series_id} (${x.observation_date})`);for(const x of d.dated_context||[])reasons.push(`기준일 자료 활용 · ${x.series_id} (${x.observation_date})`);if(d.error)reasons.push('계산 단계 오류 · 실행 기록 확인');if(d.status==='PUBLISHED')reasons.unshift('보고서 생성 성공 · Git push/Pages 배포 별도 검증 필요');for(const text of reasons.length?reasons:[d.status==='FAILED'?'실행 오류 · 상세 기록 확인':'최근 실행에 기록된 게시 차단 사유 없음']){const li=document.createElement('li');li.textContent=text;list.append(li);}},()=>{set('publishState','확인 불가');set('runDate','자료 불러오기 실패');byId('blockers').replaceChildren();const li=document.createElement('li');li.textContent='실행 기록을 불러올 수 없습니다.';byId('blockers').append(li);});
