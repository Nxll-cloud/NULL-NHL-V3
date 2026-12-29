# Odds board rendering, loaded into odds_board_v61.py's namespace.
def _ico():
    return '<span class="obd-call-ico" aria-hidden="true"></span>'


def _sym(emoji):
    """Decorative card/legend emoji; hidden from the accessibility tree. Heading text stays visible."""
    return f'<span class="obd-sym" aria-hidden="true">{emoji}</span>'


def _none():
    return '<p class="obd-none">None tonight</p>'


def _interesting_html(items, e=None):
    """Interesting discrepancies card. Always rendered; muted 'None tonight' when empty."""
    e = e or (lambda x: html.escape(str(x)))
    head = f'<h4>{_ico()}Interesting discrepancies</h4>'
    if not items:
        body = _none()
    else:
        int_items = []
        for o in items:
            gap_txt = f'{o["gap"] * 100:.1f} pp'
            long_p = _p(o['long_price'])
            short_p = _p(o['short_price'])
            why = (f'{e(o["long_book"])} {e(long_p)} ({o["long_prob"] * 100:.1f}%) vs '
                   f'{e(o["short_book"])} {e(short_p)} ({o["short_prob"] * 100:.1f}%) · {e(gap_txt)} gap')
            check = ' · check line' if o.get('check_line') else ''
            cls = ' class="obd-int-check"' if o.get('check_line') else ''
            int_items.append(
                f'<li{cls}><span class="obd-li-name">{e(o["label"])}</span>'
                f'<span class="obd-li-meta">{e(o["market"])} · {e(o["away"])} @ {e(o["home"])}</span>'
                f'<span class="obd-li-stat">{why}{e(check)}</span></li>'
            )
        body = f'<ul class="obd-call-list">{"".join(int_items)}</ul>'
    return f'<article class="obd-call obd-int" aria-label="Interesting discrepancies">{head}{body}</article>'


def _outliers_html(outs, e=None):
    """Outliers card. Always rendered; muted 'None tonight' when empty."""
    e = e or (lambda x: html.escape(str(x)))
    head = f'<h4>{_ico()}Outliers</h4>'
    if not outs:
        body = _none()
    else:
        items = []
        for o in outs:
            gap = '—' if o['gap'] is not None and o['gap'] != o['gap'] else (
                f'{int(round(o["gap"]))}¢' if o['gap'] is not None else '—')
            kind = 'way off' if o['mark'] == 'red' else 'off'
            cons = _p(o['consensus']) if o.get('consensus') is not None else '—'
            items.append(
                f'<li class="obd-out-{e(o["mark"])}"><span class="obd-li-name">{e(o["label"])}</span>'
                f'<span class="obd-li-stat">{e(o["book"])} {e(_p(o["price"]))}'
                f' vs consensus {e(cons)} · {e(gap)} {e(kind)}</span></li>'
            )
        body = f'<ul class="obd-call-list">{"".join(items)}</ul>'
    return f'<article class="obd-call obd-out" aria-label="Outliers">{head}{body}</article>'


def _lead(text, market='', tag='p'):
    """One-line section lead-in; names the selected market when there is one ('Where books agree · First goal scorer.')."""
    body = html.escape(text) + (f' · {html.escape(market)}' if market else '') + '.'
    return f'<{tag} class="obd-lead">{body}</{tag}>'


def _section(kind, title, market, inner):
    """One bordered section box with the narrative lead as its header."""
    label = html.escape(title)
    return (f'<section class="obd-sec obd-sec-{kind}" aria-label="{label}">'
            f'{_lead(title, market, tag="h3")}{inner}</section>')


def callouts_html(rows, disc=DISC_DEFAULT, red=RED_DEFAULT, interesting=None, market=''):
    """Four labeled cards: Tightest consensus, Shortest-priced favorite, Interesting discrepancies, Outliers.

    Tightest consensus, Shortest-priced favorite and Outliers stay based on `rows` (the current
    board view). The Interesting list may be passed in separately so it can be computed from
    the game/team-scoped lines, not the Show filter. Cards stay visible when a section is
    empty (muted "None tonight"), except this block is omitted entirely when there are no
    rows and no interesting lines (the board is already in its empty state).
    """
    if interesting is None:
        interesting = list_interesting(rows)
    if not rows and not interesting:
        return ''
    e = lambda x: html.escape(str(x))
    tight = tightest_consensus(rows) if rows else None
    fav = shortest_favorite(rows) if rows else None
    outs = list_outliers(rows, disc=disc, red=red) if rows else []
    if tight:
        spread = tight['spread']
        spread_txt = f'{int(round(spread))}¢' if spread is not None else '—'
        tight_card = (
            f'<article class="obd-call" aria-label="Tightest consensus"><h4>{_sym("🎯")}Tightest consensus</h4>'
            f'<p class="obd-call-name">{e(tight["label"])}</p>'
            f'<p class="obd-call-meta">{e(tight["away"])} @ {e(tight["home"])} · {e(tight["market"])}</p>'
            f'<p class="obd-call-stat">Books are {e(spread_txt)} apart'
            f' ({tight["n"]} book{"s" if tight["n"] != 1 else ""})'
            + (f' · Best {e(_p(tight["best_price"]))} at {e(tight["best_book"])}' if tight.get('best_book') is not None else '')
            + '</p></article>'
        )
    else:
        tight_card = (f'<article class="obd-call obd-call-empty" aria-label="Tightest consensus">'
                      f'<h4>{_sym("🎯")}Tightest consensus</h4>'
                      '<p>Need prices from at least two books on the same line to measure agreement.</p></article>')
    if fav:
        fav_card = (
            f'<article class="obd-call" aria-label="Shortest-priced favorite"><h4>{_sym("⭐")}Shortest-priced favorite</h4>'
            f'<p class="obd-based">Based on odds</p>'
            f'<p class="obd-call-name">{e(fav["label"])}</p>'
            f'<p class="obd-call-meta">{e(fav["away"])} @ {e(fav["home"])} · {e(fav["market"])}</p>'
            f'<p class="obd-call-stat">{e(_p(fav["best_price"]))} at {e(fav["best_book"])}'
            f' · shortest consensus on this board</p></article>'
        )
    else:
        fav_card = (f'<article class="obd-call obd-call-empty" aria-label="Shortest-priced favorite">'
                    f'<h4>{_sym("⭐")}Shortest-priced favorite</h4><p class="obd-based">Based on odds</p>'
                    '<p>No prices on this board to pick a favorite.</p></article>')
    int_html = _interesting_html(interesting, e)
    out_html = _outliers_html(outs, e)
    agree = _section('agree', 'Where books agree', market,
                     f'<div class="obd-calls">{tight_card}{fav_card}</div>')
    disagree = _section('disc', 'Where they disagree in a way worth a look', market, int_html)
    pack = _section('out', 'Single books far off the pack', market, out_html)
    # The wrapper carries the board's CSS scope (.v61-obd): the Odds tab renders these cards in their own html_block,
    # outside the table's <section class="v61-obd">, and without it none of the card styling applied in the live app.
    return f'<div class="v61-obd obd-callwrap">{agree}{disagree}{pack}</div>'


# ------------------------------------------------------------------ html

def _p(a):
    return f'+{a}' if a > 0 else str(a)


def _time(iso):
    t = elp.stamp(iso)
    if t is None:
        return ''
    t = t.tz_convert(elp.ET)
    return t.strftime('%-I:%M %p ET')


def _http_label(status):
    code = (status or {}).get('http_status')
    state = str((status or {}).get('state') or '')
    if (status or {}).get('provider_error') == 'budget_guard':
        return 'paused by the app\u2019s daily request budget'
    if code == 403:
        return 'HTTP 403 (needs a paid PropLine plan)'
    if code == 401 or state == 'auth':
        return f'HTTP {code or 401} (invalid or rejected key)'
    if code == 429 or state == 'quota':
        return f'HTTP {code or 429} (rate limit or daily request limit reached)'
    if code in (404, 422) or state == 'invalid':
        return f'HTTP {code or 422} (bad sport, market or game)'
    if state == 'empty' or (code == 200 and int((status or {}).get('quotes') or 0) == 0 and int((status or {}).get('books') or 0) == 0):
        return f'HTTP {code or 200} (empty market)'
    if code:
        return f'HTTP {code}' + (f' ({state})' if state and state not in ('ok', 'partial', 'empty') else '')
    if state and state not in ('ok', 'partial', 'missing_key'):
        return state.replace('_', ' ')
    return ''


def _scope_label(status):
    st = status or {}
    if st.get('bookmakers'):
        n = len([b for b in str(st['bookmakers']).split(',') if b.strip()])
        return f'{n} PropLine book key{"" if n == 1 else "s"} (1 request per refresh)'
    return ''


def diag_caption(status, *, used=None, books=None, key_where=None):
    """One-line Odds-tab diagnostic. Locations and counts only: never the API key or its value."""
    st = dict(status or {})
    parts = []
    src = st.get('provider') or (pl.PROVIDER if st.get('state') not in ('missing_key', None, '') else '')
    if used:
        parts.append('Source: ESPN (DraftKings fallback)')
    elif src:
        parts.append(f'Source: {src}')
    elif st.get('state') == 'missing_key':
        parts.append('Source: none (no PROPLINE_API_KEY found)')
    http = _http_label(st)
    if http:
        parts.append(http)
    elif st.get('state') == 'ok':
        parts.append('HTTP 200')
    n_books = len(books) if books is not None else st.get('books')
    if n_books is not None and n_books != '':
        try:
            parts.append(f'{int(n_books)} book{"s" if int(n_books) != 1 else ""} returned')
        except (TypeError, ValueError):
            pass
    if st.get('quotes') not in (None, ''):
        try:
            parts.append(f'{int(st["quotes"]):,} quote{"s" if int(st["quotes"]) != 1 else ""}')
        except (TypeError, ValueError):
            pass
    scope = _scope_label(st)
    if scope:
        parts.append('requested ' + scope)
    use = pl.usage_text(st)
    if use:
        parts.append(use)
    if key_where:
        parts.append(f'key from {key_where}')
    elif st.get('state') == 'missing_key':
        parts.append('PROPLINE_API_KEY not found in Streamlit secrets')
    if st.get('cached'):
        parts.append('cached')
    text = ' · '.join(parts) if parts else 'Odds feed status is not available.'
    # Belt and suspenders: never leak a credential-looking token.
    for bad in ('apiKey=', 'api_key=', 'x-api-key'):
        if bad.lower() in text.lower():
            text = 'Odds feed status is available, but it was hidden because it looked like it might contain a credential.'
            break
    return text


_MARK_LABEL = {'best': '✓ Best', 'amber': 'Off', 'red': 'Way off'}


def _cell_title(book, source, mark, price, prices):
    """Hover text: book, source, and optional cents gap from the other books."""
    bits = [str(book or '')]
    if source:
        bits.append(str(source))
    if mark == 'best':
        bits.append('best price')
    elif mark in ('amber', 'red'):
        sc, others = cents_scale(price), [cents_scale(p) for k, p in prices.items() if k != book]
        others = [s for s in others if s is not None]
        mid = _median(others)
        if sc is not None and mid is not None:
            gap = int(round(abs(sc - mid)))
            side = 'above' if sc > mid else 'below'
            bits.append(f'{gap}¢ {side} the other books')
    return ' · '.join(b for b in bits if b)


def table_html(rows, book_cols, tight=TIGHT_DEFAULT, disc=DISC_DEFAULT, empty=None, note='', banner='', diag='', red=RED_DEFAULT, interesting=None, include_callouts=True, market=''):
    e = lambda x: html.escape(str(x))
    if interesting is None:
        interesting = [] if empty else list_interesting(rows)
    spark_keys = interesting_row_keys(interesting)
    spark_txt = ('⚡ marks a notable gap between the shortest and longest implied chances (listed above). '
                 if interesting else '')
    spark_chip = f'<span class="obd-k obd-spark">{_sym("⚡")} Notable</span>' if interesting else ''
    cons_chip = f'<span class="obd-k obd-cons">{_sym("🎯")} Tightest consensus</span>'
    fav_chip = f'<span class="obd-k obd-fav">{_sym("⭐")} Shortest-priced favorite</span>'
    mgm_chip = '<span class="obd-k obd-mgm333">BetMGM +333</span>' if (not empty and 'BetMGM' in book_cols and any(is_mgm_333(r) for r in rows or [])) else ''
    legend = (_lead('The full board', market).replace('class="obd-lead"', 'class="obd-lead obd-lead-board"') +
              '<p class="obd-leg-txt">Green = Best · Amber = Off · Red = Way off. '
              'A Tight badge means the books on that line agree closely. '
              '🎯 Tightest consensus is the line whose books agree most closely in that game, and the card above. '
              '⭐ Shortest-priced favorite is the shortest-priced player in that game, based on odds, and the card above. '
              + spark_txt +
              'A best price stays green even when it is far from the others.</p>'
              '<div class="obd-leg"><span class="obd-k best">Best</span><span class="obd-k amber">Off</span>'
              '<span class="obd-k red">Way off</span><span class="obd-k tight">Tight</span>'
              + cons_chip + fav_chip + spark_chip + mgm_chip +
              '<span class="obd-k na">— no price</span></div>')
    keys = {r.get('game_key') for r in (rows or []) if r.get('game_key')}
    if len(keys) == 1:
        r0 = next(r for r in rows if r.get('game_key') in keys)
        scope = f'{r0["away"]} @ {r0["home"]}' + (f' · {_time(r0["start"])}' if _time(r0.get('start')) else '') + ' · display only'
    else:
        scope = 'tonight’s slate · all games · display only'
    head = ('<div class="sh"><h3>Multi-book odds board</h3><p>Same line, every book, side by side · '
            + (f'{e(market)} · ' if market else '') + f'{e(scope)}</p></div>')
    if diag:
        head += f'<p class="obd-diag">{e(diag)}</p>'
    callouts = '' if (not include_callouts or (empty and not interesting)) else callouts_html(rows, disc=disc, red=red, interesting=interesting, market=market)
    if empty:
        body = f'<div class="obd-empty"><b>{e(empty[0])}</b><p>{e(empty[1])}</p></div>'
    else:
        ncol = len(book_cols) + 1
        th = ''.join(f'<th class="obd-b">{e(b)}</th>' for b in book_cols)
        trs, last = [], None
        game_marks = per_game_marks(rows)
        for r in rows:
            if r['game_key'] != last:
                last = r['game_key']
                trs.append(f'<tr class="obd-g"><th class="obd-s" scope="rowgroup">{e(r["away"])} @ {e(r["home"])}'
                           f'<small>{e(_time(r["start"]))}</small></th><td colspan="{ncol - 1}"></td></tr>')
            marks = classify_books(r['prices'], disc=disc, red=red)
            cells = []
            mgm_match = 'BetMGM' in book_cols and is_mgm_333(r)
            for b in book_cols:
                if b not in r['prices']:
                    cells.append('<td class="obd-na">—</td>')
                    continue
                mark = marks.get(b, '')
                title = e(_cell_title(b, r['sources'].get(b, ''), mark, r['prices'][b], r['prices']))
                label = _MARK_LABEL.get(mark, '')
                badge = f'<span class="obd-mark">{e(label)}</span>' if label else ''
                cls = mark or 'obd-px'
                if mgm_match and b == 'BetMGM':
                    cls += ' obd-mgm333-price'
                cells.append(f'<td class="{cls}" title="{title}">{e(_p(r["prices"][b]))}{badge}</td>')
            is_tight = is_tight_cluster(r['prices'])
            row_cls = ' '.join(c for c in (
                'disc' if any(m in ('amber', 'red') for m in marks.values()) else '',
                'tight' if is_tight else '',
            ) if c)
            best = sorted((r.get('best') or best_books(r['prices']) or set()))
            best_txt = ', '.join(best)
            best_html = (f'<span class="obd-bestbook">Best: {e(best_txt)} ✓</span>' if best_txt else '')
            tight_html = '<span class="obd-tightmark">Tight</span>' if is_tight else ''
            is_spark = (r.get('game_key') or '', r.get('label') or '', r.get('market') or '') in spark_keys
            spark_html = '<span class="obd-spark" title="Interesting discrepancy">⚡</span>' if is_spark else ''
            marks = game_marks.get(_row_id(r), set())
            cons_html = f'<span class="obd-row-cons" title="Tightest consensus in this game">{_sym("🎯")}</span>' if 'cons' in marks else ''
            fav_html = f'<span class="obd-row-fav" title="Shortest-priced favorite in this game">{_sym("⭐")}</span>' if 'fav' in marks else ''
            # Fixed order next to the name: jersey, then 🎯, ⭐, ⚡. Tight and Best stay in the flags row underneath.
            rowmarks = f'<span class="obd-rowmarks">{cons_html}{fav_html}{spark_html}</span>' if (cons_html or fav_html or spark_html) else ''
            row_cls = ' '.join(c for c in (row_cls, 'notable' if is_spark else '') if c)
            mgm_html = '<span class="obd-mgm333">BetMGM +333</span>' if mgm_match else ''
            flags = f'<span class="obd-flags">{mgm_html}{tight_html}{best_html}</span>' if (mgm_html or tight_html or best_html) else ''
            jn = r.get('jersey')
            jn_html = f'<span class="obd-jn">#{e(jn)}</span>' if jn is not None else ''
            trs.append(f'<tr class="obd-r {e(row_cls)}"><th class="obd-s" scope="row"><span class="obd-l"><span class="obd-name">{e(r["label"])}</span>{jn_html}{rowmarks}</span>'
                       f'<small>{e(r["market"])} · {r["n"]} book{"s" if r["n"] != 1 else ""}</small>'
                       f'{flags}</th>{"".join(cells)}</tr>')
        body = (f'<div class="obd-w"><table class="obd-t"><thead><tr><th class="obd-s">Line</th>{th}</tr></thead>'
                f'<tbody>{"".join(trs)}</tbody></table></div>')
    banner = f'<p class="obd-note obd-fb"><b>{e(banner)}</b></p>' if banner else ''   # V6.2: fallback reason, above the table
    return (f'<section class="sec v61-obd" aria-label="Multi-book odds board">{head}{banner}{callouts}{legend}{body}'
            + (f'<p class="obd-note">{e(note)}</p>' if note else '') + f'<p class="obd-note">{e(CAPTION)}</p></section>')
