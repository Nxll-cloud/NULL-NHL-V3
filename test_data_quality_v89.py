import unittest
from datetime import date,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from data_quality_v89 import quarantine_anytime_quotes
from model_quality_research_v89 import report, settled_rows, fit, loss

def book(name, price, player='Lucas Mercuri', market='player_goal_scorer_anytime', pid=None):
    return {'key':name,'markets':[{'key':market,'outcomes':[{'description':player,'price':price,'player_id':pid}]}]}

class DataQuality(unittest.TestCase):
    def test_quarantine_only_contradicted_novig(self):
        books=[book('novig',-3233),book('fanduel',500),book('draftkings',350)]
        self.assertEqual(quarantine_anytime_quotes(books),1)
        self.assertEqual(books[0]['markets'][0]['outcomes'],[])
        self.assertEqual(books[1]['markets'][0]['outcomes'][0]['price'],500)
    def test_no_guesses_or_cross_market(self):
        for books in ([book('novig',-3233),book('fanduel',500)],
                      [book('novig',-200),book('fanduel',500),book('draftkings',350)],
                      [book('novig',-3233,market='player_goal_scorer_first'),book('fanduel',500),book('draftkings',350)],
                      [book('novig',-3233,pid=1),book('fanduel',500,pid=2),book('draftkings',350,pid=2)]):
            self.assertEqual(quarantine_anytime_quotes(books),0)
    def test_puck_drop_frozen_is_not_settled(self):
        self.assertEqual(settled_rows({'final':True,'results':None,'summary':None},None),([],[]))
    def test_calibration_offset_improves_training(self):
        rows=[(.4,int(i<20)) for i in range(100)]
        self.assertLess(loss(rows,fit(rows))['brier'],loss(rows)['brier'])
    def test_no_data_means_no_candidate(self):
        with TemporaryDirectory() as d:
            r=report('2026-12-22',Path(d));self.assertEqual(r['status'],'insufficient_data');self.assertIsNone(r['candidate'])
    def test_separate_chronological_holdout_and_numbers(self):
        with TemporaryDirectory() as d:
            root=Path(d); (root/'accuracy').mkdir(); (root/'gematria').mkdir()
            as_of=date(2026,12,22)
            for ago in range(1,22):
                day=(as_of-timedelta(days=ago)).isoformat()
                players=[[i,'X','TBL',.4,i] for i in range(1,51)]
                acc={'day':day,'final':True,'summary':{'scored':True},'frozen_at':day+'T10:00:00Z','first_start':day+'T20:00:00Z','games':['1'],'results':{'n_games':1,'scorers':[[i] for i in range(1,11)]},'players':players}
                gem={'day':day,'players_cols':['pid','team','eng_total','rev_total'],'players':[[i,'TBL',8,18] for i in range(1,51)],'matched':[{'pid':i,'team':'TBL','match':{'date':['ordinal_root']}} for i in range(1,26)]}
                (root/'accuracy'/f'{day}.json').write_text(json.dumps(acc));(root/'gematria'/f'{day}.json').write_text(json.dumps(gem))
            r=report(str(as_of),root)
            self.assertEqual(r['training_n'],700);self.assertEqual(r['holdout_n'],350)
            self.assertEqual(r['status'],'improved_holdout')
            self.assertFalse(set(r['training_days'])&set(r['holdout_days']))
            self.assertEqual(r['numbers_holdout']['any_match']['n'],175)
            self.assertEqual(r['numbers_holdout']['no_match']['n'],175)
            self.assertEqual(r['mode'],'research_only')
if __name__=='__main__': unittest.main()
