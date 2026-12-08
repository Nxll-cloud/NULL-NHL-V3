from html.parser import HTMLParser

import pandas as pd

import matchup_display as display
from v54_testkit import run_app


class Cards(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.summary = []
        self.cards = []
        self.reading_summary = False
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        if tag == 'section' and 'mc-goalie' in dict(attrs).get('class', '').split():
            self.cards.append(dict(attrs))
        if tag == 'header':
            self.reading_summary = True

    def handle_endtag(self, tag):
        if tag == 'header':
            self.reading_summary = False

    def handle_data(self, data):
        if self.reading_summary:
            self.summary.append(data)


def test_goals_allowed_summary_and_player_details_are_visible():
    summary = {'Team': 'VAN', 'GA': 133, 'Goalies': 2, 'GAA': 4.19, 'Tone': 'opportunity'}
    rows = [{'Goalie': 'Actual Club Goalie', 'GA': 20, 'GP': 12, 'GS': 11, 'GAA': 2.20, 'SV%': .910}]
    rendered = display.goalie_card(summary, rows, '<span>Actual Opposing Shooter</span>')
    cards = Cards(rendered)
    assert len(cards.cards) == 1 and '<details' not in rendered and '<summary' not in rendered
    summary_text = ' '.join(cards.summary)
    for x in ('Vancouver Canucks', 'Leaky Opportunity', '133 GA', '4.19 GAA'):
        assert x in summary_text
    for x in ('Actual Club Goalie', 'Actual Opposing Shooter'):
        assert x not in summary_text and x in rendered


def test_player_badges_use_source_identity_not_name_and_never_guess():
    records = pd.DataFrame([
        {'Team': 'VAN', 'Player ID': 8480011, 'Position': 'C', 'Jersey': 40, 'Player': 'Elias Pettersson'},
        {'Team': 'VAN', 'Player ID': 8480012, 'Position': 'D', 'Jersey': 25, 'Player': 'Elias Pettersson'},
    ])
    metadata = display.player_metadata(records)
    first = display.player_label({'player': 'Elias Pettersson', 'player_id': 8480011}, 'VAN', metadata)
    second = display.player_label({'player': 'Elias Pettersson', 'player_id': 8480012}, 'VAN', metadata)
    unknown = display.player_label({'player': 'Elias Pettersson'}, 'VAN', metadata)
    assert '#40' in first and 'title="Center"' in first and '#25' not in first
    assert '#25' in second and 'title="Defenseman"' in second and '#40' not in second
    assert 'mc-player-meta' not in unknown


def test_real_app_matchup_game_uses_visible_cards_and_full_player_name(monkeypatch, tmp_path):
    at = run_app(monkeypatch, tmp_path, session={'v54_mc_game': '2026020154'})
    assert not at.exception
    blocks = [x.value for x in at.tabs[1].markdown]
    page = ' '.join(blocks)
    cards = [card for block in blocks if block.startswith('<div class="gtgrid np-gk-grid') for card in Cards(block).cards]
    assert len(cards) == 2
    assert not any('<details' in block for block in blocks if block.startswith('<div class="gtgrid np-gk-grid'))
    assert 'Confirmed starter' in page and 'Michael DiPietro' in page
    assert 'mc-target-grid' in page and 'David Pastrnak' in page and 'mc-position' in page


def test_top_game_threat_is_single_best_rank_not_per_goalie_or_by_name():
    first = {'team':'TBL', 'pid':8476453, 'name':'Nikita Kucherov', 'rank':1, 'p_next':.18}
    second = {'team':'CBJ', 'pid':8482705, 'name':'Dmitri Voronkov', 'rank':2, 'p_next':.16}
    no_score = {'team':'CBJ', 'pid':8476393, 'name':'No verified score', 'rank':1, 'p_next':float('nan')}
    view = {'threats': {'TBL':[no_score, second], 'CBJ':[first]}, 'basis':'pregame prior (game over)'}
    assert display.game_top_threat(view) == first
    assert display.game_top_threat({**view, 'highlight_unavailable': True}) is None
    assert display.game_top_threat({'threats': {'TBL':[no_score]}}) is None
    game = {'away':'TBL', 'home':'CBJ', 'key':'2026020001'}
    html = display.top_threat_card(game, view, {}, '20262027')
    assert html.count('data-mc-threat') == 1 and 'mc-game-lead' in html
    assert 'goalie cards' in display.game_card(game, '7:00 PM ET', '', 'goalie cards')
    assert 'Nikita Kucherov' in html and 'Dmitri Voronkov' not in html
    assert 'Pregame ranking (game over)' in html and '18%' not in html


def test_slate_cards_remain_game_grouped_after_opening_matchup(monkeypatch, tmp_path):
    from v54_testkit import slate
    games = slate()['games']
    at = run_app(monkeypatch, tmp_path)
    assert not at.exception

    def board():
        return [x.value for x in at.tabs[1].markdown if x.value.startswith('<section class="mc-game-card"')]

    assert len(board()) == len(games) and all(len(Cards(card).cards) == 2 for card in board())
    assert all('<details' not in card and 'Goalie vs opposing threats' in card for card in board())
    markup = [x.value for x in at.tabs[1].markdown]
    top = next(x for x in markup if x.startswith('<div class="mc-top-threat-grid"'))
    assert top.count('data-mc-threat') == len(games)
    assert 'Player intelligence picks' not in ' '.join(markup)
    assert markup.index(top) < markup.index(board()[0])
    assert all('v54_mc_select' != box.key for box in at.selectbox)
    for game in games:
        assert any(f'data-mc-game="{game["Game ID"]}"' in card for card in board())
    key = str(games[0]['Game ID'])
    at.button(key=f'v54_mc_open_game_{key}').click().run()
    assert not at.exception and len(board()) == len(games)
    assert any('Player targets by matchup' in x.value for x in at.tabs[1].markdown)
