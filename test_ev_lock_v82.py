"""Regression tests: EV Intelligence tables lock at game start."""
import json
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import TestCase

import ev_intelligence_v76 as ev
import ev_lock_v82 as L

NOW = datetime(2026, 12, 17, 19, 0, tzinfo=timezone.utc)
START = '2026-12-18T00:00:00Z'
AFTER = datetime(2026, 12, 18, 0, 30, tzinfo=timezone.utc)
FRESH = '2026-12-17T18:45:00Z'
GAME = {'Game ID': 1, 'Away': 'NYR', 'Home': 'PHI', 'Start (UTC)': START, 'Status': 'FUT'}
GAME2 = {'Game ID': 2, 'Away': 'BOS', 'Home': 'TOR', 'Start (UTC)': '2026-12-18T02:00:00Z', 'Status': 'FUT'}


def paper(players=None, excluded=(), at=FRESH):
    return {'injury_filter': 'ok', 'injury_check': {'at': at, 'excluded': [list(x) for x in excluded]},
            'games': {'1': {'away': 'NYR', 'home': 'PHI', 'start': START, 'scanned_at': FRESH},
                      '2': {'away': 'BOS', 'home': 'TOR', 'start': GAME2['Start (UTC)'], 'scanned_at': FRESH}},
            'players': players or {'1': ['A', 'NYR', 'C', .30, .24, None, None, None],
                                   '2': ['B', 'PHI', 'D', .15, .12, None, None, None]}}


def row(pid, team, game, yes=400, book='B'):
    return {'pid': str(pid), 'player': str(pid), 'team': team, 'game': game,
            'ev_quotes': {book: {'yes': yes, 'no': None, 'updated': FRESH}}}


def market(yes1=400, yes2=900):
    return {'rows': [row(1, 'NYR', 'NYR @ PHI', yes1), row(2, 'PHI', 'NYR @ PHI', yes2),
                     row(3, 'BOS', 'BOS @ TOR', 500)]}


P3 = {'3': ['C', 'BOS', 'C', .25, .2, None, None, None]}


def names(card):
    return [(r['name'], r['odds'], round(r['ev'], 6)) for r in card['qualified'] + card['watch']]


class TestEVLock(TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.lock = Path(self.dir) / 'locks'
        L._MEM.clear()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        L._MEM.clear()

    def run_(self, games, mk, pp, now, **kw):
        return L.apply_locks(games, mk, pp, None, now, '2026-12-17', lock_dir=self.lock,
                             allow_saved=kw.get('allow_saved', False), **{k: v for k, v in kw.items() if k != 'allow_saved'})

    def test_pregame_tables_keep_updating(self):
        pp = paper(dict(paper()['players'], **P3))
        a = self.run_([GAME, GAME2], market(), pp, NOW)
        b = self.run_([GAME, GAME2], market(yes1=700), pp, NOW + timedelta(minutes=10))
        self.assertEqual(len(a), 2)
        self.assertNotEqual(names(a[0]), names(b[0]))
        self.assertFalse(any(c.get('locked') for c in b))

    def test_started_game_keeps_table_and_ignores_later_changes(self):
        pp = paper(dict(paper()['players'], **P3))
        pre = self.run_([GAME, GAME2], market(), pp, NOW)
        g1_pre = [c for c in pre if c['game'] == 'NYR @ PHI'][0]
        later_pp = paper(dict(pp['players'], **{'1': ['A', 'NYR', 'C', .10, .1, None, None, None]}),
                         excluded=[('b', 'PHI')])
        post = self.run_([dict(GAME, Status='LIVE'), GAME2], market(yes1=1500, yes2=200), later_pp, AFTER)
        g1 = [c for c in post if c['game'] == 'NYR @ PHI'][0]
        self.assertTrue(g1['locked'])
        self.assertEqual(g1['lock_source'], 'captured')
        self.assertEqual(names(g1), names(g1_pre))
        # the other game has not started and keeps updating
        g2 = [c for c in post if c['game'] == 'BOS @ TOR'][0]
        self.assertFalse(g2.get('locked'))
        # a later change to the not-yet-started game is reflected
        post2 = self.run_([dict(GAME, Status='FINAL'), GAME2], market(), pp, AFTER + timedelta(minutes=5))
        self.assertEqual(names([c for c in post2 if c['game'] == 'NYR @ PHI'][0]), names(g1_pre))

    def test_locked_table_survives_restart_when_stored_on_disk(self):
        pp = paper(dict(paper()['players'], **P3))
        pre = self.run_([GAME], market(), pp, NOW)
        self.run_([dict(GAME, Status='LIVE')], market(), pp, AFTER)
        L._MEM.clear()  # simulate a process restart; only the file remains
        again = self.run_([dict(GAME, Status='LIVE')], market(yes1=3000), paper(), AFTER + timedelta(hours=1))
        self.assertEqual(names(again[0]), names(pre[0]))
        self.assertTrue((self.lock / '2026-12-17.json').exists())

    def test_missing_capture_shows_unavailable_without_inventing_rows(self):
        pp = paper(dict(paper()['players'], **P3))
        post = self.run_([dict(GAME, Status='LIVE')], market(), pp, AFTER)
        self.assertEqual(len(post), 1)
        self.assertTrue(post[0]['lock_unavailable'])
        self.assertEqual(post[0]['qualified'], [])
        self.assertEqual(post[0]['watch'], [])
        html = ev.section_html(post)
        self.assertIn('unavailable', html)
        self.assertNotIn('NYR @ PHI</b>', '')  # sanity
        # stays unavailable even if a saved input appears later
        again = self.run_([dict(GAME, Status='LIVE')], market(), pp, AFTER + timedelta(minutes=20), allow_saved=False)
        self.assertTrue(again[0]['lock_unavailable'])

    def test_saved_pregame_inputs_are_used_when_no_capture_exists(self):
        repo = Path(self.dir) / 'repo'
        (repo / 'snapshots' / 'paper').mkdir(parents=True)
        env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
               'GIT_COMMITTER_EMAIL': 't@t', 'PATH': '/usr/bin:/bin'}
        def git(*a, when=None):
            e = dict(env)
            if when:
                e['GIT_AUTHOR_DATE'] = e['GIT_COMMITTER_DATE'] = when
            subprocess.run(['git', '-C', str(repo), *a], check=True, env=e, capture_output=True)
        git('init', '-q')
        pp = paper(dict(paper()['players'], **P3))
        pp['day'] = '2026-12-17'
        f = repo / 'snapshots' / 'paper' / '2026-12-17.json'
        f.write_text(json.dumps(pp))
        git('add', '.'); git('commit', '-qm', 'pre', when='2026-12-17T23:00:00+00:00')
        # a later commit after the start changes the inputs; it must be ignored
        changed = dict(pp); changed['players'] = dict(pp['players'], **{'1': ['A', 'NYR', 'C', .05, .1, None, None, None]})
        f.write_text(json.dumps(changed))
        git('commit', '-qam', 'post', when='2026-12-18T01:00:00+00:00')
        L._GIT.clear()
        post = L.apply_locks([dict(GAME, Status='LIVE')], {}, changed, None, AFTER, '2026-12-17',
                             lock_dir=self.lock, repo=repo, paper_dir=repo / 'snapshots' / 'paper')
        self.assertEqual(len(post), 1)
        self.assertEqual(post[0].get('lock_source'), 'saved')
        start = datetime.fromisoformat(START.replace('Z', '+00:00'))
        ref = ev.build_board([GAME], {}, pp, None, start - timedelta(seconds=1))
        self.assertEqual(names(post[0]), names(ref[0]))

    def test_no_saved_inputs_in_repo_means_unavailable(self):
        repo = Path(self.dir) / 'empty'
        repo.mkdir()
        L._GIT.clear()
        post = L.apply_locks([dict(GAME, Status='LIVE')], market(), paper(), None, AFTER, '2026-12-17',
                             lock_dir=self.lock, repo=repo, paper_dir=repo / 'snapshots' / 'paper')
        self.assertTrue(post[0]['lock_unavailable'])
