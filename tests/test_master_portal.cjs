const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const {chromium} = require('playwright');
const root = path.resolve(__dirname, '..');
const master = JSON.parse(fs.readFileSync(path.join(root, 'data/master/latest.json')));
const displayedProducts=[...master.products,...(master.pending_products || [])];
const server = http.createServer((req,res) => {
  const file = path.join(root, req.url === '/' ? 'index.html' : req.url.split('?')[0]);
  if (!file.startsWith(root + path.sep)) {res.writeHead(403).end(); return;}
  fs.readFile(file, (error, data) => {
    if(error) {res.writeHead(404).end();return;}
    res.setHeader('Content-Type', ({'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json'})[path.extname(file)] || 'text/plain');
    res.end(data);
  });
});
(async () => {
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
  const browser = await chromium.launch({headless:true,channel:process.env.RISE_TEST_BROWSER_CHANNEL||undefined});
  try {
    const page = await browser.newPage({viewport:{width:1280,height:900}});
    const errors=[]; page.on('pageerror', e=>errors.push(e.message));
    const url=`http://127.0.0.1:${server.address().port}`;
    await page.goto(url+'/research.html');
    await page.getByLabel('비밀번호',{exact:true}).fill('incorrect');
    await page.getByRole('button',{name:'입장하기'}).click();
    await page.getByText('비밀번호를 다시 확인해 주세요.').waitFor();
    assert.equal(await page.locator('header').first().isVisible(),false);
    await page.getByLabel('비밀번호',{exact:true}).fill('rise');
    await page.getByRole('button',{name:'입장하기'}).click();
    await page.locator('#rise-entry').waitFor({state:'detached'});
    await page.goto(url);
    await page.waitForFunction(()=>document.getElementById('etfCount').textContent!=='—');
    const inventory=JSON.parse(fs.readFileSync(path.join(root,'data/quality/krx_rise_inventory.json')));
    assert.equal(await page.locator('#etfCount').textContent(),`${inventory.observed_count}개`);
    await page.route('**/data/krx_collection_status.json', route=>route.fulfill({contentType:'application/json',body:JSON.stringify({status:'FAILED'})}));
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('etfDate').textContent.includes('최근 수집 실패'));
    assert.equal(await page.locator('#etfCount').textContent(),`${inventory.observed_count}개`);
    await page.unroute('**/data/krx_collection_status.json');
    await page.route('**/data/quality/krx_rise_inventory.json',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({...inventory,observed_count:inventory.observed_count+1})}));
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('etfCount').textContent==='확인 불가');
    await page.unroute('**/data/quality/krx_rise_inventory.json');
    await page.reload();
    await page.waitForFunction(n=>document.getElementById('etfCount').textContent===n,`${inventory.observed_count}개`);
    assert.equal(await page.locator('.metric').count(),4);
    const briefReport=JSON.parse(fs.readFileSync(path.join(root,'intelligence/data/latest.json')));
    await page.waitForFunction(n=>document.querySelectorAll('#workSignals .issue-card').length===n,briefReport.decision_board.length);
    if(briefReport.decision_board.some(r=>r.signal_id==='SIG-MKT-001')){
      await page.locator('#workSearch').fill('미국 주식 변동성');
      assert.equal(await page.locator('#workSignals .issue-card').count(),1);
      assert.match(await page.locator('#workSignals').textContent(),/내부 검토용 응대 초안/);
      assert.match(await page.locator('#workSignals').textContent(),/관련성·편입·수혜가 확인된 상품 목록이 아닙니다/);
      assert.ok((await page.locator('#workSignals .issue-links a').first().getAttribute('href')).startsWith('etf.html?q='));
      assert.ok(await page.locator('#workSignals .issue-evidence a').count()>0);
      await page.locator('#workSearch').fill('NO_MATCH_BRIEF_999');
      assert.equal(await page.locator('#workSignals').textContent(),'검색 결과 없음');
      await page.locator('#workSearch').fill('');
    }

    await page.waitForFunction(()=>document.querySelectorAll('#macroBoard .macro-card').length>0);
    const homeReport=JSON.parse(fs.readFileSync(path.join(root,'intelligence/data/latest.json')));
    assert.equal(await page.locator('#macroBoard .macro-card').count(),homeReport.observations.length);
    assert.equal(await page.locator('nav[aria-label="주 메뉴"]').count(),1);
    assert.equal(await page.locator('nav[aria-label="전체 서비스"]').count(),0);
    const sectorHome=JSON.parse(fs.readFileSync(path.join(root,'data/sector_series/latest.json')));
    for(const days of [7,30,90]){
      await page.locator('#sectorOverviewPeriod').selectOption(String(days));
      const window=(sectorHome.windows||[]).find(w=>w.calendar_days===days)||(days===30?sectorHome:null);
      const expected=(window?.rows||[]).filter(r=>r.role==='primary').length;
      await page.waitForFunction(n=>document.querySelectorAll('#sectorHeatmap .sector-tile').length===n,expected);
      if(expected)assert.ok((await page.locator('#sectorHeatmap a').first().getAttribute('href')).endsWith('&days='+days));
    }
    await page.locator('#sectorOverviewPeriod').selectOption('30');
    assert.equal(await page.locator('.modules > a').count(),8);
    assert.equal(await page.locator('.modules a[href="sectors.html"]').count(),1);
    assert.equal(await page.locator('.modules a[href="corporate.html"]').count(),1);
    assert.equal(await page.locator('table').count(),0,'Landing page should not contain detailed tables');
    await page.locator('.modules a[href$="#gclri"]').click();
    await page.waitForSelector('#gclri.active');
    assert.equal(await page.locator('#daily').isVisible(),false);
    const automaticReport=JSON.parse(require('node:child_process').execFileSync('python',['-c',`import sys,json
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,'scripts')
from run_intelligence_daily import prepare_input
from build_intelligence_full import compose
from update_intelligence_portal import read_json
root=Path.cwd()
print(json.dumps(compose(prepare_input(root,datetime.now(timezone.utc)),read_json(root/'intelligence/data/latest.json'))[0]))`],{cwd:root,encoding:'utf8'}));
    await page.evaluate(d=>render(d),automaticReport);
    assert.match(await page.locator('#regimeConf').textContent(),/신뢰도 미산정/);
    assert.match(await page.locator('#date').textContent(),/자료별 기준일 명시/);
    assert.match(await page.locator('#regime').textContent(),/오늘 재확정 아님/);
    assert.match(await page.locator('#macroAbs').textContent(),/미산정/);
    assert.equal((await page.locator('#regimeConf').textContent()).includes('null%'),false);
    await page.goBack();
    assert.equal(await page.locator('h1').textContent(),'오늘의 시장, 한눈에.');
    await page.setViewportSize({width:390,height:844});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.setViewportSize({width:1280,height:900});
    await page.goto(url+'/research.html');
    await page.waitForFunction(()=>!document.getElementById('search').disabled);
    assert.deepEqual(await page.evaluate(()=>krxFreshness('2026-09-23','2026-09-27T15:00:00Z',Date.parse('2026-09-27T15:00:00Z'))),{calendarDays:5,needsReview:true});
    assert.deepEqual(await page.evaluate(()=>krxFreshness('2026-09-25','2026-09-27T14:59:00Z',Date.parse('2026-09-27T14:59:00Z'))),{calendarDays:2,needsReview:false});
    assert.equal(await page.evaluate(()=>{try{krxFreshness('2026-09-29','2026-09-27T15:00:00Z',Date.parse('2026-09-27T15:00:00Z'));return false;}catch(_){return true;}}),true);
    assert.equal(await page.locator('#products tr').count(),displayedProducts.length);
    assert.equal(await page.locator('#total').textContent(),displayedProducts.length.toLocaleString('ko-KR'));
    await page.waitForFunction(()=>document.getElementById('operationsRows').children.length>0);
    assert.match(await page.locator('#operationsRows').textContent(),/RISE 공식 종목 목록.*KRX ETF 일별 대조.*USD\/KRW 참고환율/);
    assert.match(await page.locator('#operationsRows').textContent(),/하나은행과 혼용하지 않음/);
    await page.waitForFunction(()=>document.getElementById('rsTasks').children.length>0);
    assert.match(await page.locator('#rsTasks').textContent(),/종목 식별 검증.*SPY.*국내 가격 조정 방식.*148020/);
    assert.ok(await page.locator('#rsWindows li').count()>=3);
    const rsFile=JSON.parse(fs.readFileSync(path.join(root,'data/research/rs.json')));
    assert.match(await page.locator('#rsTasks').textContent(),rsFile.fx_basis==='HANA_FINAL_NOTICE_MIDPOINT'?/환율 고시 시각 정렬/:/종가 시점 환율/);
    if(rsFile.session_finality) assert.match(await page.locator('#rsWindows').textContent(),/종가 보호:.*다음 현지 날짜에 다시 수집한 가격/);
    if(master.pending_products?.length) assert.match(await page.locator('#products').textContent(),/공식 코드 확인 중/);
    const changes=JSON.parse(fs.readFileSync(path.join(root,'data/master/changes.json')));
    await page.waitForFunction(()=>!document.getElementById('masterChangesStatus').textContent.includes('확인 중'));
    assert.equal(await page.locator('#masterChanges li').count(),Math.min(changes.events.length,20));
    // Synthetic comparison exercises delayed KRX publication without claiming live verification.
    const krxFixture={status:'KRX_DAILY_IDENTITY_COMPARISON',observed_on:'2026-09-22',issuer_effective_date:master.effective_date,
      retrieved_at:'2026-09-23T00:00:00+00:00',issuer_product_count:displayedProducts.length,
      rows:displayedProducts.map((p,i)=>({detail_id:p.detail_id,issuer_code:p.code,issuer_name:p.name,issuer_listed_on:p.listed_on,
        status:i===0?'NOT_OBSERVED':'MATCHED_CODE_NAME',candidate_codes:[],krx_code:null,krx_name:null})),
      counts:{NOT_OBSERVED:1,MATCHED_CODE_NAME:displayedProducts.length-1},krx_rise_without_confirmed_issuer_code:[],
      lifecycle_notices:{status:'SUCCESS',attempted_at:'2026-09-24T01:00:00+00:00',window_start:'2026-08-25',window_end:'2026-09-24',events:[
        {receipt_id:'20260918000210',name:'RISE synthetic fixture',code:'123456',kind:'LISTING_NOTICE',published_at:'2026-09-18T16:13:00+09:00',effective_date:'2026-09-22',verification:'NOTICE_CODE_DATE_VERIFIED',in_latest_search:true,last_checked_at:'2026-09-24T01:00:00+00:00',viewer_url:'https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno=20260918000210'}]}};
    await page.route('**/data/quality/krx_master_reconciliation.json',r=>r.fulfill({contentType:'application/json',body:JSON.stringify(krxFixture)}));
    await page.route('**/data/krx_collection_status.json',r=>r.fulfill({contentType:'application/json',body:JSON.stringify({status:'FAILED',attempted_at:'2026-09-23T00:00:00+00:00',reason:'KRX_PUBLIC_REPORT_DATE_REGRESSION',rejected_observed_on:'2026-09-18',retained_observed_on:'2026-09-23'})}));
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('krxStatus').textContent.includes('운용사 목록'));
    assert.match(await page.locator('#krxDates').textContent(),/달력일.*수집 성공은 최신 거래일 확보를 뜻하지 않습니다/);
    assert.equal(await page.locator('#krxIssues li').count(),1);
    assert.match(await page.locator('#krxIssues').textContent(),/폐지 확정 아님/);
    assert.equal(await page.locator('#kindRows tr').count(),1);
    assert.match(await page.locator('#kindRows').textContent(),/본문 코드·날짜 확인/);
    assert.match(await page.locator('#kindRows').textContent(),/2026-09-22/);
    await page.waitForFunction(()=>document.getElementById('krxAttempt').textContent.includes('실패'));
    assert.match(await page.locator('#krxAttempt').textContent(),/과거 기준일 응답 차단.*차단 기준일 2026-09-18.*유지 기준일 2026-09-23/);
    krxFixture.rows[0].issuer_name='RISE changed fixture';
    krxFixture.lifecycle_notices.status='FAILED';
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('krxStatus').textContent.includes('재대조 대기'));
    assert.equal(await page.locator('#krxIssues li').count(),0);
    assert.equal(await page.locator('#kindRows tr').count(),1);
    assert.match(await page.locator('#kindStatus').textContent(),/실패 · 마지막 성공 공시 유지/);
    krxFixture.lifecycle_notices.events[0].viewer_url='javascript:alert(1)';
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('kindStatus').textContent.includes('공시 형식 확인 필요'));
    assert.equal(await page.locator('#kindRows tr').count(),0);
    await page.unroute('**/data/quality/krx_master_reconciliation.json');
    await page.unroute('**/data/krx_collection_status.json');
    await page.reload();
    const research=JSON.parse(fs.readFileSync(path.join(root,'data/research/rs.json')));
    await page.waitForFunction(()=>!document.getElementById('researchHorizon').disabled);
    for(const days of [30,7,60]) {
      await page.locator('#researchHorizon').selectOption(String(days));
      const window=research.windows.find(w=>w.calendar_days===days);
      assert.equal(await page.locator('#researchRows tr').count(),window.rows.length);
      if(window.rows.length) assert.match(await page.locator('#researchStatus').textContent(),new RegExp(window.start_date));
    }
    await page.locator('#researchHorizon').selectOption('30');
    const currentWindow=research.windows.find(w=>w.calendar_days===30);
    await page.locator('#researchBasis').selectOption('local');
    const localOrder=[...currentWindow.rows].sort((a,b)=>a.local_rank-b.local_rank || a.instrument_id.localeCompare(b.instrument_id)).map(r=>r.instrument_id);
    assert.deepEqual(await page.locator('#researchRows tr').evaluateAll(rows=>rows.map(r=>r.dataset.instrument)),localOrder);
    assert.match(await page.locator('#researchRSHeading').textContent(),/현지통화/);
    await page.locator('#researchBasis').selectOption('krw');
    assert.equal(await page.locator('#researchSources li').count(),research.sources.length+1);
    const coverage=JSON.parse(fs.readFileSync(path.join(root,'data/series/status.json')));
    await page.waitForFunction(count=>document.querySelectorAll('#seriesRows tr').length===count,coverage.series.length);
    assert.match(await page.locator('#seriesStatus').textContent(),/RS 계산 보류/);
    const universe=JSON.parse(fs.readFileSync(path.join(root,'data/universe/status.json')));
    await page.waitForFunction(count=>document.querySelectorAll('#universeRows tr').length===count,universe.groups.length);
    assert.match(await page.locator('#universeStatus').textContent(),/대표자산 확정 0개/);
    assert.match(await page.locator('#universeRows').textContent(),/SPY/);
    assert.match(await page.locator('#universeRows').textContent(),/미국 국채 잔존만기 7~10년/);
    assert.match(await page.locator('#universeRows').textContent(),/2026-06-30 팩트시트/);
    assert.match(await page.locator('#universeRows').textContent(),/S&P 500 Index \(KRW\)\(T-1\)/);
    assert.match(await page.locator('#universeRows').textContent(),/서로 다른 수익률 기준/);
    assert.equal(await page.locator('#universeRows a[href="https://riseetf.co.kr/upload/cdn/2026/09/08/20260908bbf1937eb74144b.pdf"]').count(),1);
    await page.waitForFunction(()=>document.getElementById('issuerStatus').textContent.includes('최근 구간 8건'));
    assert.match(await page.locator('#issuerStatus').textContent(),/배당락일 확인 대기/);
    assert.match(await page.locator('#issuerSplit').textContent(),/2020-08-31/);
    await page.locator('#search').fill(master.products[0].code);
    assert.equal(await page.locator('#products tr').count(),1);
    await page.locator('#search').fill('NO_MATCH_999');
    assert.equal(await page.locator('#products tr').count(),0);
    assert.equal(await page.locator('#empty').isVisible(),true);
    await page.locator('#reset').click();
    const category=master.products[0].primary_category;
    await page.locator('#category').selectOption(category);
    assert.equal(await page.locator('#products tr').count(),displayedProducts.filter(p=>p.primary_category===category).length);
    await page.locator('#reset').click();
    await page.screenshot({path:'/tmp/rise-master-desktop.png'});
    await page.setViewportSize({width:390,height:844});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.screenshot({path:'/tmp/rise-master-mobile.png'});
    let legacyRequests=0;
    const synthetic={...research,latest_common_date:'2000-01-08',windows:[{calendar_days:30,start_date:'1999-12-09',end_date:'2000-01-08',actual_calendar_days:30,status:'CALCULATED_RESEARCH_ONLY',rows:[
      {instrument_id:'US_LISTED:SPY',name:'Test USD',currency:'USD',local_rank:2,krw_rank:1,local_return_pct:5,krw_return_pct:15.5,fx_return_pct:10,local_rs_vs_spy_pct:0,krw_rs_vs_spy_pct:0},
      {instrument_id:'XKRX:TEST',name:'Test KRW',currency:'KRW',local_rank:1,krw_rank:2,local_return_pct:10,krw_return_pct:10,fx_return_pct:0,local_rs_vs_spy_pct:100*(1.1/1.05-1),krw_rs_vs_spy_pct:100*(1.1/1.155-1)}
    ]}]};
    await page.route('**/data/research/rs.json',route=>route.fulfill({contentType:'application/json',body:JSON.stringify(synthetic)}));
    await page.reload();
    await page.waitForFunction(()=>document.querySelectorAll('#researchRows tr').length===2);
    assert.equal(await page.locator('#researchFreshness').isVisible(),true);
    assert.match(await page.locator('#researchRows tr').first().textContent(),/\+10\.50%p/);
    assert.match(await page.locator('#researchSummary').textContent(),/다른 종목 2개/);
    await page.locator('#researchBasis').selectOption('local');
    assert.equal(await page.locator('#researchRows tr').first().getAttribute('data-instrument'),'XKRX:TEST');
    assert.equal(await page.locator('#researchRows tr').first().locator('td').nth(6).textContent(),'+4.76%');
    await page.locator('#researchHorizon').selectOption('60');
    assert.equal(await page.locator('#researchRows tr').count(),0);
    assert.equal(await page.locator('#researchSummary').textContent(),'');
    const hanaResearch={...synthetic,fx_basis:'HANA_FINAL_NOTICE_MIDPOINT',fx_notices:[{base_date:'2026-10-14',notice_at:'2026-10-15T07:51:20+09:00',notice_sequence:1206}]};
    await page.route('**/data/research/rs.json',route=>route.fulfill({contentType:'application/json',body:JSON.stringify(hanaResearch)}));
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('researchSources').textContent.includes('1206회차'));
    assert.match(await page.locator('#researchSources').textContent(),/하나은행 최종 고시 매매기준율/);
    assert.match(await page.locator('#researchSources').textContent(),/은행 기준일 2026-10-14/);
    await page.unroute('**/data/research/rs.json');
    await page.route('**/data/research/rs.json',route=>route.fulfill({status:404,body:'missing'}));
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('researchStatus').textContent.includes('표시할 수 없습니다'));
    await page.waitForFunction(()=>document.getElementById('rsReadiness').textContent.includes('확인 불가'));
    assert.equal(await page.locator('#rsTasks tr').count(),0);
    assert.equal(await page.locator('#researchRows tr').count(),0);
    await page.unroute('**/data/research/rs.json');
    page.on('request', r=>{if(r.url().endsWith('/data/latest.json'))legacyRequests++;});
    await page.route('**/data/master/latest.json', route=>route.fulfill({status:404,body:'missing'}));
    await page.route('**/data/quality/krx_rise_inventory.json', route=>route.fulfill({contentType:'application/json',body:JSON.stringify({
      schema_version:1,source_id:'KRX_OPEN_API_ETF_DAILY',observed_on:'2026-10-14',baseline_on:'2026-10-14',
      retrieved_at:'2026-10-15T00:00:00Z',observed_count:1,
      products:[{code:'123456',name:'RISE independent fixture',status:'OBSERVED'}],recent_changes:[]})}));
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('masterStatus').textContent.includes('표시할 수 없습니다'));
    await page.waitForFunction(()=>document.getElementById('operationsStatus').textContent.includes('상태 파일 확인 불가'));
    assert.match(await page.locator('#operationsRows').textContent(),/기준일 미확인.*KRX ETF 일별 대조/);
    assert.equal(await page.locator('#products tr').count(),0);
    assert.equal(await page.locator('#search').isDisabled(),true);
    assert.equal(legacyRequests,0);
    await page.unroute('**/data/master/latest.json');
    await page.waitForFunction(()=>document.getElementById('krxInventoryStatus').textContent.includes('RISE 1개'));
    assert.match(await page.locator('#krxInventoryProducts').textContent(),/123456 RISE independent fixture/);
    await page.unroute('**/data/quality/krx_rise_inventory.json');
    await page.route('**/data/master_collection_status.json',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({status:'FAILED',attempted_at:'2026-10-20T00:00:00Z',api_status:'FAILED',overview_status:'SUCCESS',overview_effective_date:'2026-10-19',overview_product_count:7})}));
    await page.route('**/data/operations/master.json',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({status:'FAILED',finished_at:'2099-01-01T00:00:00Z',failed_stage:'preflight'})}));
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('operationsRows').textContent.includes('수집 전 검증 실패'));
    assert.match(await page.locator('#masterAttempt').textContent(),/수집 전 검증 실패.*상품 목록 API 실패.*상품 검색 페이지 확인.*2026-10-19, 7개 · 종목별 검증 전/);
    await page.unroute('**/data/master_collection_status.json');
    await page.unroute('**/data/operations/master.json');
    await page.route('**/data/master/latest.json', route=>route.fulfill({contentType:'application/json',body:JSON.stringify({...master,products:[master.products[0],master.products[0]],instrument_count:2})}));
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('masterStatus').textContent.includes('종목 식별 정보 오류'));
    assert.equal(await page.locator('#products tr').count(),0);
    const intelligenceArchive=JSON.parse(fs.readFileSync(path.join(root,'intelligence/data/archive.json')));
    const latestIntelligence={...JSON.parse(fs.readFileSync(path.join(root,'intelligence/data/daily/2026-10-06.json'))),asof_date:intelligenceArchive.latest,full_report_path:'reports/'+intelligenceArchive.latest+'.html'};
    await page.route('**/intelligence/data/daily/'+intelligenceArchive.latest+'.json',r=>r.fulfill({contentType:'application/json',body:JSON.stringify(latestIntelligence)}));
    await page.goto(url+'/intelligence/index.html');
    await page.waitForFunction(()=>document.getElementById('regimeConf').textContent.includes('미제공'));
    assert.equal(await page.locator('#err').isVisible(),false);
    assert.match(await page.locator('#date').textContent(),/요약본/);
    assert.equal(await page.locator('#reportLink a').getAttribute('href'),latestIntelligence.full_report_path);
    assert.doesNotMatch(await page.locator('#gclriChart').innerHTML(),/NaN|undefined/);
    await page.selectOption('#dateSelect','2026-09-22');
    assert.match(await page.locator('#regimeConf').textContent(),/Confidence/);
    await page.click('#latestBtn');
    assert.match(await page.locator('#regimeConf').textContent(),/미제공/);
    const expanded={...latestIntelligence,full_report_path:null,report_status:'SUMMARY_ONLY_FULL_REPORT_PENDING',top_risk:'확인된 위험',top_rise_matches:[{name:'테스트 ETF',priority:'WATCH',angle:'연결 근거',counter:'반대 근거'}],framework_updates:[{name:'검증 항목',status:'RESEARCH_REQUIRED'}]};
    await page.route('**/intelligence/data/daily/'+intelligenceArchive.latest+'.json',r=>r.fulfill({contentType:'application/json',body:JSON.stringify(expanded)}));
    await page.reload();
    await page.waitForFunction(()=>document.getElementById('topRisk').textContent==='확인된 위험');
    assert.match(await page.locator('#riseCards').textContent(),/테스트 ETF/);
    assert.match(await page.locator('#frameworkTable').textContent(),/추가 연구 필요/);
    assert.equal(await page.locator('#reportLink a').count(),0);
    assert.match(await page.locator('#reportLink').textContent(),/게시 대기/);
    assert.equal(await page.locator('#archiveTable a[href="null"]').count(),0);
    assert.match(await page.locator('#regimeConf').textContent(),/미제공/);
    await page.goto(url+'/sectors.html?q=XLK');
    await page.waitForSelector('#sectorRows article');
    assert.equal(await page.locator('#sectorRows article').count(),1);
    assert.match(await page.locator('#sectorRows').textContent(),/XLK/);
    assert.equal(await page.locator('#sectorMatrix tr').count(),1);
    assert.equal(await page.locator('#sectorMatrix td').count(),3);
    await page.fill('#sectorSearch','NO_SUCH_SECTOR');
    assert.match(await page.locator('#sectorRows').textContent(),/검색 결과 없음/);
    await page.goto(url+'/etf.html?q=148020');
    assert.equal(await page.inputValue('#search'),'148020');
    assert.deepEqual(errors,[]);
    console.log('PASS: official count, search, category, empty state, mobile overflow, missing master, duplicate rejection, no legacy fallback');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>server.close());
