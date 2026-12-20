"""V8.3: Tim Stützle spelling consolidation + the shared player_names canonical normalizer."""
import json
import subprocess
from pathlib import Path

import pandas as pd
import pytest

import player_names as pn
import odds_scorers_v59 as oddsc
import storylines_v58 as slx
import scorers_tonight_v58 as sctn
import edgelab_prices_v60 as elp
import books_picks_v59 as bp
import injury_filter as injf

ROOT = Path(__file__).resolve().parent
OFFICIAL = 'Tim Stützle'
VARIANTS = ['Tim Stutzle', 'Tim Stützle', 'Stutzle, Tim', 'Stützle, Tim (OTT)', '  TIM  STUTZLE ',
            'Tim Stuetzle', 'Tim Stutzel', 'Tim Stetson', 'Stetson, Tim #18']
OTHERS = ['René Bourque', 'Nils Höglander', 'Juraj Slafkovský', 'Eeli Tolvanen', 'J.T. Miller',
          'Mitchell Marner', 'Jake Trouba', 'Brandt Clark', 'Elias Pettersson', 'Connor McDavid',
          'Alex Ovechkin', 'Tim Stetsonson', 'Stetson Bennett']


@pytest.mark.parametrize('v', VARIANTS)
def test_variants_share_one_match_key(v):
    assert pn.match_key(v) == 'tim stutzle'
    assert oddsc.norm_name(v) == 'tim stutzle'
    if ',' not in v and '#' not in v:   # these normalizers never flipped 'Last, First' (unchanged behaviour)
        assert slx.norm(v) == 'tim stutzle'
        assert sctn.norm(v) == 'tim stutzle'
        assert elp.name_key(v) == 'tim stutzle'


@pytest.mark.parametrize('v', VARIANTS)
def test_variants_display_as_official_spelling(v):
    assert pn.canonical_display(v) == OFFICIAL
    assert pn.display_spelling(v) == OFFICIAL
    assert oddsc.book_player_name(v) == OFFICIAL
    assert oddsc.display_name(v) == OFFICIAL


def test_official_spelling_matches_nhl_player_id():
    assert pn.canonical_for_id(8482116) == OFFICIAL
    assert pn.canonical_for_id('8482116', 'Tim Stutzle') == OFFICIAL
    assert pn.canonical_for_id(None, 'Tim Stutzle') == OFFICIAL
    assert pn.canonical_for_id(8478402, 'Connor McDavid') == 'Connor McDavid'


AGG_OTHERS = ['René Bourque', 'Nils Höglander', 'J.T. Miller', 'Mitchell Marner', 'Connor McDavid', 'Alex Ovechkin',
              'Tim Stetsonson']


def test_odds_aggregate_and_props_merge_variants_under_official_name():
    quotes = [{'player': v, 'team': 'OTT', 'game': 'CHI @ OTT', 'book': b, 'american': 150 + i, 'updated': ''}
              for i, (v, b) in enumerate(zip(VARIANTS, ['FanDuel', 'DraftKings', 'BetMGM', 'BetRivers', 'Caesars',
                                                        'ESPN BET', 'Fanatics', 'Hard Rock', 'Pinnacle']))]
    quotes += [{'player': n, 'team': 'XXX', 'game': 'CHI @ OTT', 'book': 'FanDuel', 'american': 300, 'updated': ''}
               for n in AGG_OTHERS]
    rows = oddsc.aggregate(quotes)
    by = {r['player']: r for r in rows}
    assert OFFICIAL in by and 'Tim Stutzle' not in by
    assert by[OFFICIAL]['n_books'] == len(VARIANTS)
    for n in AGG_OTHERS:
        assert n in by, n


def test_injury_filter_matches_every_variant():
    idx = injf.from_pairs([('Tim Stutzle', 'OTT')])
    for v in VARIANTS:
        assert idx.is_injured(v, 'OTT'), v
    idx2 = injf.from_pairs([('Tim Stetson', 'OTT')])
    assert idx2.is_injured(OFFICIAL, 'OTT')
    assert not idx.is_injured('Brady Tkachuk', 'OTT')


def test_frozen_books_snapshot_displays_official_spelling_without_touching_file():
    checked = 0
    for path in sorted((ROOT / 'snapshots' / 'accuracy_books').glob('*.json')):
        raw = path.read_bytes()
        rec = json.loads(raw)
        if not any(isinstance(t, list) and len(t) > 1 and t[1] == 'Tim Stutzle' for t in rec.get('top') or []):
            continue
        assert bp.verify(rec) is True
        names = [r['name'] for r in bp.tonight_rows(rec['day'], rec)['rows']]
        assert 'Tim Stutzle' not in names
        assert OFFICIAL in names
        assert path.read_bytes() == raw          # hash-verified record untouched on disk
        assert bp.verify(json.loads(path.read_bytes())) is True
        checked += 1
    assert checked >= 1


def test_other_player_names_are_not_respelled():
    for n in OTHERS:
        assert pn.display_spelling(n) == n, n
        assert oddsc.book_player_name(n) == n or n == 'Elias Pettersson', n
    for n in ['René Bourque', 'Nils Höglander', 'Juraj Slafkovský', 'J.T. Miller', 'Mitchell Marner', 'Connor McDavid']:
        assert pn.canonical_display(n) == n, n
        assert oddsc.display_name(n) == n, n


def test_suffixes_and_last_first_fallback():
    assert pn.canonical_display('Horvat, Bo (NYI)') == 'Bo Horvat'
    assert pn.canonical_display('  Connor   McDavid #97 ') == 'Connor McDavid'
    assert pn.match_key('Miller, J. T.') == pn.match_key('JT Miller') == 'jt miller'
    assert pn.canonical_display('Smith, Jr.') == 'Smith, Jr.'
    assert pn.canonical_display(None) == ''
    assert pn.match_key(None) == ''


def test_lookup_table_keeps_existing_aliases():
    assert pn.match_key('Jake Trouba') == 'jacob trouba'
    assert pn.match_key('Brandt Clark') == 'brandt clarke'
    assert oddsc._NAME_VARIANTS is pn.NAME_VARIANTS
    assert oddsc._CANONICAL_NAMES is pn.CANONICAL_NAMES
    assert oddsc.display_name('Jake Trouba') == 'Jacob Trouba'


def test_caches_are_bounded():
    for info in pn.cache_info().values():
        assert info.maxsize is not None and info.maxsize <= 16384
    assert oddsc._norm_name_str.cache_info().maxsize <= 16384


def test_no_ascii_spelling_in_non_snapshot_sources_outside_variant_inputs():
    """Code / docs must not hardcode 'Tim Stutzle' as a display value; tests may use it as a source-feed input."""
    files = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True).stdout.split()
    bad = []
    for f in files:
        if f.startswith(('snapshots/', 'test', 'backtests/', 'player_names.py')) or f == Path(__file__).name or '/test' in f or f.startswith('test_fixtures'):
            continue
        p = ROOT / f
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        if 'stetson' in text.lower():
            bad.append((f, 'stetson'))
        for line in text.splitlines():
            if 'Stutzle' in line and not line.lstrip().startswith('#') and 'Stützle / Tim Stutzle' not in line:
                bad.append((f, line.strip()))
    assert not bad, bad
