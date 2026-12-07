import datetime as dt,unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from collect_rates_bridge import combine,parse,SERIES

class TestRates(unittest.TestCase):
    def fixture(self,dates):
        return {s:('observation_date,'+s+'\n'+'\n'.join(d+','+v for d,v in dates)+'\n').encode() for s in SERIES}
    def test_same_dates_only(self):
        a=self.fixture([('2026-12-03','4.2'),('2026-12-04','4.3'),('2026-12-08','4.4')]);a['DGS30']+=b'2026-12-05,4.7\n';r=combine(a,dt.date(2026,12,7));self.assertEqual(len(r),2);self.assertEqual(r[-1]['observation_date'],'2026-12-04')
    def test_missing_not_filled(self):
        a=self.fixture([('2026-12-01','4.2'),('2026-12-02','4.3'),('2026-12-04','4.4')]);a['DGS30']=b'observation_date,DGS30\n2026-12-01,4.2\n2026-12-02,4.3\n2026-12-04,.\n';self.assertEqual(combine(a,dt.date(2026,12,7))[-1]['observation_date'],'2026-12-02')
    def test_stale_rejected(self):
        with self.assertRaisesRegex(ValueError,'STALE'):combine(self.fixture([('2026-11-01','4'),('2026-11-02','4')]),dt.date(2026,12,7))
    def test_conflicting_date_rejected(self):
        with self.assertRaisesRegex(ValueError,'CONFLICTING'):parse(b'DATE,DGS2\n2026-12-04,4\n2026-12-04,5\n','DGS2',dt.date(2026,12,7))

if __name__=='__main__':unittest.main()
