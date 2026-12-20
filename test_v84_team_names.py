"""V8.4: shared team_names canonical normalizer + site-wide wiring (cities, abbreviations, ESPN / book codes, ASR mishears)."""
import json
import math
import re
from pathlib import Path

import pytest

import team_names as tn

ROOT = Path(__file__).resolve().parent

ALL = ['ANA', 'BOS', 'BUF', 'CAR', 'CBJ', 'CGY', 'CHI', 'COL', 'DAL', 'DET', 'EDM', 'FLA', 'LAK', 'MIN', 'MTL', 'NJD', 'NSH',
       'NYI', 'NYR', 'OTT', 'PHI', 'PIT', 'SEA', 'SJS', 'STL', 'TBL', 'TOR', 'UTA', 'VAN', 'VGK', 'WPG', 'WSH']

DISPLAY = {'ANA': 'Anaheim Ducks', 'BOS': 'Boston Bruins', 'BUF': 'Buffalo Sabres', 'CAR': 'Carolina Hurricanes',
           'CBJ': 'Columbus Blue Jackets', 'CGY': 'Calgary Flames', 'CHI': 'Chicago Blackhawks', 'COL': 'Colorado Avalanche',
           'DAL': 'Dallas Stars', 'DET': 'Detroit Red Wings', 'EDM': 'Edmonton Oilers', 'FLA': 'Florida Panthers',
           'LAK': 'Los Angeles Kings', 'MIN': 'Minnesota Wild', 'MTL': 'Montreal Canadiens', 'NJD': 'New Jersey Devils',
           'NSH': 'Nashville Predators', 'NYI': 'New York Islanders', 'NYR': 'New York Rangers', 'OTT': 'Ottawa Senators',
           'PHI': 'Philadelphia Flyers', 'PIT': 'Pittsburgh Penguins', 'SEA': 'Seattle Kraken', 'SJS': 'San Jose Sharks',
           'STL': 'St Louis Blues', 'TBL': 'Tampa Bay Lightning', 'TOR': 'Toronto Maple Leafs', 'UTA': 'Utah Mammoth',
           'VAN': 'Vancouver Canucks', 'VGK': 'Vegas Golden Knights', 'WPG': 'Winnipeg Jets', 'WSH': 'Washington Capitals'}

# ESPN / sportsbook / older-table abbreviations -> canonical NHL code
ABBR_VARIANTS = {'LA': 'LAK', 'L.A.': 'LAK', 'SJ': 'SJS', 'S.J.': 'SJS', 'NJ': 'NJD', 'N.J.': 'NJD', 'TB': 'TBL', 'T.B.': 'TBL',
                 'WAS': 'WSH', 'MON': 'MTL', 'VEG': 'VGK', 'LV': 'VGK', 'CLS': 'CBJ', 'CLB': 'CBJ', 'UTAH': 'UTA', 'UTH': 'UTA',
                 'PHX': 'UTA', 'ARI': 'UTA', 'NAS': 'NSH', 'CAL': 'CGY', 'WIN': 'WPG', 'lak': 'LAK', ' mtl ': 'MTL'}

CITY_VARIANTS = {'Montréal': 'MTL', 'Montreal': 'MTL', 'MONTREAL': 'MTL', 'St. Louis': 'STL', 'St Louis': 'STL', 'Saint Louis': 'STL',
                 'St.Louis': 'STL', 'Los Angeles': 'LAK', 'Tampa Bay': 'TBL', 'Tampa': 'TBL', 'Las Vegas': 'VGK', 'Vegas': 'VGK',
                 'New Jersey': 'NJD', 'San Jose': 'SJS', 'Utah': 'UTA', 'Washington': 'WSH', 'Florida': 'FLA'}

NAME_VARIANTS = {'Montréal Canadiens': 'MTL', 'Montreal Canadiens': 'MTL', 'St. Louis Blues': 'STL', 'Saint Louis Blues': 'STL',
                 'NY Rangers': 'NYR', 'New York Rangers': 'NYR', 'N.Y. Rangers': 'NYR', 'NY Islanders': 'NYI',
                 'New York Islanders': 'NYI', 'Utah Hockey Club': 'UTA', 'Utah Mammoth': 'UTA', 'Utah HC': 'UTA',
                 'Arizona Coyotes': 'UTA', 'LA Kings': 'LAK', 'TB Lightning': 'TBL', 'Vegas Golden Knights': 'VGK',
                 'Las Vegas Golden Knights': 'VGK', 'NJ Devils': 'NJD', 'SJ Sharks': 'SJS', 'Washington Capitals': 'WSH',
                 'Columbus Blue Jackets': 'CBJ', 'Toronto Maple Leafs': 'TOR'}

# voice-dictation / misspelled forms
MISHEARS = {'Saint Louis': 'STL', 'Vegas Golden Night': 'VGK', 'Vegas Golden Nights': 'VGK', 'Montreal Canadians': 'MTL',
            'Edmonton Oiler': 'EDM', 'Winnipeg Jet': 'WPG', 'Seattle Cracken': 'SEA', 'Carolina Hurricane': 'CAR',
            'Columbus Blue Jacket': 'CBJ', 'Ottawa Senator': 'OTT', 'Tampa Bay Lightening': 'TBL', 'Florida Panther': 'FLA',
            'Toronto Maple Leaf': 'TOR', 'Nashville Predator': 'NSH', 'Detroit Red Wing': 'DET', 'Pittsburgh Penguin': 'PIT',
            'Boston Bruin': 'BOS', 'Calgary Flame': 'CGY', 'Vancouver Canuck': 'VAN', 'Dallas Star': 'DAL',
            'Washington Capital': 'WSH', 'Philadelphia Flyer': 'PHI', 'Buffalo Saber': 'BUF', 'Anaheim Duck': 'ANA',
            'New Jersey Devil': 'NJD', 'San Jose Shark': 'SJS', 'Los Angeles King': 'LAK', 'Utah Mammoths': 'UTA',
            'Colorado Avalanch': 'COL', 'Minnesota Wilds': 'MIN', 'Chicago Blackhawk': 'CHI'}

UNKNOWN = ['', ' ', None, float('nan'), 'nan', 'None', 'Nowhere FC', 'Boston Celtics', 'XYZ', 'New York', 3.0, 'Toronto Marlies']


def test_all_32_teams_present_and_consistent():
    assert list(tn.CANONICAL_ABBRS) == ALL
    assert tn.TEAM_NAMES == DISPLAY
    assert list(tn.TEAM_NAMES) == ALL                     # order matters: edgelab's index keeps the first code of a shared key
    assert len(set(tn.OFFICIAL_NAMES.values())) == 32
    for a in ALL:
        assert tn.canonical_abbr(a) == a
        assert tn.canonical_abbr(a.lower()) == a
        assert tn.canonical_name(a) == DISPLAY[a]
        assert tn.canonical_name(DISPLAY[a]) == DISPLAY[a]
        assert tn.canonical_abbr(DISPLAY[a]) == a
        assert tn.canonical_abbr(tn.OFFICIAL_NAMES[a]) == a
        assert tn.canonical_abbr(tn.TEAM_CITIES[a] + ' ' + tn.TEAM_NICKNAMES[a]) == a
        assert tn.canonical_abbr(tn.TEAM_NICKNAMES[a]) == a
        assert tn.canonical_city(a) == tn.TEAM_CITIES[a]
        assert tn.match_key(a) == tn.match_key(DISPLAY[a]) == tn.match_key(tn.OFFICIAL_NAMES[a]) == a


@pytest.mark.parametrize('raw,code', list(ABBR_VARIANTS.items()))
def test_abbreviation_variants(raw, code):
    assert tn.canonical_abbr(raw) == code
    assert tn.match_key(raw) == code


@pytest.mark.parametrize('raw,code', list(CITY_VARIANTS.items()))
def test_city_variants(raw, code):
    assert tn.canonical_abbr(raw) == code
    assert tn.canonical_city(raw) == tn.TEAM_CITIES[code]


@pytest.mark.parametrize('raw,code', list(NAME_VARIANTS.items()))
def test_full_name_variants(raw, code):
    assert tn.canonical_abbr(raw) == code
    assert tn.canonical_name(raw) == DISPLAY[code]


@pytest.mark.parametrize('raw,code', list(MISHEARS.items()))
def test_asr_mishears_resolve(raw, code):
    assert tn.canonical_abbr(raw) == code
    assert tn.canonical_name(raw) == DISPLAY[code]
    assert tn.match_key(raw) == code


def test_diacritics_punctuation_case_and_whitespace():
    for raw in ['Montréal Canadiens', 'MONTRÉAL CANADIENS', '  montreal   canadiens ', 'Montreal-Canadiens', "Montreal. Canadiens.",
                'montréal\tcanadiens\n']:
        assert tn.canonical_abbr(raw) == 'MTL', raw
    for raw in ['St. Louis Blues', 'st louis blues', 'ST.LOUIS BLUES', 'Saint   Louis Blues', 'St Louis']:
        assert tn.canonical_abbr(raw) == 'STL', raw
    assert tn.canonical_name('  Montréal   Canadiens ') == 'Montreal Canadiens'
    assert tn.official_name('Montreal Canadians') == 'Montréal Canadiens'
    assert tn.official_name('Saint Louis') == 'St. Louis Blues'
    assert tn.canonical_city('Montréal') == 'Montreal'
    assert tn.canonical_city('St. Louis') == tn.canonical_city('Saint Louis') == tn.canonical_city('STL') == 'St Louis'
    assert tn.canonical_city('NY Rangers') == tn.canonical_city('New York Islanders') == tn.canonical_city('New York') == 'New York'
    assert tn.canonical_city('Las Vegas') == 'Vegas'
    assert tn.nickname('Seattle Cracken') == 'Kraken' and tn.nickname('Nowhere') == ''


def test_new_york_is_ambiguous_without_a_nickname():
    assert tn.canonical_abbr('New York') == '' and tn.canonical_abbr('NY') == ''
    assert tn.canonical_abbr('NY Rangers') == 'NYR' and tn.canonical_abbr('NYI') == 'NYI' and tn.canonical_abbr('Isles') == 'NYI'


def test_utah_is_mammoth_and_legacy_names_fold_into_it():
    assert tn.TEAM_NAMES['UTA'] == 'Utah Mammoth'
    assert all(tn.canonical_abbr(x) == 'UTA' for x in ('Utah Hockey Club', 'Utah Mammoth', 'UTAH', 'ARI', 'PHX', 'Utah'))
    assert tn.canonical_name('Utah Hockey Club') == 'Utah Mammoth'


@pytest.mark.parametrize('raw', UNKNOWN)
def test_unknown_input_never_crashes_or_guesses(raw):
    assert tn.canonical_abbr(raw) == ''
    assert not tn.is_team(raw)
    assert isinstance(tn.canonical_name(raw), str) and isinstance(tn.canonical_city(raw), str)
    assert isinstance(tn.match_key(raw), str) and isinstance(tn.official_name(raw), str)
    if raw in ('', ' ', None) or (isinstance(raw, float) and math.isnan(raw)) or raw in ('nan', 'None'):
        assert tn.canonical_name(raw) == '' and tn.match_key(raw) == ''
    if raw == 'Nowhere FC':
        assert tn.canonical_name(raw) == 'Nowhere FC'
    assert tn.code_or_raw(raw) is raw if not tn.canonical_abbr(raw) else True


def test_nhl_api_dicts_and_code_helpers():
    assert tn.canonical_abbr({'default': 'Montréal Canadiens'}) == 'MTL'
    assert tn.canonical_abbr({'abbrev': 'TB'}) == 'TBL'
    assert tn.code_or_raw('LA') == 'LAK' and tn.code_or_raw('ZZZ') == 'ZZZ' and tn.code_or_raw(None) is None
    assert tn.abbr_or_raw(' zzz ') == 'ZZZ' and tn.abbr_or_raw('mon') == 'MTL'
    assert tn.same_team('Montréal Canadiens', 'MON') and tn.same_team('Saint Louis', 'STL') and not tn.same_team('BOS', 'TOR')
    assert not tn.same_team('', '') and not tn.same_team('Nowhere', 'BOS')


def test_match_key_agrees_across_sources_and_folds_unknowns():
    assert len({tn.match_key(x) for x in ('Montréal Canadiens', 'MON', 'MTL', 'montreal canadians', 'Habs')}) == 1
    assert tn.match_key('Nowhere  FC!') == tn.match_key('nowhere fc') == 'nowherefc'


def test_every_alias_maps_to_one_of_the_32_teams():
    assert set(tn._INDEX.values()) == set(ALL)
    assert set(tn.ABBR_ALIASES.values()) <= set(ALL) and set(tn.ESPN_ABBR.values()) <= set(ALL)


def test_caches_are_bounded():
    for info in tn.cache_info().values():
        assert info.maxsize is not None and info.maxsize <= 4096
    for i in range(6000):
        tn.canonical_abbr(f'Unknown Team {i}')
        tn.match_key(f'Another {i}')
    for info in tn.cache_info().values():
        assert info.currsize <= info.maxsize
    src = (ROOT / 'team_names.py').read_text()
    assert all('maxsize=' in m for m in re.findall(r'@lru_cache\([^)]*\)', src)) and '@lru_cache\n' not in src


# ------------------------------------------------------------------------------------------------ site-wide wiring
def test_shared_tables_replace_the_old_per_module_literals():
    import home_leaders_v52 as hl, storylines_v58 as sl, v55_ui as v5, matchup_center_v54 as mc, gematria_log_v59 as gl
    import edgelab_prices_v60 as elp
    for table in (hl.TEAM_NAMES, sl.TEAM_NAMES, v5.TEAM_NAMES, mc.TEAM_NAMES, elp.TEAM_NAMES, gl.team_names()):
        assert table == tn.TEAM_NAMES
    research = (ROOT / 'tabs' / 'research.py').read_text()
    assert '_TEAM_NAMES = dict(_team_names.TEAM_NAMES)' in research


def test_ui_team_code_and_names_use_the_shared_normalizer():
    import ui_theme_v53 as ui, v55_ui as v5
    for fn in (ui.team_code, v5.team_code):
        assert fn('LA') == 'LAK' and fn('mon') == 'MTL' and fn('TB') == 'TBL' and fn('Montréal Canadiens') == 'MTL'
        assert fn('BOS') == 'BOS' and fn('') == '' and fn(None) == ''
    assert ui.logo('SJ', 16).count('SJS_light.svg') == 1 if hasattr(ui, 'logo') else True


def test_storylines_injury_and_numbers_matching():
    import storylines_v58 as sl, injury_filter as injf, numbers_odds_targets as nt, storyline_v38 as st38
    import probable_goalies_v54 as pg, home_pricegap_v61 as hpg, edgelab_prices_v60 as elp, odds_scorers_v59 as oddsc
    assert sl.team_abbr('Montréal Canadiens') == sl.team_abbr('Montreal Canadians') == 'MTL'
    assert sl.team_abbr('St. Louis Blues') == sl.team_abbr('Saint Louis') == 'STL'
    assert sl.team_abbr('Utah Hockey Club') == 'UTA'
    assert sl.espn_team('LA') == 'LAK' and sl.espn_team('VEG') == 'VGK' and sl.espn_team('XYZ') == 'XYZ'
    assert sl.ESPN_ABBR['LA'] == 'LAK' and oddsc.ESPN_ABBR['TB'] == 'TBL'
    assert injf._norm_team('Vegas Golden Night') == 'VGK' and injf._norm_team('CLS') == 'CBJ' and injf._norm_team('Saint Louis') == 'STL'
    assert nt._team('mon') == 'MTL' and nt._team('ZZZ') == 'ZZZ'
    assert st38.normalize_team('LA') == 'LAK' and st38.normalize_team(' sjS ') == 'SJS' and st38.normalize_team('ARI') == 'UTA'
    assert st38.normalize_team('ZZZ') == 'ZZZ' and st38.normalize_team(None) is None and st38.normalize_team({'default': ' tb '}) == 'TBL'
    assert pg.espn_team('LA') == 'LAK' and pg.espn_team('STLB') == 'STL' and pg.espn_team('UTAH') == 'UTA'
    for raw, code in (('Utah', 'UTA'), ('Saint Louis', 'STL'), ('Montreal Canadians', 'MTL'), ('NY Rangers', 'NYR'), ('TB', 'TBL')):
        assert hpg._team(raw) == elp.team(raw) == code
    assert oddsc.suffix_team_code('MON') == 'MTL' and oddsc.suffix_team_code('Jr') == ''
    assert oddsc.apply_name_suffix('Nick Suzuki (MON)', None)[1] == 'MTL'


def test_numbers_gematria_uses_canonical_names_and_codes():
    from numerology_v48 import analyze_game, gematria
    names = tn.TEAM_NAMES
    a = analyze_game({'Away': 'Montréal Canadiens', 'Home': 'TB', 'Venue': 'Amalie Arena'}, '2026-12-20', names)
    b = analyze_game({'Away': 'MTL', 'Home': 'TBL', 'Venue': 'Amalie Arena'}, '2026-12-20', names)
    assert a == b and a['away'] == 'MTL' and a['home'] == 'TBL'
    assert a['away_name'] == 'Montreal Canadiens' and a['away_values'] == gematria('Montreal Canadiens')   # scoring text unchanged
    c = analyze_game({'Away': 'ZZZ', 'Home': ' tor '}, '2026-12-20', names)
    assert c['away'] == 'ZZZ' and c['home'] == 'TOR'


def test_odds_board_choices_and_filters_accept_any_spelling():
    import odds_board_v61 as ob
    assert ob.ESPN_ABBR['LA'] == 'LAK'
    assert ob.team_code_for('Montreal Canadians') == 'MTL' and ob.team_code_for('Saint Louis') == 'STL'
    assert ob.team_code_for('LA · Los Angeles Kings') == 'LAK' and ob.team_code_for(ob.TEAM_ALL) == ''


def test_odds_rows_and_schedule_carry_canonical_team_names(monkeypatch):
    import nhl_data
    payload = {'gameWeek': [{'date': '2026-12-20', 'games': [
        {'id': 1, 'awayTeam': {'abbrev': 'MON'}, 'homeTeam': {'abbrev': 'TBL'}, 'startTimeUTC': 'x', 'gameState': 'FUT'},
        {'id': 2, 'awayTeam': {'abbrev': 'ZZZ'}, 'homeTeam': {'abbrev': 'LA'}, 'startTimeUTC': 'x', 'gameState': 'FUT'}]}]}
    monkeypatch.setattr(nhl_data, 'fetch_json', lambda *_a, **_k: payload)
    games = nhl_data.get_schedule('2026-12-20')
    assert [(g['Away'], g['Home']) for g in games] == [('MTL', 'TBL'), ('ZZZ', 'LAK')]


def test_snapshots_are_normalized_on_read_never_rewritten(tmp_path):
    import snapshot_store as ss
    snap = {'schema': ss.SCHEMA, 'day': '2026-12-20', 'updated_at': '2026-12-20T15:00:00+00:00',
            'games': [{'Game ID': 1, 'Away': 'MON', 'Home': 'TB'}], 'rankings': [{'Player': 'A', 'Team': 'LA'}, {'Player': 'B', 'Team': 'BOS'}],
            'history': [], 'errors': []}
    path = tmp_path / '2026-12-20.json'
    text = json.dumps(snap)
    path.write_text(text, encoding='utf-8')
    loaded = ss.load_snapshot('2026-12-20', root=tmp_path)
    assert (loaded['games'][0]['Away'], loaded['games'][0]['Home']) == ('MTL', 'TBL')
    assert [r['Team'] for r in loaded['rankings']] == ['LAK', 'BOS']
    assert path.read_text(encoding='utf-8') == text            # file (and any hash over it) untouched


MODULES_THAT_MUST_USE_TEAM_NAMES = [
    # odds boards / feeds
    'odds_board_v61.py', 'odds_api_v45.py', 'propline_api_v68.py', 'odds_scorers_v59.py', 'edgelab_prices_v60.py', 'home_pricegap_v61.py',
    'firstgoal_v60.py',
    # storylines / injuries / scorers / prices
    'storylines_v58.py', 'storyline_v38.py', 'injury_filter.py', 'numbers_odds_targets.py',
    # goalies / matchup / live / first goal
    'probable_goalies_v54.py', 'goalie_pos_v59.py', 'h2h_v56.py', 'matchups.py', 'matchup_display.py', 'home_leaders_v52.py',
    'live_feed_v56.py', 'live_nextgoal_v56.py', 'scorer_patterns_v62.py', 'vulnerability_advanced.py', 'accuracy_v58.py', 'nhl_data.py',
    # numbers / gematria
    'numerology_v48.py', 'gematria_log_v59.py',
    # data layer + UI helpers (desktop and mobile share these builders)
    'snapshot_store.py', 'v55_ui.py', 'ui_theme_v53.py',
    # tabs
    'tabs/research.py', 'tabs/matchup.py',
]


@pytest.mark.parametrize('rel', MODULES_THAT_MUST_USE_TEAM_NAMES)
def test_module_delegates_to_team_names(rel):
    assert re.search(r'\bteam_names\b', (ROOT / rel).read_text(encoding='utf-8')), rel


def test_no_second_team_table_outside_team_names():
    """No module may carry its own code -> full-name table or ESPN alias dict any more."""
    bad = []
    for p in list(ROOT.glob('*.py')) + list((ROOT / 'tabs').glob('*.py')):
        if p.name == 'team_names.py' or p.name.startswith('test_'):
            continue
        text = p.read_text(encoding='utf-8')
        if re.search(r"'TBL'\s*:\s*'Tampa Bay Lightning'|'LAK'\s*:\s*'Los Angeles Kings'|'MTL'\s*:\s*'Montr", text):
            bad.append((p.name, 'full-name table'))
        if re.search(r"'UTAH'\s*:\s*'UTA'", text):
            bad.append((p.name, 'abbreviation alias dict'))
    assert not bad, bad
