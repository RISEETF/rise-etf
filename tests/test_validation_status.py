import unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from build_validation_status import history_audit

def run(day, observed, value, state='WATCH', direction='UP', quality='CURRENT', confidence='HIGH', source=None):
    timestamp=day+'T12:00:00+00:00'
    return {'built_at_utc':timestamp,'source_gclri_built_at_utc':source or timestamp,'signals':[{'signal_id':'A','strongest_series':'X','signal_state':state,'direction':direction,'confidence':confidence,'details':[{'series_id':'X','observation_date':observed,'latest_value':value,'data_state':quality}]}]}

class AuditTests(unittest.TestCase):
    def test_duplicate_and_future_outcomes(self):
        rows=[run('2026-01-02','2026-01-01',10),run('2026-01-03','2026-01-01',99,source='2026-01-02T12:00:00+00:00'),run('2026-01-10','2026-01-09',11,'NORMAL')]
        audit=history_audit(rows);s=audit['by_signal']['A']
        self.assertEqual(audit['unique_source_runs'],2)
        self.assertEqual(s['duplicate_observations'],1)
        self.assertEqual(s['groups']['WATCH']['aligned'],1)
        self.assertEqual(s['groups']['NORMAL']['pending_or_missing'],1)
    def test_stale_and_future_unavailable(self):
        rows=[run('2026-01-02','2026-01-01',10,quality='STALE'),run('2026-01-03','2026-01-04',12),run('2026-01-04','2026-01-03',10,confidence='LOW')]
        a=history_audit(rows)['by_signal']['A'];self.assertEqual(a['eligible'],0);self.assertEqual(a['stale_or_invalid'],3)
    def test_source_after_decision(self):
        with self.assertRaises(ValueError):history_audit([run('2026-01-02','2026-01-01',10,source='2026-01-03T12:00:00+00:00')])
    def test_decision_date_not_observation_date_controls_target(self):
        rows=[run('2026-01-05','2026-01-01',10),run('2026-01-09','2026-01-09',12,'NORMAL')]
        self.assertEqual(history_audit(rows)['by_signal']['A']['groups']['WATCH']['pending_or_missing'],1)

if __name__=='__main__':unittest.main()
