"""Recreational player/team/arena numerical matching, never scoring probabilities."""
import math
import pandas as pd
from numerology_v48 import gematria, universal_day
import jersey_v61 as _jy
import lifepath_v61 as _lp
from daily_patterns_v60 import numbers_for as _day_numbers

METHODS=(('ordinal_root','English'),('reduction_root','Reduction'),('reverse_root','Reverse'))  # display order (all three digits)
# The three digits are not independent: Reduction always equals English (both are the name total reduced mod 9), and
# Reverse mirrors English (English + Reverse always reduces to 9, e.g. 7 <-> 2, 3 <-> 6). So a name carries ONE digit.
# Scoring counts that digit once per target and only through English (== Reduction): a Reverse "day hit" is really a
# different English digit (9 - d), so counting it doubled the day-match odds (2/9 instead of 1/9) and over-filled the
# hot tier. Vs a team or arena name Reverse agrees whenever English does, so English is the only comparison there too.
DAY_METHODS=(('ordinal_root','English'),)
NAME_METHODS=(('ordinal_root','English'),)

def _first_hit(values, target, methods):
    """[label] of the first cipher whose digit equals the target (each name digit counts once), else []."""
    if not target:
        return []
    return next(([label] for field,label in methods if values[field]==target[field]), [])

def target_rows(ranked, team, team_name, arena, day):
    """Rank named, ID-distinct roster members using reproducible numerical coincidences."""
    if ranked is None or ranked.empty or not {'Player','Team'}.issubset(ranked.columns):
        return []
    subset=ranked[ranked['Team'].astype(str).str.upper().eq(str(team).upper())]
    day_root=universal_day(day)
    team_values=gematria(team_name)
    arena_values=gematria(arena) if arena else None
    out=[]; seen=set()
    jersey_numbers=_day_numbers(day)  # t201: raw jersey vs this date's daily pattern numbers (additive signal)
    for _,row in subset.iterrows():
        name=str(row.get('Player','')).strip()
        if not name or name.lower()=='nan': continue
        raw_id=row.get('Player ID','')
        try: player_id=str(int(float(raw_id))) if pd.notna(raw_id) else ''
        except (ValueError,TypeError,OverflowError): player_id=''
        key=player_id or (str(team).upper(),name.casefold())
        if key in seen: continue
        seen.add(key)
        values=gematria(name)
        day_matches=_first_hit(values,{f:day_root for f,_ in DAY_METHODS},DAY_METHODS)
        team_matches=_first_hit(values,team_values if team_values['letters'] else None,NAME_METHODS)
        arena_matches=_first_hit(values,arena_values if arena_values and arena_values['letters'] else None,NAME_METHODS)
        # Match counts are descriptive only, not estimated probabilities.
        total=len(day_matches)+len(team_matches)+len(arena_matches)
        try: form=float(row.get('V3.2 Adjusted Index'))
        except (ValueError,TypeError): form=float('nan')
        form_known=math.isfinite(form)
        if not form_known: form=0.0  # V5.3: NaN would break sorting and display
        shot_rate=None  # V5.9: shots per game, last 5 (last 10 fallback); None when missing. TOP PICK tie-break only
        for _col in ('Shots/G L5','Shots/G L10'):
            try: _v=float(row.get(_col))
            except (ValueError,TypeError): continue
            if math.isfinite(_v): shot_rate=_v; break
        out.append({'player':name,'player_id':player_id,'team':team,'number':values['ordinal_root'],
                    'day':day_matches,'team_matches':team_matches,'arena_matches':arena_matches,
                    'matches':total,'form':form,'form_known':form_known,'shot_rate':shot_rate,'values':values,
                    # raw cipher totals before the one-digit reduction: unique-ish per name, shown and used for ties
                    'eng_total':values['ordinal'],'rev_total':values['reverse'],'letters':values['letters'],
                    # t201: raw sweater number (None when unknown) + hit vs the date's pattern numbers; 'matches' stays name-only
                    'jersey':_jy.norm(row.get('Jersey')),
                    'jersey_hit':[_jy.label(row.get('Jersey'))] if _jy.hit(row.get('Jersey'),jersey_numbers) else [],
                    # t209: birthdate + Life Path chain (display/overlay only; never in 'matches', threat or sorting)
                    'birth_date':_lp.norm_date(row.get(_lp.COLUMN)),'life_path':_lp.chain(row.get(_lp.COLUMN))})
    out.sort(key=lambda x:(-x['matches'],-len(x['day']),-len(x['arena_matches']),-x['form'],x['player']))
    return out

_SLATE_MEMO=None

def slate_targets(analyses, ranked, day):
    """V7.9 load time: bounded content-keyed memo (memo_v79) around _slate_targets. Home, the Numbers tab and the
    numerology overlay rebuilt the same slate's targets several times per rerun; callers get deep copies."""
    global _SLATE_MEMO
    import memo_v79
    if _SLATE_MEMO is None:
        _SLATE_MEMO=memo_v79.Memo(size=6)
    key=(memo_v79.frame_digest(ranked) if isinstance(ranked,pd.DataFrame) else None,
         memo_v79.value_digest(analyses),f'{type(day).__name__}:{day!r}')
    return _SLATE_MEMO.get(key,lambda:_slate_targets(analyses,ranked,day))

def _slate_targets(analyses, ranked, day):
    return [{'game':g,'away_targets':target_rows(ranked,g['away'],g['away_name'],g['arena'],day),
             'home_targets':target_rows(ranked,g['home'],g['home_name'],g['arena'],day)} for g in analyses]
