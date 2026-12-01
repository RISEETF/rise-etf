import datetime as dt
import importlib.util
import json
import tempfile
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "collect_krx_etf.py"
sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("collect_krx_etf", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class KrxEtfTest(unittest.TestCase):
    def test_success_receipt_reports_observation_lag_without_claiming_freshness(self):
        with tempfile.TemporaryDirectory() as d:
            status=Path(d)/'status.json'
            receipt={'asof':'2026-11-09','observation_date':'2026-11-05',
                     'retrieved_at':'2026-11-09T00:00:00Z','raw_sha256':'hash'}
            with patch.object(sys,'argv',['collect','--status',str(status)]), \
                 patch.object(MODULE,'collect',return_value=receipt), \
                 patch.object(MODULE,'refresh_notice_report'):
                self.assertEqual(MODULE.main(),0)
            result=json.loads(status.read_text())
            self.assertEqual(result['status'],'SUCCESS')
            self.assertEqual(result['lag_calendar_days'],4)
            self.assertEqual(result['observation_date'],'2026-11-05')

    def test_date_regression_is_rejected_before_database_mutation(self):
        snapshot = MODULE.parse_snapshot(json.dumps(self.fixture()).encode(), dt.date(2026,9,18))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); report=root/'report.json'; master=root/'master.json'
            report.write_text('{"observed_on":"2026-09-23"}')
            master.write_text('{}')
            args=SimpleNamespace(db=str(root/'db.sqlite'),output=str(root/'raw'),asof='2026-09-24',
                                 master=str(master),reconciliation=str(report))
            with patch.dict(MODULE.os.environ,{'KRX_AUTH_KEY':'test'}), \
                 patch.object(MODULE,'fetch_latest',return_value=(b'{}',{'snapshot':snapshot})), \
                 patch.object(MODULE,'validate_completeness',return_value={}), \
                 patch.object(MODULE,'reconcile',return_value={'observed_on':'2026-09-18'}), \
                 patch.object(MODULE,'accumulate') as accumulate:
                with self.assertRaisesRegex(ValueError,'KRX_PUBLIC_REPORT_DATE_REGRESSION') as raised:
                    MODULE.collect(args)
            accumulate.assert_not_called()
            self.assertFalse(Path(args.db).exists())
            self.assertEqual(json.loads(report.read_text()),{'observed_on':'2026-09-23'})
            self.assertEqual(raised.exception.date_evidence,{
                'rejected_observed_on':'2026-09-18','retained_observed_on':'2026-09-23'})

    def test_coverage_failure_records_all_fields_without_mutation(self):
        records = [{'ticker':str(i), 'close':1, 'nav':None, 'volume':1,
                    'listed_shares':None} for i in range(500)]
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db.sqlite'
            with self.assertRaisesRegex(ValueError,'KRX_FIELD_COVERAGE_LOW') as raised:
                MODULE.validate_completeness(path,{'page_date':'2026-10-26','records':records},dt.date(2026,10,27))
            quality=raised.exception.quality_evidence
            self.assertEqual(quality['failed_fields'],['nav','listed_shares'])
            self.assertEqual(quality['field_coverage']['close'],1)
            self.assertEqual(quality['field_coverage']['nav'],0)
            self.assertFalse(path.exists())

    def test_weekend_placeholder_is_not_requested(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return b'{}'
        requested = []
        def respond(request, **kwargs):
            day = MODULE.urllib.parse.parse_qs(
                MODULE.urllib.parse.urlparse(request.full_url).query)['basDd'][0]
            requested.append(day)
            if day == '20261130':
                raise ValueError('KRX_ROWS_MISSING')
            return Response()
        with patch.object(MODULE.urllib.request, 'urlopen', side_effect=respond), \
             patch.object(MODULE, 'parse_snapshot', return_value={
                 'page_date': '2026-11-27', 'records': []}):
            _, result = MODULE.fetch_latest('test-key', dt.date(2026, 11, 30))
        self.assertEqual(requested, ['20261130', '20261127'])
        self.assertEqual(result['requested_date'], '2026-11-27')

    def fixture(self):
        return {"OutBlock_1": [
            {"BAS_DD": "20260918", "ISU_SRT_CD": "123456", "ISU_NM": "TEST ETF",
             "TDD_CLSPRC": "10,000", "NAV": "9,990.25", "ACC_TRDVOL": "100",
             "ACC_TRDVAL": "1,000,000", "MKTCAP": "10,000,000",
             "INVSTASST_NETASST_TOTAMT": "9,990,000", "LIST_SHRS": "1,000"},
            {"BAS_DD": "20260918", "ISU_SRT_CD": "654321", "ISU_NM": "SECOND ETF",
             "TDD_CLSPRC": "20,000", "NAV": "20,010", "ACC_TRDVOL": "200",
             "ACC_TRDVAL": "4,000,000", "MKTCAP": "20,000,000",
             "INVSTASST_NETASST_TOTAMT": "20,010,000", "LIST_SHRS": "1,000"},
        ]}

    def test_parse_and_accumulate_idempotently(self):
        raw = json.dumps(self.fixture()).encode()
        snapshot = MODULE.parse_snapshot(raw, dt.date(2026, 9, 18))
        self.assertEqual(snapshot["records"][0]["close"], 10000)
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "krx.sqlite"
            first = MODULE.accumulate(db, snapshot, "hash-a", "2026-09-18T10:00:00+00:00")
            second = MODULE.accumulate(db, snapshot, "hash-b", "2026-09-18T11:00:00+00:00")
            self.assertEqual(first["new"], 14)
            self.assertEqual(second["unchanged"], 14)
            self.assertEqual(second["total"], 14)

    def test_reject_future_and_duplicate(self):
        raw = json.dumps(self.fixture()).encode()
        with self.assertRaisesRegex(ValueError, "FUTURE"):
            MODULE.parse_snapshot(raw, dt.date(2026, 9, 17))
        duplicate = self.fixture()
        duplicate["OutBlock_1"][1]["ISU_SRT_CD"] = "123456"
        with self.assertRaisesRegex(ValueError, "DUPLICATE"):
            MODULE.parse_snapshot(json.dumps(duplicate).encode(), dt.date(2026, 9, 18))

    def test_reject_nonfinite_numbers(self):
        self.assertEqual(MODULE.number(0, 'VOLUME'), 0)
        self.assertIsNone(MODULE.number(None, 'VOLUME'))
        for value in ['NaN', 'Infinity', '-Infinity']:
            with self.assertRaisesRegex(ValueError, 'NONFINITE'):
                MODULE.number(value, 'NAV')

    def test_failed_attempt_preserves_public_comparison(self):
        with tempfile.TemporaryDirectory() as d:
            report=Path(d)/'report.json';report.write_text('{"previous":"good"}')
            status=Path(d)/'status.json'
            with patch.object(sys,'argv',['collect','--reconciliation',str(report),'--status',str(status)]), \
                 patch.object(MODULE,'collect',side_effect=ValueError('secret must not be published')):
                self.assertEqual(MODULE.main(),1)
            self.assertEqual(json.loads(report.read_text()),{'previous':'good'})
            self.assertNotIn('secret',status.read_text())
            self.assertEqual(json.loads(status.read_text())['status'],'FAILED')

    def test_requested_date_mismatch_never_accepted(self):
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self):return b'{}'
        # Always return a wrong (but otherwise valid) snapshot date.
        with patch.object(MODULE.urllib.request,'urlopen',return_value=Response()), \
             patch.object(MODULE,'parse_snapshot',return_value={'page_date':'2026-09-01','records':[]}):
            with self.assertRaisesRegex(RuntimeError,'REQUESTED_DATE_MISMATCH'):
                MODULE.fetch_latest('test-key',dt.date(2026,9,23))

    def test_krx_failure_does_not_block_kind_refresh_or_replace_exchange_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            report=Path(d)/'report.json';status=Path(d)/'status.json'
            original={'status':'KRX_DAILY_IDENTITY_COMPARISON','observed_on':'2026-09-23','raw_sha256':'old','rows':[]}
            report.write_text(json.dumps(original))
            with patch.object(sys,'argv',['collect','--reconciliation',str(report),'--status',str(status)]), \
                 patch.object(MODULE,'collect',side_effect=ValueError('KRX_FIELD_COVERAGE_LOW:nav:0.1')), \
                 patch.object(MODULE,'refresh_kind_notices',return_value={'status':'SUCCESS','events':[]}) as refresh:
                self.assertEqual(MODULE.main(),1)
            updated=json.loads(report.read_text())
            self.assertEqual(updated['observed_on'],original['observed_on'])
            self.assertEqual(updated['raw_sha256'],'old')
            self.assertEqual(updated['lifecycle_notices']['status'],'SUCCESS')
            self.assertEqual(json.loads(status.read_text())['reason'],'KRX_FIELD_COVERAGE_LOW')
            refresh.assert_called_once()

    def test_public_error_reason_excludes_arbitrary_details(self):
        self.assertEqual(MODULE.safe_reason(ValueError('secret token')),'ValueError')
        self.assertEqual(MODULE.safe_reason(ValueError('KRX_UNIVERSE_TOO_SMALL:123')),'KRX_UNIVERSE_TOO_SMALL')

    def test_completeness_rejects_partial_and_stale_snapshots(self):
        snapshot = MODULE.parse_snapshot(json.dumps(self.fixture()).encode(), dt.date(2026, 9, 18))
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "krx.sqlite"
            with self.assertRaisesRegex(ValueError, "UNIVERSE_TOO_SMALL"):
                MODULE.validate_completeness(db, snapshot, dt.date(2026, 9, 18))
            expanded = {"page_date": "2026-09-01", "records": snapshot["records"] * 250}
            with self.assertRaisesRegex(ValueError, "STALE"):
                MODULE.validate_completeness(db, expanded, dt.date(2026, 9, 18))

    def test_completeness_rejects_low_coverage_and_universe_collapse(self):
        base = self.fixture()["OutBlock_1"][0]
        rows = []
        for number in range(100000, 100600):
            row = dict(base)
            row["ISU_SRT_CD"] = str(number)
            rows.append(row)
        snapshot = MODULE.parse_snapshot(json.dumps({"OutBlock_1": rows}).encode(), dt.date(2026, 9, 18))
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "krx.sqlite"
            quality = MODULE.validate_completeness(db, snapshot, dt.date(2026, 9, 18))
            self.assertEqual(quality["lag_calendar_days"], 0)
            MODULE.accumulate(db, snapshot, "hash-a", "2026-09-18T10:00:00+00:00")
            collapsed = {"page_date": "2026-09-19", "records": snapshot["records"][:500]}
            with self.assertRaisesRegex(ValueError, "UNIVERSE_COLLAPSE"):
                MODULE.validate_completeness(db, collapsed, dt.date(2026, 9, 19))
            for item in snapshot["records"][:40]:
                item["nav"] = None
            with self.assertRaisesRegex(ValueError, "FIELD_COVERAGE_LOW"):
                MODULE.validate_completeness(Path(temp) / "empty.sqlite", snapshot, dt.date(2026, 9, 18))


if __name__ == "__main__":
    unittest.main()
