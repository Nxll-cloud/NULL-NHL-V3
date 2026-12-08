"""Numbers tab Universal Day display uses month + day + yearSum (not the YYYYMMDD digit shortcut)."""
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import daily_patterns_v60 as dp
import numbers_v58_ui as nv
from numerology_v48 import universal_day
from ui_theme_v53 import eastern_today

ET = ZoneInfo('America/New_York')


def test_dec_1_2026_is_23_over_5_not_14():
    day = '2026-12-01'
    assert dp.universal_day_label(day) == nv.universal_day_label(day) == '23/5'
    assert dp.universal_day_derivation(day) == '12 + 1 + 10 = 23/5'
    assert dict(dp.compute(day)['breakdown'])['Universal Day'] == '23/5'
    assert universal_day(day) == 5  # DAY-match digit unchanged; 14->5 was the old shortcut compound
    html = nv.tonight_strip(day, universal_day(day), [])
    assert '<strong class="big">23/5</strong>' in html
    assert '12 + 1 + 10 = 23/5' in html
    assert '2+0+2+6+1+2+0+1' not in html and '14 → 5' not in html
    assert 'name reduces to <b>5</b>' in html
    assert '2026-12-01' in html


def test_known_chains_including_nov22_43_over_7():
    cases = {
        '2026-11-09': ('30/3', '11 + 9 + 10 = 30/3', 3),
        '2026-11-17': ('38/11/2', '11 + 17 + 10 = 38/11/2', 2),
        '2026-11-22': ('43/7', '11 + 22 + 10 = 43/7', 7),  # 11+22+2+0+2+6 = 43/7
        '2026-11-30': ('51/6', '11 + 30 + 10 = 51/6', 6),
        '2026-10-23': ('43/7', '10 + 23 + 10 = 43/7', 7),
        '2026-03-09': ('22/4', '3 + 9 + 10 = 22/4', 4),   # 22 kept in the chain
        '2027-01-05': ('17/8', '1 + 5 + 11 = 17/8', 8),   # year rolls to 2+0+2+7=11
        '2026-12-31': ('53/8', '12 + 31 + 10 = 53/8', 8),
        '2027-01-01': ('13/4', '1 + 1 + 11 = 13/4', 4),
        '2028-02-29': ('43/7', '2 + 29 + 12 = 43/7', 7),  # leap day; yearSum 12
        date(2026, 12, 1): ('23/5', '12 + 1 + 10 = 23/5', 5),
    }
    for d, (label, deriv, root) in cases.items():
        assert dp.universal_day_label(d) == label
        assert dp.universal_day_derivation(d) == deriv
        assert dp.universal_day_parts(d)[2][-1] == root == universal_day(d if isinstance(d, str) else d.isoformat())
        html = nv.tonight_strip(d if isinstance(d, str) else d.isoformat(), root, [])
        assert f'<strong class="big">{label}</strong>' in html and deriv in html
        assert f'name reduces to <b>{root}</b>' in html


def test_chain_final_digit_matches_v48_for_a_year():
    d = date(2026, 1, 1)
    while d.year == 2026:
        iso = d.isoformat()
        assert dp.universal_day_parts(iso)[2][-1] == universal_day(iso)
        d = date.fromordinal(d.toordinal() + 1)


def test_eastern_today_does_not_roll_on_utc_evening_of_dec_1():
    # 4:41pm ET Dec 1 = 21:41 UTC Dec 1; 11:30pm ET Dec 1 = 04:30 UTC Dec 2.
    assert eastern_today(datetime(2026, 12, 1, 16, 41, tzinfo=ET)) == date(2026, 12, 1)
    assert eastern_today(datetime(2026, 12, 1, 21, 41, tzinfo=timezone.utc)) == date(2026, 12, 1)
    assert eastern_today(datetime(2026, 12, 1, 23, 30, tzinfo=ET)) == date(2026, 12, 1)
    assert eastern_today(datetime(2026, 12, 2, 4, 30, tzinfo=timezone.utc)) == date(2026, 12, 1)
    assert eastern_today(datetime(2026, 12, 2, 0, 30, tzinfo=ET)) == date(2026, 12, 2)
    assert eastern_today(datetime(2026, 12, 2, 5, 30, tzinfo=timezone.utc)) == date(2026, 12, 2)
    # Calculation itself is a function of the slate date, not of now().
    assert dp.universal_day_label(eastern_today(datetime(2026, 12, 2, 4, 30, tzinfo=timezone.utc))) == '23/5'


def test_numbers_tab_header_and_help_use_the_chain():
    src = Path('tabs/numbers.py').read_text()
    assert "ui.day_banner(np_day,_day_num,note=_num_day_note)" in src
    assert "ui.day_banner(np_day,num_universal_day(np_day))" in Path('tabs/home.py').read_text()
    assert "st.subheader('Universal Day')" not in src
    assert "f'Universal day {_day_num}'" not in src
    assert '12 + 1 + 10 = 23/5' in src
    assert 'sum every digit of YYYY-MM-DD' not in src
    assert '_day_num=num_universal_day(np_day)' in src  # DAY-match digit still the final root
