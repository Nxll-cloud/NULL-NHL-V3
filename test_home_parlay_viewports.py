"""Browser check for the real Home parlay render, with no external assets."""
import html
import json
import re
import shutil
import subprocess

import pytest

import numbers_longshot as longshot
import parlay_tracker_v59 as tracker
import v55_ui as ui


def test_home_parlays_remain_readable_from_phone_to_wide_desktop(tmp_path):
    browser = next((p for n in ('google-chrome', 'google-chrome-stable', 'chromium')
                    if (p := shutil.which(n))), None)
    if browser is None:
        pytest.skip('Chromium is not installed')

    names = ('Jason Robertson', 'Alexander Wennberg',
             'Ryan Nugent-Hopkins', 'Oliver Ekman-Larsson')
    picks = [dict(pid=i, name=name, team=team, opp='TOR', game='1', home=True, p=.234,
                  market={'consensus_price': 333}, tags=['Life Path 31/4', 'Jersey match 12'])
             for i, (name, team) in enumerate(zip(names, ('DAL', 'SJS', 'EDM', 'TOR')), 1)]
    reg = tracker.section_html({'legs': picks}, {}, {p['pid']: [(t, 'gem') for t in p['tags']] for p in picks})
    num = longshot.section_html({'mode': 'consensus-v1', 'picks': picks})
    rendered = ui.render_home({'parlay_html': reg, 'numbers_longshot_html': num})
    rendered = rendered[rendered.index('<div class="home-parlays"'):rendered.index('</section>', rendered.index(num)) + len('</section></div>')]
    rendered = re.sub(r' src="https?://[^"]+"', '', rendered)
    css = ui.design_css('dark')
    doc = '<!doctype html><meta charset="utf-8"><style>' + css + '</style><div class="v55 v55-app">' + rendered + '</div>'
    widths = [320, 390, 768, 1024, 1366, 1920]
    frames = ''.join(f'<iframe title="{w}" width="{w}" height="30" srcdoc="{html.escape(doc, quote=True)}"></iframe>'
                     for w in widths)
    page = tmp_path / 'layout.html'
    page.write_text('<!doctype html><meta charset="utf-8">' + frames + '''<pre id="result"></pre><script>
    window.addEventListener('load', () => {
      document.querySelector('#result').textContent = JSON.stringify(
        Array.from(document.querySelectorAll('iframe'), f => {
          const region = f.contentDocument.querySelector('.home-parlays');
          const cards = Array.from(region.children, card => {
            const rect = card.getBoundingClientRect();
            return {x:rect.x, y:rect.y, width:rect.width, overflow:card.scrollWidth > card.clientWidth + 1,
                legs:Array.from(card.querySelectorAll('.npp-leg'), row => {
                  const name = row.querySelector('.npp-name');
                  return {width:row.getBoundingClientRect().width, nameWidth:name.clientWidth,
                          name:name.textContent, overflow:row.scrollWidth > row.clientWidth + 1};
                })};
          });
          return {viewport:+f.title, cards};
        }));
    });</script>''', encoding='utf-8')
    out = subprocess.run([browser, '--headless', '--no-sandbox', '--disable-dev-shm-usage',
                          '--disable-gpu', '--disable-background-networking', '--no-first-run',
                          '--no-proxy-server', '--dump-dom', '--virtual-time-budget=5000',
                          '--user-data-dir=' + str(tmp_path / 'browser'), page.as_uri()],
                         text=True, capture_output=True, timeout=40, check=True).stdout
    report = json.loads(html.unescape(re.search(r'<pre id="result">(.*?)</pre>', out, re.S)[1]))
    assert [row['viewport'] for row in report] == widths
    for row in report:
        a, b = row['cards']
        assert b['x'] >= a['x'] + a['width'] and a['y'] == b['y'], row
        for card in (a, b):
            assert not card['overflow'] and [leg['name'] for leg in card['legs']] == list(names), row
            for leg in card['legs']:
                assert not leg['overflow'] and abs(leg['width'] - card['width']) <= 1, row
                assert leg['nameWidth'] >= (180 if row['viewport'] >= 1366 else 75), row
