from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import base64
import json
import tempfile
from unittest import TestCase
from unittest.mock import patch
import zlib

import ev_calibration_v77 as cal
from ev_intelligence_v76 import HISTORICAL_FACTOR


def record(day, n=40, hits=8, *, verified=True, legacy=False):
    t = day.isoformat()
    scan = f'{t}T20:00:00Z'
    start = f'{t}T23:00:00Z'
    game = {'away':'A', 'home':'B','closed':True,'final':True,'start':start}
    if verified is not None:
        game['participation_verified'] = verified
    rows = {str(100+i): [f'P{i}','A','C',.2,.2,None,[0,.344,150,'DK',1,None,10,'f'],int(i<hits)]
            for i in range(n)}
    meta = {pid:{'DK':[150,None,f'{t}T19:50:00Z']} for pid in rows}
    return {'schema':1,'day':t,'games':{'g':game},'players':rows,'books':{'DK':'DraftKings'},
            'scans':[[scan,'api']], **({} if legacy else {'ev_prices':meta})}


def write(root, rec):
    p = Path(root)/f"{rec['day']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec))


class TestCalibration(TestCase):
    def setUp(self):
        self.today = date(2026,12,17)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)/'paper'
        self.report_path = Path(self.temp.name)/'out'/'latest.json'

    def seed(self, holdout_hits=8):
        for i in (22,21,20,19,18,17,6,5,4,3,2):
            day = self.today-timedelta(days=i)
            write(self.root,record(day, hits=holdout_hits if i<=7 else 8))
        # Current and >30-day files must never enter training or holdout.
        write(self.root,record(self.today,hits=40))
        write(self.root,record(self.today-timedelta(days=31),hits=40))

    def test_fixed_production_factor(self):
        self.assertEqual(cal.BASELINE_FACTOR,HISTORICAL_FACTOR)
        self.assertEqual(cal.BASELINE_FACTOR,.86)

    def test_time_split_candidate_never_uses_holdout_outcomes(self):
        self.seed()
        a=cal.build_report(self.today,self.root)
        p=a['profiles'][0]
        self.assertEqual((p['train']['n'],p['holdout']['n']),(240,200))
        self.assertEqual(a['source_slates'],11)
        self.assertEqual(p['status'],'supported_research_only')
        self.assertLess(p['candidate_metrics']['brier'],p['baseline_metrics']['brier'])
        self.assertIn('DraftKings',a['last_supported'])
        self.seed(holdout_hits=16)
        b=cal.build_report(self.today,self.root,a)
        q=b['profiles'][0]
        self.assertEqual(q['candidate_factor'],p['candidate_factor'])
        self.assertEqual(q['status'],'not_supported')
        self.assertEqual(b['last_supported'],a['last_supported'])

    def test_fresh_only_paired_void_or_unverified_excluded(self):
        day=self.today-timedelta(days=2)
        rec=record(day,n=8,hits=2)
        rec['ev_prices']['100']['DK'][1]=-200   # actual paired market, separate de-vig
        rec['ev_prices']['101']['DK'][2]=f'{day}T17:00:00Z'
        rec['ev_prices']['102']['DK'][2]=f'{day}T21:00:00Z'  # future of scan
        rec['players']['103'][7]='void'
        rec['players']['104'][7]=None
        rec['players']['105'][6][0]=9
        write(self.root,rec)
        report=cal.build_report(self.today,self.root)
        self.assertEqual(report['profiles'][0]['holdout']['n'],2)
        self.assertEqual(report['exclusions']['paired_quote'],1)
        self.assertEqual(report['exclusions']['stale_or_unverified'],2)
        self.assertEqual(report['exclusions']['void_player'],1)
        self.assertEqual(report['exclusions']['invalid_scan'],1)

    def test_legacy_one_book_only_and_participation_guard(self):
        day=self.today-timedelta(days=2)
        rec=record(day,n=5,hits=1,verified=None,legacy=True)
        # Exactly one void proves a dressed roster was checked in the old schema.
        rec['players']['100'][7]='void'
        rec['players']['101'][6][4]=2
        rec['players']['102'][6][6]=60
        write(self.root,rec)
        report=cal.build_report(self.today,self.root)
        self.assertEqual(report['profiles'][0]['holdout']['legacy_one_book'],2)
        self.assertEqual(report['exclusions']['legacy_multibook_unverified'],1)
        rec['games']['g']['participation_verified']=False
        write(self.root,rec)
        self.assertEqual(cal.build_report(self.today,self.root)['profiles'],[])

    def test_per_book_independent_cohorts(self):
        day=self.today-timedelta(days=2)
        rec=record(day,n=4,hits=1)
        rec['books']['FD']='FanDuel'
        for pid in ('100','101'):
            rec['ev_prices'][pid]['FD']=[200,None,f'{day}T19:59:00Z']
        write(self.root,rec)
        p=cal.build_report(self.today,self.root)['profiles']
        self.assertEqual([(a['book'],a['holdout']['n']) for a in p],[('DraftKings',4),('FanDuel',2)])
        self.assertTrue(all(a['candidate_factor'] is None for a in p))

    def test_compressed_metadata_and_size_limit(self):
        day=self.today-timedelta(days=2)
        rec=record(day,n=4,hits=1)
        rec['ev_prices_z1']=base64.b64encode(zlib.compress(json.dumps(rec.pop('ev_prices')).encode())).decode()
        write(self.root,rec)
        self.assertEqual(cal.build_report(self.today,self.root)['profiles'][0]['holdout']['exact_quotes'],4)
        rec['ev_prices_z1']=base64.b64encode(zlib.compress(b'x'*(cal.MAX_META_BYTES+1))).decode()
        write(self.root,rec)
        with self.assertRaises(ValueError):
            cal.build_report(self.today,self.root)

    def test_daily_guard_early_and_failure_keeps_previous_bytes(self):
        self.seed()
        early=datetime(2026,12,17,9,0,tzinfo=timezone.utc) # 4 AM ET
        now=datetime(2026,12,17,16,0,tzinfo=timezone.utc)
        self.assertEqual(cal.update(early,self.root,self.report_path),'before daily window')
        self.assertFalse(self.report_path.exists())
        self.assertEqual(cal.update(now,self.root,self.report_path),'supported_research_only')
        initial=self.report_path.read_bytes()
        self.assertLess(len(initial),cal.MAX_REPORT_BYTES)
        self.assertEqual(cal.update(now,self.root,self.report_path),'already evaluated today')
        self.assertEqual(initial,self.report_path.read_bytes())
        bad=self.root/'2026-12-17.json'
        bad.write_text('{broken')
        with self.assertRaises(ValueError):
            cal.update(now+timedelta(days=1),self.root,self.report_path)
        self.assertEqual(initial,self.report_path.read_bytes())

    def test_wait_for_settlement_then_exclude_pending(self):
        day=self.today-timedelta(days=1)
        rec=record(day,n=4,hits=1)
        rec['games']['g']['final']=False
        write(self.root,rec)
        self.assertEqual(cal.update(datetime(2026,12,17,12,tzinfo=timezone.utc),self.root,self.report_path),'waiting for prior slate settlement')
        self.assertEqual(cal.update(datetime(2026,12,17,16,tzinfo=timezone.utc),self.root,self.report_path),'insufficient_data')
        self.assertEqual(cal.read_report(self.report_path)['profiles'],[])

    def test_no_network_and_no_workflow_interval_change(self):
        # Pure worker code never imports the live odds adapter or requests.
        self.seed()
        with patch('socket.socket',side_effect=AssertionError('network forbidden')):
            result=cal.update(datetime(2026,12,17,16,tzinfo=timezone.utc),self.root,self.report_path)
        self.assertEqual(result,'supported_research_only')
        src=(Path(__file__).parent/'.github/workflows/precompute.yml').read_text()
        self.assertIn('timeout 30s python ev_calibration_v77.py update',src)
        self.assertIn('cron: "*/30 * * * *"',src)
