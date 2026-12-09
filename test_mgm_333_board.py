import odds_board_v61 as ob


def row(name, prices, kind='prop'):
    return {'game_key': 'g', 'away': 'CAR', 'home': 'NYR', 'start': '', 'kind': kind,
            'label': name, 'market': 'Anytime goal', 'order': 0, 'prices': prices,
            'sources': {}, 'n': len(prices), 'best': set(), 'state': 'pre'}


def test_highlight_and_filter_exact_betmgm_player_price_only():
    rows = [row('A Match', {'BetMGM':333,'DraftKings':370}),
            row('Another Match', {'BetMGM':333,'FanDuel':280}),
            row('Other book only', {'BetMGM':330,'DraftKings':333}),
            row('Wrong side', {'BetMGM':-333}),
            row('Game line', {'BetMGM':333}, kind='line')]
    h = ob.table_html(rows,['BetMGM','FanDuel','DraftKings'])
    assert h.count('obd-mgm333-price') == 2
    assert h.count('<span class="obd-mgm333">BetMGM +333</span>') == 2
    assert ob.filter_rows(rows, ob.MGM_333_FILTER) == rows[:2]
    assert 'obd-mgm333-price' not in ob.table_html(rows, ['DraftKings'])
