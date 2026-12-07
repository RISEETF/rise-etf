import json, unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from collect_gclri_market import parse_series, collect
from datetime import datetime, timezone

class TestGCLRICollector(unittest.TestCase):
    def test_parse_fred_csv(self):
        txt="DATE,DGS10\n2026-09-24,5.10\n2026-09-25,.\n2026-09-26,5.20\n"
        rows=parse_series(txt,"DGS10")
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[-1]["date"],"2026-09-26")
        self.assertAlmostEqual(rows[-1]["value"],5.20)

    def test_registry_has_unique_ids(self):
        p=Path(__file__).resolve().parents[1]/"data/gclri/series_registry.json"
        d=json.loads(p.read_text(encoding="utf-8"))
        ids=[x["id"] for x in d["series"]]
        self.assertEqual(len(ids),len(set(ids)))
        self.assertIn("SOFR",ids)
        self.assertIn("BAMLH0A0HYM2",ids)

    def test_partial_failure_retains_observations_and_marks_stale(self):
        registry={'series':[{'id':'A'},{'id':'B'}]}
        old={'series':{'A':[{'date':'2026-12-01','value':1}], 'B':[{'date':'2026-12-02','value':2}]}}
        def fetch(sid):
            if sid=='B': raise TimeoutError('fixture')
            return 'DATE,A\n2026-12-02,3\n'
        p,h=collect(registry,old,{},fetcher=fetch,now=datetime(2026,12,7,tzinfo=timezone.utc),pause=lambda _:None)
        self.assertEqual(p['status'],'PARTIAL')
        self.assertEqual(h['series']['B'],old['series']['B'])
        self.assertEqual(p['series']['B']['data_state'],'STALE')
        self.assertEqual(len(h['series']['A']),2)
    def test_regressed_capture_preserves_latest(self):
        old={'series':{'A':[{'date':'2026-12-04','value':2}]}}
        p,h=collect({'series':[{'id':'A'}]},old,{},fetcher=lambda _:'DATE,A\n2026-12-03,1\n',now=datetime(2026,12,7,tzinfo=timezone.utc),pause=lambda _:None)
        self.assertEqual(p['status'],'FAILED')
        self.assertEqual(h,{'schema_version':'0.6',**old})
        self.assertEqual(p['series']['A']['observation_date'],'2026-12-04')
    def test_retry_recovers_and_deduplicates(self):
        attempts=[]
        def fetch(_):
            attempts.append(1)
            if len(attempts)<2:raise TimeoutError('fixture')
            return 'DATE,A\n2026-12-04,1\n2026-12-04,1\n'
        p,h=collect({'series':[{'id':'A'}]},{},{},fetcher=fetch,now=datetime(2026,12,7,tzinfo=timezone.utc),pause=lambda _:None)
        self.assertEqual(p['status'],'SUCCESS')
        self.assertEqual(len(attempts),2)
        self.assertEqual(len(h['series']['A']),1)
    def test_conflicting_duplicate_rejected(self):
        with self.assertRaises(ValueError):parse_series('DATE,A\n2026-12-04,1\n2026-12-04,2\n','A')
if __name__=="__main__": unittest.main()
