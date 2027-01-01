"""V5.9 Projected scorers (odds): sportsbook anytime-goal prices -> no-vig implied chance -> ranked per game and slate.

Odds only: this section never mixes in the app's model chance (it is a market view, shown on its own).

Source order (first one with prices wins; the label + timestamps are always shown):
  1. PropLine (market ``player_goals``, kept internally as ``player_goal_scorer_anytime``; every book PropLine carries)
     - only when PROPLINE_API_KEY is set in Streamlit secrets. It REUSES the quotes app.py already fetches for the Odds
     tab (``np_live_odds_cached``, 30-minute cache), so this section makes no extra requests (1 PropLine request per
     refresh covers the whole slate).
  2. ESPN's free public feed (DraftKings 'Anytime Goalscorer' prop prices, one book): scoreboard -> per-game propBets +
     2 team rosters for names. Cached 30 minutes by the app.
  3. Nothing -> an empty state. Never demo data dressed as real (``demo`` is always False here).
OddsJam is a paid, key-gated product: not used and never scraped.

Vig removal in the existing board: the anytime market is often one-sided (only 'Yes' prices are posted), and a
game's scorer list does not sum to a known total (it is the expected number of distinct scorers).
The EV scanner separately retains genuine paired quotes where available; the existing board stays unchanged.
We use a documented FIXED margin: fair = implied x FAIR_FACTOR, FAIR_FACTOR = 0.86, the observed hit-rate / implied
ratio on 4,958 real DraftKings anytime props (2025-26 + Oct 2026, /workspace/edgelab_backtest: 15.0% scored vs 17.5%
average implied). The same factor is applied to every book (an approximation; books' margins differ a little).
Consensus = median no-vig chance across books; also mean, best price (highest payout) + book, and every book's price.
"""
from __future__ import annotations

import html as _html
import math
import re
from functools import lru_cache
import statistics
import team_names   # V8.4: canonical team abbreviations / names
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

FAIR_FACTOR = 0.86
METHOD_NOTE = ('No-vig estimate = implied chance × 0.86 (fixed historical adjustment; many anytime quotes have only “Yes” prices; '
               '0.86 = real scoring rate ÷ implied on 4,958 DraftKings props). '
               'Consensus = median across books.')
SOURCE_API, SOURCE_ESPN = 'PropLine', 'ESPN (DraftKings)'
MARKET = 'player_goal_scorer_anytime'
BOOK_ORDER = ('FanDuel', 'DraftKings')
BOOK_SHORT = {'FanDuel': 'FD', 'DraftKings': 'DK', 'BetMGM': 'MGM', 'Caesars': 'CZR', 'BetRivers': 'BR', 'ESPN BET': 'ESPN',
              'Fanatics': 'FAN', 'Bovada': 'BOV', 'BetOnline.ag': 'BOL', 'Hard Rock Bet': 'HR'}
ESPN_SB = 'https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates={}'
ESPN_ROSTER = 'https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/teams/{}/roster'
ESPN_PROPS = ('https://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl/events/{0}/competitions/{0}/odds/100/'
              'propBets?limit=1000')
ESPN_ABBR = dict(team_names.ESPN_ABBR)   # V8.4: one shared table


# ------------------------------------------------------------------------------------------------ prices
def parse_american(v):
    """'+285' / 285 / '-120' / 'EVEN' -> int, else None (|price| < 100, NaN, bools rejected)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, str):
        s = v.strip().upper().replace('−', '-')
        if s in ('EVEN', 'EV'):
            return 100
        try:
            v = float(s)
        except ValueError:
            return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or -100 < f < 100:
        return None
    return int(round(f))


def implied(american):
    a = parse_american(american)
    if a is None:
        return None
    return 100.0 / (a + 100.0) if a > 0 else -a / (-a + 100.0)


def decimal(american):
    a = parse_american(american)
    if a is None:
        return None
    return 1 + a / 100.0 if a > 0 else 1 + 100.0 / -a


def no_vig(p, factor=FAIR_FACTOR):
    return None if p is None else min(max(p * factor, 0.0), 1.0)


def price_label(a):
    a = parse_american(a)
    return '—' if a is None else (f'+{a}' if a > 0 else str(a))


def book_name(b):
    s = re.sub(r'[^a-z]', '', str(b or '').lower())
    return {'fanduel': 'FanDuel', 'draftkings': 'DraftKings', 'betmgm': 'BetMGM', 'williamhillus': 'Caesars',
            'caesars': 'Caesars', 'betrivers': 'BetRivers', 'espnbet': 'ESPN BET', 'fanatics': 'Fanatics'}.get(s, str(b or '').strip())


# Trailing suffixes some books (notably Bovada) tack onto player names.
# Only a trailing team in parentheses or a trailing "#25" / "# 25" is removed.
_RE_JERSEY_SUFFIX = re.compile(r'\s*#\s*\d+\s*$')
_RE_PAREN_SUFFIX = re.compile(r'\s*\(\s*([^)]+?)\s*\)\s*$')


def suffix_team_code(value):
    """Map a parenthetical suffix to an NHL team code, or '' if it is not a known team."""
    raw = str(value or '').strip()
    if not raw:
        return ''
    code = team_names.canonical_abbr(raw)   # V8.4: shared alias table
    if code:
        return code
    try:
        from home_pricegap_v61 import _team
        code = _team(raw)
        if code:
            return code
    except Exception:
        pass
    key = re.sub(r'[^A-Za-z]', '', raw).upper()
    return ESPN_ABBR.get(key, '')


def flip_last_first(name):
    """Flip 'Last, First' to 'First Last' when it is a clear last-name-first form.

    Only exactly one comma, with both sides looking like name parts. Extra whitespace
    is collapsed. Generational suffixes after the comma are left alone ('Smith, Jr.'
    does not become 'Jr. Smith'). Does not strip team or jersey suffixes; parse_name_suffix
    applies those first, then this (so 'Horvat, Bo (NYI)' becomes 'Bo Horvat').
    """
    s = str(name or '').strip()
    if s.count(',') != 1:
        return s
    last, first = (p.strip() for p in s.split(',', 1))
    if not last or not first:
        return s

    def _token_key(part):
        return re.sub(r'[^a-z]', '', unicodedata.normalize('NFKD', part).encode('ascii', 'ignore').decode().lower())

    # A lone Jr./Sr./II after the comma is a suffix, not a given name.
    if _token_key(first) in ('jr', 'sr', 'ii', 'iii', 'iv', 'v'):
        return s

    def _looks_like_name(part):
        return any(c.isalpha() for c in part) and all(
            c.isalpha() or unicodedata.category(c).startswith('M') or c.isspace()
            or c in ".-'’`‐‑" for c in part
        )

    if not _looks_like_name(last) or not _looks_like_name(first):
        return s
    first, last = ' '.join(first.split()), ' '.join(last.split())
    return f'{first} {last}'


def parse_name_suffix(name):
    """V7.9 load time: memoized for string names (pure; the Odds board's jersey lookup re-parsed the same ~350
    names ~200k times per run). Non-string inputs take the original path unchanged."""
    if isinstance(name, str):
        return _parse_name_suffix_str(name)
    return _parse_name_suffix(name)


@lru_cache(maxsize=16384)   # V7.9: bounded
def _parse_name_suffix_str(name):
    return _parse_name_suffix(name)


def _parse_name_suffix(name):
    """Strip a trailing team in parentheses and a trailing jersey number, then flip
    a 'Last, First' book name to 'First Last'.

    Returns (clean_name, team_code, jersey_or_None). team_code is set only when a real
    team suffix was stripped, e.g. '(COL)', '( col )', or '(Colorado Avalanche)'.
    jersey is the int from a trailing '#25' / '# 25'. Parentheses that are not a team
    ('(Nick)') stay in the name. Only trailing suffixes are removed.
    """
    s = str(name or '').strip()
    team, jersey = '', None
    while s:
        m = _RE_JERSEY_SUFFIX.search(s)
        if m:
            if jersey is None:
                digits = re.search(r'\d+', m.group(0))
                if digits:
                    jersey = int(digits.group(0))
            s = s[:m.start()].rstrip()
            continue
        m = _RE_PAREN_SUFFIX.search(s)
        if m:
            code = suffix_team_code(m.group(1))
            if code:
                team = team or code
                s = s[:m.start()].rstrip()
                continue
        break
    s = ' '.join(flip_last_first(s).split())
    s = re.sub(r'^([A-Za-z]\.)\s+([A-Za-z]\.)(?=\s+\S)', r'\1\2', s)
    return s, team, jersey



def split_name_suffix(name):
    """(clean_name, team_code) — see parse_name_suffix."""
    clean, team, _ = parse_name_suffix(name)
    return clean, team


def suffix_jersey(name):
    """Trailing '#25' as an int, or None."""
    return parse_name_suffix(name)[2]


def apply_name_suffix(name, team=''):
    """Clean a player name; use a stripped team suffix only when no team was provided."""
    clean, suffix, _ = parse_name_suffix(name)
    provided = str(team or '').strip()
    return (clean or str(name or '').strip()), (provided or suffix)


# V8.3: the alias / canonical lookup tables live in player_names (one canonical name module); re-exported here.
import player_names as pnames
_NAME_VARIANTS = pnames.NAME_VARIANTS
_CANONICAL_NAMES = pnames.CANONICAL_NAMES


def norm_name(n):
    # V7.9 load time: memoized for string names (pure); see parse_name_suffix.
    if isinstance(n, str):
        return _norm_name_str(n)
    return _norm_name(n)


@lru_cache(maxsize=16384)   # V7.9: bounded
def _norm_name_str(n):
    return _norm_name(n)


def _norm_name(n):
    return pnames._match_key(n)


def book_player_name(raw, *, jersey=None, player_id=None, position=None):
    """Resolve only the two Vancouver namesakes when the quote identifies one.

    A plain name alone is ambiguous even if one player is missing from the slate
    rankings: a stale quote could still refer to the player not dressed.
    """
    name, _, suffix_number = parse_name_suffix(raw)
    key = norm_name(name)
    if key == 'elias nils pettersson':
        return 'Elias Nils Pettersson'
    if key != 'elias pettersson':
        return pnames.display_spelling(name) if key in pnames.DISPLAY_RESPELL_KEYS else name
    number = str(suffix_number if suffix_number is not None else jersey).removesuffix('.0')
    pid = str(player_id).removesuffix('.0')
    pos = str(position).upper()
    defense = number == '25' or pid == '8483678' or pos == 'D'
    center = number == '40' or pid == '8480012' or pos == 'C'
    if defense and not center:
        return 'Elias Nils Pettersson'
    if center and not defense:
        return 'Elias Pettersson (C)'
    return 'Elias Pettersson (unverified)'


# Common English / NHL given-name equivalences (strictly excludes Dmitri/Dmitry and Max/Maxwell per tests).
_FIRST_NAME_EQUIV = (
    frozenset({'mike', 'mikey', 'michael'}),
    frozenset({'nick', 'nicky', 'nicholas', 'nicolas'}),
    frozenset({'jake', 'jacob'}),
    frozenset({'zach', 'zack', 'zachary', 'zackary'}),
    frozenset({'gabe', 'gabriel'}),
    frozenset({'ben', 'benny', 'benjamin'}),
    frozenset({'tom', 'tommy', 'thomas'}),
    frozenset({'cam', 'cameron'}),
    frozenset({'fred', 'freddy', 'freddie', 'frederik', 'frederick'}),
    frozenset({'matt', 'matty', 'mathew', 'matthew'}),
    frozenset({'phil', 'philip', 'phillip'}),
    frozenset({'chris', 'christopher'}),
    frozenset({'dan', 'danny', 'daniel'}),
    frozenset({'dave', 'david'}),
    frozenset({'sam', 'sammy', 'samuel'}),
    frozenset({'josh', 'joshua'}),
    frozenset({'jon', 'jonny', 'johnny', 'jonathan', 'johnathan'}),
    frozenset({'vasili', 'vasily'}),
    frozenset({'vitali', 'vitaly'}),
    frozenset({'andrei', 'andrey'}),
    frozenset({'sergei', 'sergey'}),
    frozenset({'evgeni', 'evgeny', 'yevgeni', 'yevgeny'}),
    frozenset({'valeri', 'valery'}),
    frozenset({'artem', 'artyom'}),
    frozenset({'egor', 'yegor'}),
    frozenset({'ilia', 'ilya'}),
    frozenset({'kiril', 'kirill'}),
    frozenset({'nikolai', 'nikolaj'}),
    frozenset({'georgi', 'georgy', 'georgii'}),
    frozenset({'semyon', 'semen'}),
    frozenset({'joe', 'joey', 'joseph'}),
    frozenset({'rob', 'robby', 'robbie', 'bob', 'bobby', 'robert'}),
    frozenset({'pat', 'patty', 'patrick'}),
    frozenset({'tim', 'timmy', 'timothy'}),
    frozenset({'tony', 'anthony'}),
    frozenset({'steve', 'steven', 'stephen'}),
    frozenset({'greg', 'gregory'}),
    frozenset({'jeff', 'jeffrey'}),
    frozenset({'nate', 'nathan', 'nathaniel'}),
    frozenset({'mitch', 'mitchell'}),
    frozenset({'andy', 'drew', 'andrew'}),
    frozenset({'vinny', 'vinnie', 'vincent'}),
    frozenset({'charlie', 'charles'}),
    frozenset({'will', 'willy', 'bill', 'billy', 'william'}),
    frozenset({'alex', 'alexander', 'alexandre', 'aleksander'}),
    frozenset({'alexei', 'alexey', 'aleksei', 'aleksey'}),
    frozenset({'max', 'maxim', 'maksim'}),
)
_FIRST_NAME_GROUP = {name: i for i, grp in enumerate(_FIRST_NAME_EQUIV) for name in grp}


def _first_names_match(fa, fb):
    if fa == fb:
        return True
    ga, gb = _FIRST_NAME_GROUP.get(fa), _FIRST_NAME_GROUP.get(fb)
    if ga is not None and ga == gb:
        return True
    short, long = (fa, fb) if len(fa) <= len(fb) else (fb, fa)
    return len(short) >= 4 and long.startswith(short) and short != long


def names_alias(a, b):
    """True when two display names are the same player after norm_name, including:
    - 4-letter first-name prefixes (Mitch/Mitchell, Alex/Alexander)
    - Common given-name equivalences (Mike/Michael, Nick/Nicholas, Cam/Cameron, Gabe/Gabriel, etc.)
    - Middle name / middle initial ('Sidney Crosby' <-> 'Sidney Patrick Crosby')
    - Two-letter initials matching First + Middle ('A.J. Greer' <-> 'Anthony John Greer')
    - Spaced apostrophe surname particles ('Ryan O Reilly' <-> "Ryan O'Reilly")
    Last names must match. Reuses norm_name; does not invent a second normalizer."""
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    pa, pb = na.split(), nb.split()
    if len(pa) < 2 or len(pb) < 2:
        return False
    if pa[1:] == pb[1:]:
        return _first_names_match(pa[0], pb[0])
    # Reversed 2-token order without a comma ('Michkov Matvei' <-> 'Matvei Michkov').
    if len(pa) == 2 and len(pb) == 2 and pa[0] == pb[1] and pa[1] == pb[0]:
        return True
    # Never collapse the two Vancouver Elias Petterssons via the middle-name rule.
    if (pa[0] == 'elias' and pa[-1] == 'pettersson') or (pb[0] == 'elias' and pb[-1] == 'pettersson'):
        return False
    if (len(pa) == 2 and len(pb) == 3) or (len(pa) == 3 and len(pb) == 2):
        short_p, long_p = (pa, pb) if len(pa) == 2 else (pb, pa)
        # First + Middle + Last vs First + Last (e.g. Sidney Patrick Crosby <-> Sidney Crosby)
        if short_p[1] == long_p[2] and _first_names_match(short_p[0], long_p[0]):
            return True
        # Two-letter initials + Last vs First + Middle + Last (e.g. A.J. Greer <-> Anthony John Greer)
        if short_p[1] == long_p[2] and len(short_p[0]) == 2 and short_p[0] == long_p[0][0] + long_p[1][0]:
            return True
        # Spaced apostrophe surname particle (e.g. Ryan O Reilly <-> Ryan O'Reilly)
        if long_p[1] in ('d', 'l', 'o') and long_p[1] + long_p[2] == short_p[1] and _first_names_match(short_p[0], long_p[0]):
            return True
    return False


GUARDED_FIRST_PAIRS = frozenset({frozenset({'dmitri', 'dmitry'}), frozenset({'max', 'maxwell'})})


def edit_distance_one(a, b):
    """True when two lowercase strings differ by at most one single-character insert, delete, or substitution."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long = (a, b) if la < lb else (b, a)
    i = j = diffs = 0
    while i < len(short) and j < len(long):
        if short[i] == long[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


def _entry_id(e):
    return e.get('pid') or (e.get('nkey'), e.get('team'), e.get('jersey'))


class RosterIndex:
    """Fast O(1) surname/nkey-indexed NHL roster resolver shared by every Odds-tab pipeline."""

    def __init__(self, entries=None):
        self.by_nkey = {}
        self.by_last = {}
        self._memo = {}
        if isinstance(entries, RosterIndex):
            self.by_nkey = entries.by_nkey
            self.by_last = entries.by_last
            return
        for r in (entries or []):
            if not isinstance(r, dict):
                continue
            name = str(r.get('name') or r.get('Player') or r.get('player') or '').strip()
            if not name:
                continue
            raw_team = r.get('team') if 'team' in r else r.get('Team')
            team = team_names.canonical_abbr(raw_team) or str(raw_team or '').strip().upper()
            raw_pid = r.get('pid') if 'pid' in r else (r.get('Player ID') if 'Player ID' in r else r.get('player_id'))
            try:
                pid = int(float(raw_pid)) if raw_pid is not None and str(raw_pid).strip() != '' else None
            except (TypeError, ValueError):
                pid = None
            raw_j = r.get('jersey') if 'jersey' in r else r.get('Jersey')
            try:
                jersey = int(float(raw_j)) if raw_j is not None and str(raw_j).strip() != '' else None
            except (TypeError, ValueError):
                jersey = None
            pos = str(r.get('position') or r.get('Position') or '').strip()
            shown = book_player_name(name, jersey=jersey, player_id=pid, position=pos)
            nkey = r.get('nkey') or norm_name(shown)
            if not nkey:
                continue
            entry = {'name': shown, 'nkey': nkey, 'team': team, 'jersey': jersey, 'pid': pid, 'position': pos}
            self.by_nkey.setdefault(nkey, []).append(entry)
            parts = nkey.split()
            if len(parts) >= 2:
                self.by_last.setdefault(parts[-1], []).append(entry)

    def __bool__(self):
        return bool(self.by_nkey)

    def _scope(self, cands, team, game_teams):
        if not cands:
            return []
        if team:
            cands = [e for e in cands if not e['team'] or e['team'] == team]
            scoped = [e for e in cands if e['team'] == team]
            return scoped
        if game_teams:
            scoped = [e for e in cands if e['team'] in game_teams]
            if scoped:
                return scoped
        return cands

    def resolve(self, player, team='', game_teams=()):
        """Resolve (player, team, game_teams) to a unique roster entry dict, or None."""
        if not self.by_nkey or not player:
            return None
        team_c = team_names.canonical_abbr(team) or str(team or '').strip().upper()
        gt = tuple(team_names.canonical_abbr(t) or str(t or '').strip().upper() for t in (game_teams or ()) if t)
        ck = (player, team_c, gt)
        if ck in self._memo:
            return self._memo[ck]
        res = self._resolve_uncached(player, team_c, gt)
        if len(self._memo) < 16384:   # bounded
            self._memo[ck] = res
        return res

    def _resolve_uncached(self, player, team, game_teams):
        nkey = norm_name(player)
        if not nkey:
            return None
        # 1. Exact nkey hit
        hits = self._scope(self.by_nkey.get(nkey) or [], team, game_teams)
        if hits:
            ids = {_entry_id(e) for e in hits}
            return hits[0] if len(ids) == 1 else None
        parts = nkey.split()
        if len(parts) < 2:
            return None
        # 1b. Reversed 2-token order without comma ('Michkov Matvei' -> 'Matvei Michkov')
        if len(parts) == 2 and parts[0] != parts[1]:
            rev_hits = self._scope(self.by_nkey.get(f'{parts[1]} {parts[0]}') or [], team, game_teams)
            if rev_hits:
                ids = {_entry_id(e) for e in rev_hits}
                if len(ids) == 1:
                    return rev_hits[0]
        first, surname, last = parts[0], parts[1:], parts[-1]
        # Candidate pool: same last token (plus spaced-apostrophe particle match if any)
        pool = list(self.by_last.get(last) or [])
        if len(parts) == 3 and parts[1] in ('d', 'l', 'o'):
            pool.extend(self.by_last.get(parts[1] + last) or [])
        if pool:
            # 2. names_alias match
            alias_hits = self._scope([e for e in pool if names_alias(player, e['name'])], team, game_teams)
            if alias_hits:
                ids = {_entry_id(e) for e in alias_hits}
                return alias_hits[0] if len(ids) == 1 else None
            # 3. Unique-surname-in-game/team + first-name spelling variant or 3+ char prefix
            same_sur = self._scope([e for e in pool if e['nkey'].split()[1:] == surname], team, game_teams)
            ids = {_entry_id(e) for e in same_sur}
            if len(ids) == 1:
                cand = same_sur[0]
                cfirst = cand['nkey'].split()[0]
                if cfirst and first and cfirst[0] == first[0] and frozenset({first, cfirst}) not in GUARDED_FIRST_PAIRS:
                    if len(first) >= 4 and len(cfirst) >= 4 and edit_distance_one(first, cfirst):
                        return cand
                    short, long = (first, cfirst) if len(first) <= len(cfirst) else (cfirst, first)
                    if len(short) >= 3 and long.startswith(short):
                        return cand
        # 4. Unique 1-char surname typo with matching first name ('Rieger Lorentz' -> 'Rieger Lorenz')
        if len(parts) == 2 and len(first) >= 4 and len(last) >= 5:
            cand_sur = []
            for slast, entries in self.by_last.items():
                if len(slast) >= 5 and slast[0] == last[0] and edit_distance_one(last, slast):
                    for e in entries:
                        ep = e['nkey'].split()
                        if len(ep) == 2 and len(ep[0]) >= 4 and _first_names_match(first, ep[0]):
                            cand_sur.append(e)
            cand_sur = self._scope(cand_sur, team, game_teams)
            ids = {_entry_id(e) for e in cand_sur}
            if len(ids) == 1:
                return cand_sur[0]
        return None

    def initial_ambiguous(self, pa, pb, team='', game_teams=()):
        """True when >1 distinct roster player on this team/game shares the initial + surname."""
        if not self.by_last:
            return False
        parts_a = norm_name(pa).split()
        parts_b = norm_name(pb).split()
        if len(parts_a) < 2 or len(parts_b) < 2:
            return False
        init, surname = parts_a[0][0], parts_a[1:]
        pool = self.by_last.get(surname[-1]) or []
        team_c = team_names.canonical_abbr(team) or str(team or '').strip().upper()
        gt = tuple(team_names.canonical_abbr(t) or str(t or '').strip().upper() for t in (game_teams or ()) if t)
        cands = [e for e in pool if e['nkey'].split()[1:] == surname and e['nkey'].split()[0].startswith(init)]
        cands = self._scope(cands, team_c, gt)
        return len({_entry_id(e) for e in cands}) > 1


def surname_typo_match(a, b):
    """True when two 2-word names share a matching first name (len >= 4) and 1-char-apart surnames
    (len >= 5, same starting letter), e.g. 'Rieger Lorentz' <-> 'Rieger Lorenz'."""
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb or na == nb:
        return False
    pa, pb = na.split(), nb.split()
    if len(pa) != 2 or len(pb) != 2:
        return False
    if (pa[0] == 'elias' and pa[1] == 'pettersson') or (pb[0] == 'elias' and pb[1] == 'pettersson'):
        return False
    if len(pa[0]) < 4 or len(pb[0]) < 4 or not _first_names_match(pa[0], pb[0]):
        return False
    la, lb = pa[1], pb[1]
    return len(la) >= 5 and len(lb) >= 5 and la[0] == lb[0] and edit_distance_one(la, lb)


def initial_surname_match(a, b):
    """True when one name is a single-initial + surname ('D. Kulikov') matching a full name ('Dmitry Kulikov')
    with the exact same surname and starting letter. Only call inside uniqueness-checked grouping (name_groups)."""
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb or na == nb:
        return False
    pa, pb = na.split(), nb.split()
    if len(pa) < 2 or len(pb) < 2 or pa[1:] != pb[1:]:
        return False
    fa, fb = pa[0], pb[0]
    if len(fa) == 1 and len(fb) > 1:
        return fb.startswith(fa)
    if len(fb) == 1 and len(fa) > 1:
        return fa.startswith(fb)
    return False


def name_groups(items, compatible):
    """Join mutually compatible identities, leaving an ambiguous bridge on its own.

    Pass pregrouped items in one game/market/side/line. A missing team or jersey
    may attach to one identity, but cannot join two conflicting named players.
    """
    n = len(items)
    links = [set() for _ in items]
    for i, a in enumerate(items):
        for j in range(i + 1, n):
            if compatible(a, items[j]):
                links[i].add(j)
                links[j].add(i)
    ambiguous = []
    for near in links:
        peers = sorted(near)
        ambiguous.append(any(b not in links[a] for k, a in enumerate(peers) for b in peers[k + 1:]))
    remaining = set(range(n))
    for i in range(n):
        if i not in remaining:
            continue
        group = [i] if ambiguous[i] else [i, *sorted(j for j in links[i] & remaining if not ambiguous[j])]
        remaining.difference_update(group)
        yield [items[j] for j in group]


def display_name(*names):
    """Prefer a full first name over a single initial ('Dmitry Kulikov' > 'D. Kulikov'), a standard
    First Last over a 3-word middle-name expansion ('Sidney Crosby' > 'Sidney Patrick Crosby'),
    then diacritics (Stützle), then punctuation (J.T.), then the longer name (Mitchell).

    Team/jersey suffixes are stripped first so 'Adam Beckman (COL)' and 'Elias Nils Pettersson #25'
    display as the clean name.
    """
    opts = [split_name_suffix(n)[0] for n in names if str(n or '').strip()]
    opts = [o for o in opts if o]
    if not opts:
        return ''
    from collections import Counter
    counts = Counter(opts)
    normed_parts = [norm_name(o).split() for o in opts]
    two_word_fl = {(p[0], p[1]) for p in normed_parts if len(p) == 2}

    def score(n):
        p = norm_name(n).split()
        raw_toks = n.split()
        is_single_initial = len(p) >= 2 and len(p[0]) == 1
        is_middle_expansion = len(p) == 3 and (p[0], p[2]) in two_word_fl
        has_gen_suffix = len(raw_toks) >= 3 and raw_toks[-1].rstrip('.').lower() in pnames._GEN_SUFFIXES
        return (
            0 if is_single_initial else 1,
            0 if is_middle_expansion else 1,
            0 if has_gen_suffix else 1,
            sum(ord(c) > 127 for c in n),
            n.count('.'),
            len(n),
            counts[n],
            n,
        )
    shown = max(opts, key=score)
    shown = _CANONICAL_NAMES.get(norm_name(shown), shown)
    return pnames.display_spelling(shown)


# ------------------------------------------------------------------------------------------------ aggregation
def aggregate(quotes, roster=None):
    """quotes [{player, team, game, book, american, updated, pid?, position?}] -> one row per (game, player):
    {player, team, game, pid, position, books {book: american}, implied {book: p}, consensus, mean, raw_consensus,
    best {'book','american'}, n_books, updated}. Same-book duplicates keep the latest/higher price."""
    ri = RosterIndex(roster) if roster else None
    groups = {}
    for q in quotes or []:
        a = parse_american(q.get('american'))
        name, suffix_team = apply_name_suffix(q.get('player'))
        if a is None or not name:
            continue
        key = (q.get('game') or '', q.get('pid') or norm_name(name))
        g = groups.setdefault(key, {'player': name, 'team': q.get('team') or suffix_team or '', 'game': q.get('game') or '',
                                     'pid': q.get('pid') or '', 'position': q.get('position') or '', 'books': {}, 'updated': '',
                                     'ev_quotes': {}})
        b = book_name(q.get('book'))
        # EV uses each book's own latest quote and its own complementary price. Never infer a No price.
        stamp = str(q.get('updated') or '')
        evq = {'yes': a, 'no': parse_american(q.get('no_american_odds')), 'updated': stamp}
        previous = g['ev_quotes'].get(b)
        if b and (previous is None or stamp > previous['updated']):
            g['ev_quotes'][b] = evq
        elif b and stamp == previous['updated'] and evq != previous:
            # Conflicting same-time price: omit from the EV scanner, not the existing board.
            g['ev_quotes'][b] = {'yes': None, 'no': None, 'updated': stamp}
        if b not in g['books'] or decimal(a) > decimal(g['books'][b]):
            g['books'][b] = a
        g['updated'] = max(g['updated'], str(q.get('updated') or ''))
        g['player'] = display_name(g['player'], name) or g['player']
        g['team'] = g['team'] or q.get('team') or suffix_team or ''
        for k in ('pid', 'position'):
            g[k] = g[k] or q.get(k) or ''
    # Merge alias / unique initial+surname groups within each game (same safety rules as the Odds board).
    by_game_groups = {}
    for key, g in groups.items():
        by_game_groups.setdefault(g.get('game') or '', []).append((key, g))

    def _game_teams_of(glabel):
        parts = [p.strip() for p in str(glabel or '').split('@')]
        return tuple(team_names.canonical_abbr(p) or p.upper() for p in parts if p) if len(parts) == 2 else ()

    def _merge_two(root, g):
        root['player'] = display_name(root['player'], g['player']) or root['player']
        root['team'] = root['team'] or g['team']
        for k in ('pid', 'position'):
            root[k] = root[k] or g[k]
        root['updated'] = max(root['updated'], g['updated'])
        for b, a_price in g['books'].items():
            if b not in root['books'] or decimal(a_price) > decimal(root['books'][b]):
                root['books'][b] = a_price
        for b, evq in g['ev_quotes'].items():
            prev = root['ev_quotes'].get(b)
            if prev is None or evq['updated'] > prev['updated']:
                root['ev_quotes'][b] = evq
            elif evq['updated'] == prev['updated'] and evq != prev:
                root['ev_quotes'][b] = {'yes': None, 'no': None, 'updated': evq['updated']}

    def _agg_compatible(a, b):
        ga, gb = a[1], b[1]
        ta, tb = ga.get('team') or '', gb.get('team') or ''
        pa, pb = ga.get('pid') or '', gb.get('pid') or ''
        if ta and tb and ta != tb:
            return False
        if pa and pb and pa != pb:
            return False
        na, nb = ga.get('player') or '', gb.get('player') or ''
        if names_alias(na, nb):
            return True
        gt = _game_teams_of(ga.get('game') or gb.get('game'))
        if initial_surname_match(na, nb):
            return not (ri and ri.initial_ambiguous(na, nb, ta or tb, game_teams=gt))
        if ri:
            ra, rb = ri.resolve(na, ta, game_teams=gt), ri.resolve(nb, tb, game_teams=gt)
            if ra is not None and rb is not None:
                return _entry_id(ra) == _entry_id(rb)
        return surname_typo_match(na, nb)

    merged_groups = []
    for glabel, candidates in by_game_groups.items():
        gt = _game_teams_of(glabel)
        game_rows = []
        for cluster in name_groups(candidates, _agg_compatible):
            _, root = cluster[0]
            for _, g in cluster[1:]:
                _merge_two(root, g)
            game_rows.append(root)
        # Runtime guard: merge any remaining rows in the same game resolving to the same roster identity.
        if ri:
            by_rid = {}
            guarded = []
            for root in game_rows:
                entry = ri.resolve(root['player'], root.get('team') or '', game_teams=gt)
                if entry is not None:
                    rid = _entry_id(entry)
                    prev = by_rid.get(rid)
                    if prev is not None:
                        _merge_two(prev, root)
                        continue
                    by_rid[rid] = root
                    official = entry.get('name') or ''
                    if official and (norm_name(official) != norm_name(root['player']) or sum(ord(ch) > 127 for ch in official) >= sum(ord(ch) > 127 for ch in root['player'])):
                        root['player'] = official
                    if not root.get('team') and entry.get('team'):
                        root['team'] = entry['team']
                    if not root.get('pid') and entry.get('pid'):
                        root['pid'] = str(entry['pid'])
                    if not root.get('position') and entry.get('position'):
                        root['position'] = entry['position']
                guarded.append(root)
            game_rows = guarded
        merged_groups.extend(game_rows)
    rows = []
    for g in merged_groups:
        imp = {b: implied(a) for b, a in g['books'].items()}
        fair = [no_vig(p) for p in imp.values()]
        best_b = max(g['books'], key=lambda b: (decimal(g['books'][b]), b in BOOK_ORDER, b))
        rows.append({**g, 'books': dict(sorted(g['books'].items(), key=lambda kv: _book_rank(kv[0]))), 'implied': imp,
                     'consensus': statistics.median(fair), 'mean': statistics.fmean(fair),
                     'raw_consensus': statistics.median(imp.values()),
                     'best': {'book': best_b, 'american': g['books'][best_b]}, 'n_books': len(g['books'])})
    return rank(rows)


def _book_rank(b):
    return (BOOK_ORDER.index(b) if b in BOOK_ORDER else len(BOOK_ORDER), b)


def rank(rows, n=None):
    out = sorted(rows, key=lambda r: (-r['consensus'], -r['n_books'], -decimal(r['best']['american']), norm_name(r['player'])))
    return out[:n] if n else out


def by_game(rows, n=None):
    games = {}
    for r in rows:
        games.setdefault(r['game'], []).append(r)
    return {g: rank(v, n) for g, v in games.items()}


# ------------------------------------------------------------------------------------------------ slate mapping
class _TeamLookup(dict):
    """{lower-case team name: code} whose .get() also resolves any other spelling through team_names (V8.4)."""

    def get(self, key, default=None):
        hit = dict.get(self, key)
        return hit or team_names.canonical_abbr(key) or default


def slate_index(games, rankings):
    """Snapshot games + ranking rows -> lookups used to attach team / game / NHL id / position to provider names."""
    from home_leaders_v52 import TEAM_NAMES
    full = _TeamLookup({v.lower(): k for k, v in TEAM_NAMES.items()})   # V8.4: misses fall back to team_names (any spelling / code)
    gl = {}
    for g in games or []:
        a, h = str(g.get('Away') or ''), str(g.get('Home') or '')
        if a and h:
            gl[a] = gl[h] = f'{a} @ {h}'
    people = {}
    for r in rankings or []:
        t = str(r.get('Team') or '')
        shown = book_player_name(r.get('Player'), jersey=r.get('Jersey'), player_id=r.get('Player ID'), position=r.get('Position'))
        k = norm_name(shown)
        if not k:
            continue
        pid = r.get('Player ID')
        try:
            pid = str(int(float(pid)))
        except (TypeError, ValueError):
            pid = ''
        people.setdefault(k, []).append({'team': t, 'pid': pid, 'position': r.get('Position') or '', 'player': shown})
    return {'full': full, 'game_of': gl, 'people': people}


def _people_for(idx, name, teams=(), has_team=False):
    """Ranking rows matching name (norm_name, names_alias, or unique-surname roster identity) restricted to a game's teams."""
    people = idx.get('people') or {}
    n = norm_name(name)
    cands = list(people.get(n) or [])
    if not cands:
        cands = [c for k, rows in people.items() if names_alias(n, k) for c in rows]
    if not cands:
        parts = n.split()
        if len(parts) >= 2 and len(parts[0]) >= 4:
            first, surname = parts[0], parts[1:]
            same_sur = [c for k, rows in people.items() if k.split()[1:] == surname for c in rows]
            if teams:
                scoped = [c for c in same_sur if c['team'] in teams]
                same_sur = scoped or ([] if has_team else same_sur)
            ids = {c.get('pid') or (c.get('team'), c.get('player')) for c in same_sur}
            if len(ids) == 1:
                c = same_sur[0]
                cfirst = norm_name(c.get('player') or '').split()[0]
                if len(cfirst) >= 4 and cfirst[0] == first[0] and frozenset({first, cfirst}) not in GUARDED_FIRST_PAIRS and edit_distance_one(first, cfirst):
                    cands = [c]
    if teams:
        scoped = [c for c in cands if c['team'] in teams]
        cands = scoped or ([] if has_team else cands)
    seen, uniq = set(), []
    for c in cands:
        k = c.get('pid') or (c.get('team'), c.get('player'))
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def _attach(q, idx, teams=()):
    """Fill team / pid / position / game from the slate's ranking rows (name match, restricted to the game's teams)."""
    cands = _people_for(idx, q['player'], teams, has_team=bool(q.get('team')))
    if len(cands) == 1:
        c = cands[0]
        q.update(team=c['team'], pid=c['pid'], position=q.get('position') or c['position'])
    if not q.get('game') and q.get('team'):
        q['game'] = idx['game_of'].get(q['team'], '')
    return q


_QUOTES_MEMO = None


def _clone_quotes(rows):
    import copy
    return [{k: (v if v is None or isinstance(v, (str, int, float, bool)) else copy.deepcopy(v)) for k, v in q.items()}
            for q in rows]


def quotes_from_odds_api(df, idx):
    """V7.9 load time: bounded content-keyed memo (memo_v79) around the unchanged mapping below; app.py and Home's
    Numbers long-shot card mapped the same ~6,000 quotes to the slate on every rerun. Returns fresh copies."""
    global _QUOTES_MEMO
    import memo_v79
    if _QUOTES_MEMO is None:
        _QUOTES_MEMO = memo_v79.Memo(size=4)
    if df is None or getattr(df, 'empty', True):
        return []
    ev_no = getattr(df, 'attrs', {}).get('ev_no_prices') or {}
    key = (memo_v79.frame_digest(df), memo_v79.value_digest(idx), memo_v79.value_digest(dict(ev_no)))
    return _QUOTES_MEMO.get(key, lambda: _quotes_from_odds_api(df, idx), clone=_clone_quotes)


def _quotes_from_odds_api(df, idx):
    out = []
    if df is None or getattr(df, 'empty', True):
        return out
    from odds_api_v45 import ev_quote_key
    ev_no = df.attrs.get('ev_no_prices') or {}
    for r in df.to_dict('records'):
        if str(r.get('market') or '') != MARKET or str(r.get('selection') or '').strip().lower() != 'yes':
            continue
        a, h = idx['full'].get(str(r.get('away_team') or '').lower()), idx['full'].get(str(r.get('home_team') or '').lower())
        game = f'{a} @ {h}' if a and h else ''
        if a and h and idx['game_of'] and game not in set(idx['game_of'].values()):
            continue   # an event that is not on this slate (another day)
        _, suffix_team = apply_name_suffix(r.get('player'), r.get('team'))
        name = book_player_name(r.get('player'), player_id=r.get('player_id'))
        out.append(_attach({'player': name, 'team': suffix_team, 'game': game, 'book': r.get('sportsbook'),
                             'american': r.get('american_odds'), 'no_american_odds': ev_no.get(ev_quote_key(r)),
                             'updated': r.get('updated_at')}, idx, (a, h) if a else ()))
    return out


def fetch_espn(day, idx, getter=None, timeout=12, workers=6):
    """Free ESPN DraftKings anytime props for ``day`` (YYYY-MM-DD) -> (quotes, warnings). Never raises."""
    import requests
    get = getter or requests.get
    warnings = []

    def j(url):
        try:
            r = get(url, timeout=timeout, headers={'User-Agent': 'NullsPlaybook/5.9'})
            if getattr(r, 'status_code', 200) != 200:
                return None
            return r.json()
        except Exception:   # offline / blocked / malformed: degrade to no data
            return None
    sb = j(ESPN_SB.format(str(day).replace('-', '')))
    events = []
    for e in (sb or {}).get('events') or []:
        try:
            c = e['competitions'][0]
            t = {x['homeAway']: x['team'] for x in c['competitors']}
            ab = {k: team_names.code_or_raw(v.get('abbreviation')) for k, v in t.items()}
            events.append({'id': str(e['id']), 'away': ab['away'], 'home': ab['home'],
                           'team_ids': {str(v['id']): ab[k] for k, v in t.items() if v.get('id')}})
        except (KeyError, IndexError, TypeError, AttributeError):
            continue
    if not events:
        return [], (['ESPN scoreboard unavailable'] if sb is None else [])
    team_ids = {k: v for e in events for k, v in e['team_ids'].items()}
    with ThreadPoolExecutor(workers) as ex:
        props = list(ex.map(lambda e: j(ESPN_PROPS.format(e['id'])), events))
        rosters = dict(zip(team_ids, ex.map(lambda t: j(ESPN_ROSTER.format(t)), team_ids)))
    ath = {}
    for tid, ro in rosters.items():
        for grp in (ro or {}).get('athletes') or []:
            for a in (grp.get('items') if isinstance(grp, dict) else None) or []:
                if isinstance(a, dict) and a.get('id'):
                    ath[str(a['id'])] = {'name': a.get('fullName') or a.get('displayName'), 'team': team_ids[tid],
                                         'position': (a.get('position') or {}).get('abbreviation', '')}
    out = []
    for e, pb in zip(events, props):
        if pb is None:
            warnings.append(f"{e['away']} @ {e['home']}: no props")
            continue
        for it in pb.get('items') or []:
            try:
                if (it.get('type') or {}).get('name') != 'Anytime Goalscorer':
                    continue
                aid = re.search(r'/athletes/(\d+)', it['athlete']['$ref']).group(1)
            except (KeyError, AttributeError, TypeError):
                continue
            a = ath.get(aid)
            if not a or not a.get('name'):
                continue   # athlete not on either listed roster: unidentifiable, skipped
            out.append(_attach({'player': book_player_name(a['name'], position=a['position']), 'team': a['team'], 'game': f"{e['away']} @ {e['home']}", 'book': 'DraftKings',
                                'american': ((it.get('odds') or {}).get('american') or {}).get('value'),
                                'updated': it.get('lastUpdated') or '', 'position': a['position']}, idx, (e['away'], e['home'])))
    return out, warnings


def load(day, games, rankings, api_quotes=None, espn_fetch=None, now=None):
    """Source order PropLine -> ESPN (DraftKings) -> nothing. ``espn_fetch(day, idx)`` returns (quotes, warnings)
    (the app passes a cached wrapper). Returns {source, rows, fetched_at, updated, books, warnings, demo: False}."""
    now = now or datetime.now(timezone.utc)
    idx = slate_index(games, rankings)
    base = {'day': day, 'fetched_at': now.isoformat(timespec='seconds'), 'demo': False, 'warnings': []}
    q = quotes_from_odds_api(api_quotes, idx)
    if q:
        return _done({**base, 'source': SOURCE_API}, q, roster=rankings)
    try:
        q, w = (espn_fetch or (lambda d, i: fetch_espn(d, i)))(day, idx)
    except Exception as exc:   # pragma: no cover - fetch_espn never raises; a wrapper might
        q, w = [], [f'ESPN: {type(exc).__name__}']
    base['warnings'] = list(w or [])
    if q:
        return _done({**base, 'source': SOURCE_ESPN}, q, roster=rankings)
    return {**base, 'source': None, 'rows': [], 'updated': '', 'books': []}


def _done(d, quotes, roster=None):
    rows = aggregate(quotes, roster=roster)
    return {**d, 'rows': rows, 'updated': max((r['updated'] for r in rows), default=''),
            'books': sorted({b for r in rows for b in r['books']}, key=_book_rank)}


# ------------------------------------------------------------------------------------------------ HTML (shared by Home + Odds)
def _when(iso):
    try:
        t = datetime.fromisoformat(str(iso).replace('Z', '+00:00'))
    except ValueError:
        return ''
    # Provider timestamps are UTC when they omit an offset.
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    t = t.astimezone(ZoneInfo('America/New_York'))
    return f"{t:%b} {t.day}, {t.hour % 12 or 12}:{t.minute:02d} {t:%p} ET"


def _row(i, r, *, show_books=True):
    import position_badge_v59 as pb
    e = _html.escape
    books = ' '.join(f'<span class="os-b{" best" if b == r["best"]["book"] else ""}" title="{e(b)}: implied {r["implied"][b] * 100:.1f}%">'
                     f'{e(BOOK_SHORT.get(b, b))} {e(price_label(a))}</span>' for b, a in r['books'].items()) if show_books else ''
    book_row = f'<div class="os-bk">{books}</div>' if show_books else ''
    best = (f'<small>best {e(price_label(r["best"]["american"]))} {e(BOOK_SHORT.get(r["best"]["book"], r["best"]["book"]))}</small>'
            if show_books else '')
    return (f'<li class="os-r"><span class="os-i">{i}</span><div class="os-id"><b>{e(r["player"])}{pb.goalie_badge(r.get("position"))}</b>'
            f'<small>{e(r["team"] or "—")} · {e(r["game"] or "game ?")}</small>{book_row}</div>'
            f'<div class="os-p" title="Raw implied (median) {r["raw_consensus"] * 100:.1f}% · mean no-vig {r["mean"] * 100:.1f}%">'
            f'<b>{r["consensus"] * 100:.0f}%</b>{best}</div></li>')


def _source_label(data):
    books = data.get('books') or []
    suffix = f' · {len(books)} books' if len(books) > 1 else f' · {books[0]} only' if books else ''
    return str(data.get('source') or 'Sportsbook prices') + suffix


def compact_html(data):
    """Odds-only slate preview; full prices, timestamps and all games live below the board."""
    e = _html.escape
    rows = (data or {}).get('rows') or []
    head = '<h3>Projected scorers (odds)</h3>'
    if not rows:
        return f'<section class="sec v59-os os-compact">{head}<p>No sportsbook anytime-goal prices available.</p></section>'
    items = ''.join(f'<li><strong>{e(r["player"])}</strong><b>{r["consensus"] * 100:.0f}%</b></li>'
                    for r in rank(rows, 3))
    return (f'<section class="sec v59-os os-compact">{head}'
            f'<p>Estimated anytime-goal chance from the odds · {e(_source_label(data))}</p>'
            f'<ol aria-label="Top estimated anytime goal chances">{items}</ol></section>')


def section_html(data, limit=10, per_game=True, hint='', heading='Projected scorers (odds)', *, show_explainer=True, show_books=True):
    """Projected scorers (odds) card. ``limit`` slate-wide rows; ``per_game`` adds tap-to-open per-game lists (Odds tab).
    Home hides book-by-book prices and explanatory copy."""
    e = _html.escape
    intro = ('<p>Anytime-goal prices from sportsbooks → no-vig chance · market view only, not the model</p>'
             if show_explainer else '')
    head = f'<div class="sh"><h3>{e(heading)}</h3>{intro}</div>'
    rows = (data or {}).get('rows') or []
    if not rows:
        why = 'No sportsbook anytime-goal prices are available right now (no PROPLINE_API_KEY configured and the free DraftKings feed returned nothing).'
        if (data or {}).get('source') is None and (data or {}).get('warnings'):
            why += ' ' + e('; '.join(data['warnings'][:2]))
        return f'<section class="sec v59-os empty">{head}<div class="os-empty">{e(why)}</div></section>'
    src = e(_source_label(data))
    meta = (f'<p class="os-src"><span class="os-tag">{src}</span> prices updated {e(_when(data["updated"]) or "—")} · '
            f'fetched {e(_when(data["fetched_at"]))}</p>')
    top = ''.join(_row(i, r, show_books=show_books) for i, r in enumerate(rank(rows, limit), 1)) if limit != 0 else ''
    games = ''
    if per_game:
        for g, rs in by_game(rows).items():
            games += (f'<details class="os-g"><summary>{e(g or "Unmatched game")} <small>{len(rs)} players</small></summary>'
                      f'<ol class="os-l">{"".join(_row(i, r, show_books=show_books) for i, r in enumerate(rs, 1))}</ol></details>')
    hint_html = f'<p class="os-hint">{e(hint)}</p>' if hint else ''
    note = f'<p class="os-note">{e(METHOD_NOTE)}</p>' if show_explainer else ''
    return f'<section class="sec v59-os">{head}{meta}<ol class="os-l">{top}</ol>{games}{hint_html}{note}</section>'

