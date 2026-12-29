"""V8.3: one canonical player-name module for Null's Playbook / EdgeLab.

Two jobs, one lookup table:

* ``canonical_display(name)`` -- display-safe name. Trims whitespace, strips a trailing team / jersey suffix
  ('(OTT)', '#18'), flips 'Last, First', and maps known source spellings (book / ESPN ASCII spellings, German 'ue'
  transliterations, voice-dictation mishearings) to the official NHL spelling. Names not in the lookup table are
  returned exactly as cleaned, so no other player's spelling or accents change.
* ``match_key(name)`` -- matching key: suffix cleanup, diacritic folding, case folding, punctuation cleanup and
  lookup-table resolution, so 'Tim Stützle', 'Tim Stutzle', 'Stutzle, Tim' and 'Tim Stetson' all key the same.

The lookup table and the key normalizer previously lived in odds_scorers_v59; they were moved here unchanged and
odds_scorers_v59 now delegates to this module (same results, same bounded lru_cache sizes).
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# Full-name aliases observed in sportsbook feeds (moved unchanged from odds_scorers_v59); do not rewrite other
# players' first names just because they use a different transliteration.
NAME_VARIANTS = {
    'brandt clark': 'brandt clarke',
    'brandt brandt clark': 'brandt clarke',
    'brandt brandt clarke': 'brandt clarke',
    'jake trouba': 'jacob trouba',
    'jake truba': 'jacob trouba',
    'jacob truba': 'jacob trouba',
    'theodore blueger': 'teddy blueger',
    'theodores blueger': 'teddy blueger',
    'teodors blugers': 'teddy blueger',
    'teodors blueger': 'teddy blueger',
    'nicholas paul': 'nick paul',
    'dmitry voronkov': 'dmitri voronkov',
    'janis moser': 'jj moser',
    'janis jerome moser': 'jj moser',
    'anton silayev': 'anton silaev',
    'arseny gritsiuk': 'arseny gritsyuk',
    'arseni gritsyuk': 'arseny gritsyuk',
    'arseni gritsiuk': 'arseny gritsyuk',
    'alexey protas': 'aliaksei protas',
    'alexei protas': 'aliaksei protas',
    'aleksey protas': 'aliaksei protas',
    'aleksei protas': 'aliaksei protas',
    'aliaksey protas': 'aliaksei protas',
    'elias pettersson nils': 'elias nils pettersson',
    # V8.3: Tim Stuetzle (Ottawa). Official NHL spelling 'Tim Stützle' (api-web.nhle.com player 8482116:
    # firstName.default 'Tim', lastName.default 'Stützle'). ESPN / sportsbooks send the ASCII 'Tim Stutzle';
    # 'Stuetzle' is the German transliteration; 'Tim Stetson' is a voice-dictation mishearing.
    'tim stuetzle': 'tim stutzle',
    'tim stutzel': 'tim stutzle',
    'tim stetson': 'tim stutzle',
    # Odds-board duplicates observed on the live PropLine slate (2026-12-28).
    # Dmitri/Dmitry is NOT a general alias (see test_voronkov); only Kulikov.
    # Max/Maxwell is not merged by the 4-letter prefix rule; only Crozier.
    # 'Charle Edouard D Astous' splits the surname because the apostrophe was sent as a space.
    'dmitri kulikov': 'dmitry kulikov',
    'maxwell crozier': 'max crozier',
    'charles edouard dastous': 'charle edouard dastous',
    'charle edouard d astous': 'charle edouard dastous',
    'charles edouard d astous': 'charle edouard dastous',
    # Odds-board duplicates observed on live PropLine (2026-12-29) where a general rule would be unsafe:
    # Cyrillic/Finnish transliterations, player-specific nickname (Mackie), and sportsbook surname typos.
    'artyom zub': 'artem zub',
    'vitaly pinchuk': 'vitali pinchuk',
    'alexander kaskimaki': 'aleksanteri kaskimaki',
    'arseniy gritsyuk': 'arseny gritsyuk',
    'arseniy gritsiuk': 'arseny gritsyuk',
    'dimitri simashev': 'dmitri simashev',
    'dmitriy simashev': 'dmitri simashev',
    'dmitry simashev': 'dmitri simashev',
    'matthew samoskevich': 'mackie samoskevich',
    'anton frundell': 'anton frondell',
    'kaedan korcak': 'kaedan korczak',
}

# Matching key -> official display spelling (moved from odds_scorers_v59, plus Tim Stützle).
CANONICAL_NAMES = {
    'brandt clarke': 'Brandt Clarke',
    'jacob trouba': 'Jacob Trouba', 'teddy blueger': 'Teddy Blueger', 'nick paul': 'Nick Paul',
    'dmitri voronkov': 'Dmitri Voronkov', 'jj moser': 'J.J. Moser',
    'anton silaev': 'Anton Silaev', 'arseny gritsyuk': 'Arseny Gritsyuk',
    'aliaksei protas': 'Aliaksei Protas', 'elias nils pettersson': 'Elias Nils Pettersson',
    'tim stutzle': 'Tim Stützle',
    'dmitry kulikov': 'Dmitry Kulikov',
    'max crozier': 'Max Crozier',
    'charle edouard dastous': "Charle-Edouard D'Astous",
    'artem zub': 'Artem Zub',
    'vitali pinchuk': 'Vitali Pinchuk',
    'aleksanteri kaskimaki': 'Aleksanteri Kaskimaki',
    'dmitri simashev': 'Dmitri Simashev',
    'mackie samoskevich': 'Mackie Samoskevich',
    'anton frondell': 'Anton Frondell',
    'kaedan korczak': 'Kaedan Korczak',
}

# Official NHL spellings this module guarantees for display (canonical form per player ID).
OFFICIAL_BY_ID = {8482116: 'Tim Stützle'}

_TRANSLATE = str.maketrans({
    '’': "'", '‘': "'", '‐': '-', '‑': '-', 'Ł': 'L', 'ł': 'l', 'Ø': 'O', 'ø': 'o',
    'Æ': 'AE', 'æ': 'ae', 'Œ': 'OE', 'œ': 'oe', 'ß': 'ss', 'Đ': 'D', 'đ': 'd', 'Ð': 'D', 'ð': 'd',
})
_GEN_SUFFIXES = frozenset({'jr', 'sr', 'ii', 'iii', 'iv', 'v'})


def _clean(name):
    """Suffix-stripped, 'Last, First'-flipped name, via odds_scorers_v59.parse_name_suffix (lazy import: that module
    imports this one)."""
    import odds_scorers_v59 as oddsc
    return oddsc.split_name_suffix(name)[0]


def _key_of_clean(s):
    s = s.translate(_TRANSLATE)
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    # Collapse spaced initials (J. T. Miller / J T Miller) without consuming the surname.
    s = re.sub(r'^([a-z])\.?\s+([a-z])\.?(?=\s+\S)', r'\1\2', s)
    s = re.sub(r'[^a-z ]', '', s.replace('-', ' '))
    parts = s.split()
    # Strip trailing generational suffixes (Jr., Sr., II, III, IV) only when a full First + Last precedes them,
    # so standalone 'Smith, Jr.' keeps its key and display unchanged.
    if len(parts) >= 3 and parts[-1] in _GEN_SUFFIXES:
        parts = parts[:-1]
    key = ' '.join(parts)
    return NAME_VARIANTS.get(key, key)


def _match_key(n):
    return _key_of_clean(_clean(n))


@lru_cache(maxsize=16384)   # bounded, like the V7.9 name caches
def _match_key_str(n):
    return _match_key(n)


def match_key(n):
    """Normalized matching key for a player name (identical to odds_scorers_v59.norm_name)."""
    if isinstance(n, str):
        return _match_key_str(n)
    return _match_key(n)


def resolve_key(key):
    """Apply the lookup table to an already-normalized key from another normalizer (storylines / EdgeLab keys)."""
    return NAME_VARIANTS.get(key, key) if isinstance(key, str) else key


def fold_key(value):
    """storylines_v58.norm-style key (NFKD, ASCII, lowercase, non-alphanumerics -> space) + lookup resolution."""
    s = str(value or '').translate(_TRANSLATE)
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    return resolve_key(re.sub(r'[^a-z0-9]+', ' ', s).strip())


def _canonical_display(name):
    clean = _clean(name)
    if not clean:
        return clean
    return CANONICAL_NAMES.get(_key_of_clean(clean), clean)


@lru_cache(maxsize=16384)   # bounded
def _canonical_display_str(name):
    return _canonical_display(name)


def canonical_display(name):
    """Display-safe canonical name. Only lookup-table players are respelled; every other name is returned as
    cleaned (suffixes stripped, 'Last, First' flipped), keeping its own spelling and accents."""
    if isinstance(name, str):
        return _canonical_display_str(name)
    if name is None:
        return ''
    return _canonical_display(name)


# Keys whose display spelling this module respells on paths that previously showed the source spelling
# (book_player_name and frozen snapshot rows). Only Tim Stützle: the other lookup entries keep their existing
# display behaviour there, so no other player's displayed name changes.
DISPLAY_RESPELL_KEYS = frozenset({'tim stutzle'})


def _display_spelling(name):
    clean = _clean(name)
    if not clean:
        return clean if isinstance(name, str) else ('' if name is None else clean)
    key = _key_of_clean(clean)
    return CANONICAL_NAMES[key] if key in DISPLAY_RESPELL_KEYS else clean


@lru_cache(maxsize=16384)   # bounded
def _display_spelling_str(name):
    return _display_spelling(name)


def display_spelling(name):
    """Cleaned name with only Tim Stützle's variants respelled to the official 'Tim Stützle'."""
    if isinstance(name, str):
        return _display_spelling_str(name)
    return _display_spelling(name)


def canonical_for_id(player_id, fallback=''):
    """Official spelling for a known NHL player ID, else canonical_display(fallback)."""
    try:
        pid = int(float(player_id))
    except (TypeError, ValueError):
        pid = None
    return OFFICIAL_BY_ID.get(pid) or canonical_display(fallback)


def cache_info():
    return {'match_key': _match_key_str.cache_info(), 'canonical_display': _canonical_display_str.cache_info()}
