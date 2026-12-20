"""V8.4: one canonical team-name module for Null's Playbook / EdgeLab (parallel to player_names.py).

One lookup table, bounded caches, and a deterministic fallback:

* `canonical_abbr(raw)` -- official 3-letter NHL code ('MTL', 'LAK', 'SJS', 'NJD', 'TBL', 'WSH', 'VGK', 'UTA' ...) for any
  abbreviation (NHL / ESPN / sportsbook: LA, SJ, NJ, TB, WAS, MON, VEG, CLS, UTAH, PHX, ARI ...), full name, city, nickname
  or voice-dictation mishearing ('Montreal Canadians', 'Vegas Golden Night', 'Tampa Bay Lightening', 'Seattle Cracken' ...).
  Unknown / empty / None input gives '' -- never a guess.
* `canonical_name(raw)` -- display-safe full team name (the spelling the site already used: 'Montreal Canadiens',
  'St Louis Blues', 'Utah Mammoth'). Unknown input is returned cleaned (trimmed, whitespace collapsed), not respelled.
* `official_name(raw)` -- the NHL API spelling ('Montréal Canadiens', 'St. Louis Blues').
* `canonical_city(raw)` -- display-safe city / location ('Montreal', 'St Louis', 'New York', 'Tampa Bay', 'Vegas').
* `match_key(raw)` -- one join key per team (the canonical code; unknown names fall back to a folded lowercase key), so
  every source format ('Montréal Canadiens', 'MON', 'montreal canadians') keys the same.

Franchise note: the NHL API's current Utah franchise is 'Utah Mammoth' (code UTA, formerly 'Utah Hockey Club'); the legacy
Arizona / Phoenix Coyotes codes ARI / PHX are folded into UTA exactly as storyline_v38.normalize_team already did.
This module imports nothing from the rest of the repo, so any module can import it without a cycle.
"""
from __future__ import annotations

import math
import re
import unicodedata
from functools import lru_cache

# abbr -> (display city, nickname, official NHL API full name). Display spellings are the ones the site already used.
_TEAMS = {
    'ANA': ('Anaheim', 'Ducks', 'Anaheim Ducks'),
    'BOS': ('Boston', 'Bruins', 'Boston Bruins'),
    'BUF': ('Buffalo', 'Sabres', 'Buffalo Sabres'),
    'CAR': ('Carolina', 'Hurricanes', 'Carolina Hurricanes'),
    'CBJ': ('Columbus', 'Blue Jackets', 'Columbus Blue Jackets'),
    'CGY': ('Calgary', 'Flames', 'Calgary Flames'),
    'CHI': ('Chicago', 'Blackhawks', 'Chicago Blackhawks'),
    'COL': ('Colorado', 'Avalanche', 'Colorado Avalanche'),
    'DAL': ('Dallas', 'Stars', 'Dallas Stars'),
    'DET': ('Detroit', 'Red Wings', 'Detroit Red Wings'),
    'EDM': ('Edmonton', 'Oilers', 'Edmonton Oilers'),
    'FLA': ('Florida', 'Panthers', 'Florida Panthers'),
    'LAK': ('Los Angeles', 'Kings', 'Los Angeles Kings'),
    'MIN': ('Minnesota', 'Wild', 'Minnesota Wild'),
    'MTL': ('Montreal', 'Canadiens', 'Montréal Canadiens'),
    'NJD': ('New Jersey', 'Devils', 'New Jersey Devils'),
    'NSH': ('Nashville', 'Predators', 'Nashville Predators'),
    'NYI': ('New York', 'Islanders', 'New York Islanders'),
    'NYR': ('New York', 'Rangers', 'New York Rangers'),
    'OTT': ('Ottawa', 'Senators', 'Ottawa Senators'),
    'PHI': ('Philadelphia', 'Flyers', 'Philadelphia Flyers'),
    'PIT': ('Pittsburgh', 'Penguins', 'Pittsburgh Penguins'),
    'SEA': ('Seattle', 'Kraken', 'Seattle Kraken'),
    'SJS': ('San Jose', 'Sharks', 'San Jose Sharks'),
    'STL': ('St Louis', 'Blues', 'St. Louis Blues'),
    'TBL': ('Tampa Bay', 'Lightning', 'Tampa Bay Lightning'),
    'TOR': ('Toronto', 'Maple Leafs', 'Toronto Maple Leafs'),
    'UTA': ('Utah', 'Mammoth', 'Utah Mammoth'),
    'VAN': ('Vancouver', 'Canucks', 'Vancouver Canucks'),
    'VGK': ('Vegas', 'Golden Knights', 'Vegas Golden Knights'),
    'WPG': ('Winnipeg', 'Jets', 'Winnipeg Jets'),
    'WSH': ('Washington', 'Capitals', 'Washington Capitals'),
}
CANONICAL_ABBRS = tuple(_TEAMS)   # alphabetical, the order the old TEAM_NAMES dicts used
TEAM_NAMES = {a: f'{c} {n}' for a, (c, n, _o) in _TEAMS.items()}   # display names, same content as the old dicts
OFFICIAL_NAMES = {a: o for a, (_c, _n, o) in _TEAMS.items()}
TEAM_CITIES = {a: c for a, (c, _n, _o) in _TEAMS.items()}
TEAM_NICKNAMES = {a: n for a, (_c, n, _o) in _TEAMS.items()}

# Abbreviation variants from ESPN / sportsbooks / older NHL tables -> canonical code (exact-code aliases).
ABBR_ALIASES = {
    'LA': 'LAK', 'L.A': 'LAK', 'SJ': 'SJS', 'S.J': 'SJS', 'NJ': 'NJD', 'N.J': 'NJD', 'TB': 'TBL', 'T.B': 'TBL', 'TAM': 'TBL',
    'WAS': 'WSH', 'WASH': 'WSH', 'MON': 'MTL', 'MTR': 'MTL', 'VEG': 'VGK', 'LV': 'VGK', 'LVG': 'VGK',
    'CLS': 'CBJ', 'CLB': 'CBJ', 'CAL': 'CGY', 'NAS': 'NSH', 'NASH': 'NSH', 'WIN': 'WPG',
    'UTAH': 'UTA', 'UTH': 'UTA', 'ARI': 'UTA', 'PHX': 'UTA', 'PHO': 'UTA',
}
# The old per-module ESPN_ABBR dicts (odds_scorers_v59 / odds_board_v61 / storylines_v58), kept as one shared dict.
ESPN_ABBR = {'TB': 'TBL', 'NJ': 'NJD', 'SJ': 'SJS', 'LA': 'LAK', 'UTAH': 'UTA', 'WAS': 'WSH', 'VEG': 'VGK', 'MON': 'MTL'}

# Full-name / city / nickname variants, including voice-dictation (ASR) mishearings. Keys are written like the real text and
# folded by _fold() when the index is built, so 'St. Louis' and 'Saint Louis' need no separate entries.
_NAME_ALIASES = {
    'ANA': ('Anaheim', 'Mighty Ducks of Anaheim', 'Mighty Ducks', 'Anaheim Duck'),
    'BOS': ('Boston', 'Boston Bruin', 'Boston Bruens'),
    'BUF': ('Buffalo', 'Buffalo Saber'),
    'CAR': ('Carolina', 'Carolina Hurricane', 'Carolina Hurricans', 'Canes', 'Carolina Canes'),
    'CBJ': ('Columbus', 'Columbus Blue Jacket', 'Columbus Bluejackets', 'Blue Jackets', 'Bluejackets'),
    'CGY': ('Calgary', 'Calgary Flame'),
    'CHI': ('Chicago', 'Chicago Blackhawk', 'Chicago Black Hawks', 'Black Hawks'),
    'COL': ('Colorado', 'Colorado Avalanch', 'Colorado Avalanches', 'Avs'),
    'DAL': ('Dallas', 'Dallas Star'),
    'DET': ('Detroit', 'Detroit Red Wing', 'Detroit Redwings', 'Redwings'),
    'EDM': ('Edmonton', 'Edmonton Oiler', 'Edmonton Oilers'),
    'FLA': ('Florida', 'Florida Panther', 'Fla Panthers'),
    'LAK': ('Los Angeles', 'LA Kings', 'L.A. Kings', 'Los Angeles King', 'Los Angles Kings'),
    'MIN': ('Minnesota', 'Minnesota Wilds'),
    'MTL': ('Montreal', 'Montréal', 'Montreal Canadians', 'Montreal Canadian', 'Montreal Canadiens', 'Canadians', 'Habs',
            'MTL Canadiens', 'Montreal Habs'),
    'NJD': ('New Jersey', 'NJ Devils', 'N.J. Devils', 'New Jersey Devil', 'Jersey Devils'),
    'NSH': ('Nashville', 'Nashville Predator', 'Nashville Predetors', 'Preds'),
    'NYI': ('NY Islanders', 'N.Y. Islanders', 'New York Islander', 'NY Islander', 'NY Isles', 'Isles', 'Islanders'),
    'NYR': ('NY Rangers', 'N.Y. Rangers', 'New York Ranger', 'NY Ranger', 'Rangers'),
    'OTT': ('Ottawa', 'Ottawa Senator', 'Sens'),
    'PHI': ('Philadelphia', 'Philly Flyers', 'Philadelphia Flyer', 'Philly'),
    'PIT': ('Pittsburgh', 'Pittsburgh Penguin', 'Pittsburg Penguins', 'Pens'),
    'SEA': ('Seattle', 'Seattle Cracken', 'Seattle Crackin', 'Cracken', 'Seattle Krakens'),
    'SJS': ('San Jose', 'SJ Sharks', 'S.J. Sharks', 'San Jose Shark', 'San Jose Sharks'),
    'STL': ('St Louis', 'Saint Louis', 'St. Louis', 'St Louis Blue', 'Saint Louis Blues', 'STL Blues'),
    'TBL': ('Tampa', 'Tampa Bay', 'TB Lightning', 'T.B. Lightning', 'Tampa Bay Lightening',
            'Tampa Lightning', 'Lightening', 'Bolts', 'Tampa Bay Lighting', 'Tampa Bay Lightnin'),
    'TOR': ('Toronto', 'Toronto Maple Leaf', 'Toronto Maple Leaves', 'Maple Leaves', 'Toronto Mapleleafs', 'Leafs'),
    'UTA': ('Utah', 'Utah Hockey Club', 'Utah HC', 'Utah Mammoths', 'Hockey Club', 'Arizona', 'Arizona Coyotes', 'Phoenix',
            'Phoenix Coyotes', 'Coyotes', 'Utah Mammoth Hockey Club'),
    'VAN': ('Vancouver', 'Vancouver Canuck'),
    'VGK': ('Las Vegas', 'Vegas', 'Vegas Golden Night', 'Vegas Golden Nights', 'Vegas Golden Knight', 'Las Vegas Golden Knights',
            'Golden Night', 'Vegas Knights', 'Knights', 'Vegas Goldenknights'),
    'WPG': ('Winnipeg', 'Winnipeg Jet'),
    'WSH': ('Washington', 'Washington Capital', 'Washington Caps', 'Caps', 'Wash Capitals'),
}

_NON_ALNUM = re.compile(r'[^a-z0-9]+')
_TRANSLATE = str.maketrans({'’': "'", '‘': "'", 'Ł': 'L', 'ł': 'l', 'Ø': 'O', 'ø': 'o'})


def _fold(value):
    """Compact match key: ASCII (diacritics folded), lowercase, no punctuation or spaces; 'Saint' -> 'St'."""
    s = unicodedata.normalize('NFKD', str(value).translate(_TRANSLATE)).encode('ascii', 'ignore').decode().lower()
    s = s.replace('&', ' and ').replace('.', '').replace("'", '')
    s = _NON_ALNUM.sub('', s)
    if s.startswith('saint') and len(s) > 5:
        s = 'st' + s[5:]
    return s


def _build_index():
    idx = {}

    def put(raw, abbr):
        key = _fold(raw)
        if key:
            idx.setdefault(key, abbr)

    for abbr, (city, nick, official) in _TEAMS.items():
        for raw in (abbr, f'{city} {nick}', official, nick):
            put(raw, abbr)
        if abbr not in ('NYI', 'NYR'):   # 'New York' alone is ambiguous
            put(city, abbr)
    for abbr, names in _NAME_ALIASES.items():
        for raw in names:
            put(raw, abbr)
    for alias, abbr in ABBR_ALIASES.items():
        put(alias, abbr)
    return idx


_INDEX = _build_index()


def _lookup(key):
    """Exact key, then the singular / plural form ('Edmonton Oiler', 'Utah Mammoths'); '' when unknown."""
    if not key:
        return ''
    hit = _INDEX.get(key)
    if hit:
        return hit
    if key.endswith('s') and len(key) > 3:
        hit = _INDEX.get(key[:-1])
        if hit:
            return hit
    if len(key) > 4:
        return _INDEX.get(key + 's', '')
    return ''


def _text(value):
    """str form of a raw team value: None / NaN / non-string-ish -> ''; NHL API dicts ({'default': ..}) are unwrapped."""
    if value is None or isinstance(value, bool):
        return ''
    if isinstance(value, float) and math.isnan(value):
        return ''
    if isinstance(value, dict):
        for k in ('abbrev', 'default', 'name', 'abbreviation'):
            if value.get(k):
                return _text(value.get(k))
        return ''
    s = ' '.join(str(value).split())
    return '' if s.lower() in ('nan', 'none', '<na>', 'null') else s


@lru_cache(maxsize=4096)   # bounded
def _abbr_str(raw):
    return _lookup(_fold(raw))


def canonical_abbr(raw):
    """Official 3-letter NHL code for any abbreviation / name / city / nickname / mishearing, else ''."""
    if isinstance(raw, str):
        return _abbr_str(raw)
    text = _text(raw)
    return _abbr_str(text) if text else ''


@lru_cache(maxsize=4096)   # bounded
def _clean_str(raw):
    return ' '.join(raw.split())


def _cleaned(raw):
    text = _text(raw)
    return _clean_str(text) if text else ''


def canonical_name(raw):
    """Display-safe full team name ('Montreal Canadiens'); unknown input is returned cleaned, never respelled."""
    abbr = canonical_abbr(raw)
    return TEAM_NAMES[abbr] if abbr else _cleaned(raw)


display_name = canonical_name


def official_name(raw):
    """NHL API spelling ('Montréal Canadiens', 'St. Louis Blues'); unknown input is returned cleaned."""
    abbr = canonical_abbr(raw)
    return OFFICIAL_NAMES[abbr] if abbr else _cleaned(raw)


def canonical_city(raw):
    """Display-safe city / location ('Montreal', 'St Louis', 'New York', 'Vegas'); unknown input is returned cleaned.
    A bare 'New York' is a valid city even though it names no single team."""
    abbr = canonical_abbr(raw)
    if abbr:
        return TEAM_CITIES[abbr]
    if _fold(_text(raw)) == 'newyork' or _fold(_text(raw)) in ('ny', 'nyc'):
        return 'New York'
    return _cleaned(raw)


def nickname(raw):
    """Team nickname ('Canadiens'), or '' when the input is not a known team."""
    abbr = canonical_abbr(raw)
    return TEAM_NICKNAMES[abbr] if abbr else ''


@lru_cache(maxsize=4096)   # bounded
def _match_key_str(raw):
    return _abbr_str(raw) or _fold(raw)


def match_key(raw):
    """One join key per team: the canonical code for known teams, a folded lowercase key for anything else ('' for empty)."""
    text = _text(raw)
    return _match_key_str(text) if text else ''


def is_team(raw):
    return bool(canonical_abbr(raw))


def abbr_or_raw(raw):
    """canonical_abbr(raw) when known, else the cleaned upper-case input (the old 'never guess' behaviour for unknown codes)."""
    return canonical_abbr(raw) or _cleaned(raw).upper()


def code_or_raw(raw):
    """canonical_abbr(raw) when known, else the input exactly as given (None stays None): for ingest paths that must not
    alter or invent codes for unrecognised values."""
    return canonical_abbr(raw) or raw


def same_team(a, b):
    ka, kb = match_key(a), match_key(b)
    return bool(ka) and ka == kb


def cache_info():
    return {'canonical_abbr': _abbr_str.cache_info(), 'match_key': _match_key_str.cache_info(),
            'clean': _clean_str.cache_info()}
