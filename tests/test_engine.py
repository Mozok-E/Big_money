import random

import pytest

from bigmoney import config
from bigmoney.data import load_data
from bigmoney.engine import Game, GameError, Asset

DATA = load_data()


def make_game(n=2, seed=1):
    g = Game("TEST", DATA, random.Random(seed))
    ps = [g.add_player(f"P{i}") for i in range(n)]
    for p in ps:
        g.handle(p.id, "choose_dream", {"dream_id": "yacht"})
    g.handle(ps[0].id, "start")
    return g, ps


def land_on(g, p, cell_type, track="inner"):
    """Ставить гравця на клітинку потрібного типу і розігрує її."""
    from bigmoney.board import INNER, OUTER
    cells = INNER if track == "inner" else OUTER
    p.track = track
    p.pos = cells.index(cell_type)
    g._resolve_cell(p)


def test_data_loads_and_prices_positive():
    assert len(DATA.professions) > 50
    for kind, rows in DATA.assets.items():
        assert rows, kind
        assert all(r["price"] > 0 for r in rows), kind


def test_start_requires_dream():
    g = Game("T", DATA)
    a = g.add_player("A")
    with pytest.raises(GameError):
        g.handle(a.id, "start")


def test_only_host_starts():
    g = Game("T", DATA)
    a, b = g.add_player("A"), g.add_player("B")
    for p in (a, b):
        g.handle(p.id, "choose_dream", {"dream_id": "house"})
    with pytest.raises(GameError):
        g.handle(b.id, "start")
    g.handle(a.id, "start")
    assert g.status == "playing" and a.profession and b.profession


def test_not_your_turn():
    g, (a, b) = make_game()
    with pytest.raises(GameError):
        g.handle(b.id, "roll")


def test_payday_when_passing_start():
    g, (a, b) = make_game()
    a.pos = 22
    cash = a.cash
    g.rng = random.Random(0)
    g.handle(a.id, "roll")
    roll = g.last_roll["value"]
    if 22 + roll >= 24:
        assert a.laps == 1
    else:
        assert a.laps == 0 and a.cash <= cash + 10**6


def test_payday_formula_includes_loan():
    g, (a, b) = make_game()
    a.loan = 2000
    a.assets.append(Asset(99, "real_estate", "X", "", 1000, 100))
    expected = a.salary + 100 - (a.base_expense + 200)
    before = a.cash
    g._payday(a)
    assert a.cash - before == expected


def test_buy_business_deducts_cash():
    g, (a, b) = make_game()
    land_on(g, a, "invest")
    card = {"category": "small_business", "category_name": "", "title": "Кіоск", "description": "",
            "price": 300, "income": 50, "expense": 0}
    g.pending["options"] = [card, card]
    a.cash = 1000
    g.handle(a.id, "choose", {"option": 0})
    assert a.cash == 700 and a.passive == 50 and g.phase == "end"


def test_cannot_buy_without_money():
    g, (a, b) = make_game()
    land_on(g, a, "invest")
    card = {"category": "big_business", "category_name": "", "title": "Завод", "description": "",
            "price": 50000, "income": 5000, "expense": 0}
    g.pending["options"] = [card, card]
    a.cash = 100
    with pytest.raises(GameError):
        g.handle(a.id, "choose", {"option": 0})
    assert a.cash == 100 and not a.assets and g.phase == "decide"


def test_stock_buy_market_change_and_sell():
    g, (a, b) = make_game()
    land_on(g, a, "invest")
    g.prices["TECH"] = 50
    g.pending["options"] = [{"category": "stock", "category_name": "", "ticker": "TECH", "title": "T", "price": 50}] * 2
    a.cash = 1000
    g.handle(a.id, "choose", {"option": 0, "qty": 10})
    assert a.cash == 500 and a.stocks == {"TECH": 10}
    g.prices["TECH"] = 100
    g.handle(a.id, "sell_stock", {"ticker": "TECH", "qty": 10})
    assert a.cash == 1500 and a.stocks == {}


def test_market_split_and_dividend():
    g, (a, b) = make_game()
    a.stocks = {"TECH": 10}
    g.prices["TECH"] = 50
    g.data.market, saved = [m for m in DATA.market if m["kind"] == "stock_split" and m["target"] == "TECH"], g.data.market
    try:
        land_on(g, a, "market")
    finally:
        g.data.market = saved
    assert a.stocks["TECH"] == 20 and g.prices["TECH"] == 25


def test_credit_cell_and_repay():
    g, (a, b) = make_game()
    land_on(g, a, "credit")
    assert g.phase == "decide"
    cash = a.cash
    g.handle(a.id, "take_loan", {"amount": 1000})
    assert a.loan == 1000 and a.cash == cash + 1000 and a.loan_payment == 100
    g.handle(a.id, "repay_loan", {"amount": 1000})
    assert a.loan == 0


def test_tax_and_negative_cash_blocks_end_turn():
    g, (a, b) = make_game()
    a.cash = -100
    land_on(g, a, "tax")
    with pytest.raises(GameError):
        g.handle(a.id, "end_turn")
    g.handle(a.id, "bankrupt")
    assert a.bankrupt and g.status == "finished" and g.winner == b.id


def test_jail_skips_turns():
    g, (a, b) = make_game()
    land_on(g, a, "jail")
    g.handle(a.id, "end_turn")
    g.handle(b.id, "roll") if g.phase == "roll" else None
    if g.phase == "decide":
        g.handle(b.id, "skip")
    if g.current.id == b.id:
        if b.cash < 0:
            b.cash = 0
        g.handle(b.id, "end_turn")
    assert g.current.id == a.id and g.phase == "jail"
    g.handle(a.id, "jail_wait")
    assert a.jail == config.JAIL_TURNS - 1 and g.current.id == b.id


def test_exit_to_outer_and_win_by_dream():
    g, (a, b) = make_game()
    a.assets.append(Asset(1, "big_business", "Завод", "", 10000, config.EXIT_PASSIVE))
    land_on(g, a, "start")
    g.handle(a.id, "end_turn")
    assert a.track == "outer" and a.cash >= config.EXIT_PASSIVE * config.OUTER_START_MULT
    g.turn = 0
    g._begin_turn()
    a.dream_id = "yacht"
    a.cash = 10**6
    pos = next(i for i, c in enumerate(g.layout["outer"]) if c.get("dream_id") == "yacht")
    a.pos = pos
    g._resolve_cell(a)
    assert g.pending["own"] and g.phase == "decide"
    g.handle(a.id, "buy_dream")
    assert g.status == "finished" and g.winner == a.id


def test_buyer_market_sells_with_premium():
    g, (a, b) = make_game()
    a.assets.append(Asset(5, "real_estate", "Квартира", "", 6000, 280))
    g.pending = {"type": "market", "buyer": {"kind": "real_estate", "mult": 1.8}}
    g.phase = "end"
    cash = a.cash
    g.handle(a.id, "sell_asset", {"asset_id": 5})
    assert a.cash == cash + 10800


def test_random_game_runs_without_errors():
    """Автогра: гравці купують усе, що можуть, і гра не ламається."""
    for seed in range(20):
        g, ps = make_game(3, seed)
        for _ in range(600):
            if g.status != "playing":
                break
            p = g.current
            if g.phase == "jail":
                g.handle(p.id, "jail_wait")
                continue
            if g.phase == "roll":
                g.handle(p.id, "roll")
            if g.phase == "decide":
                t = g.pending["type"]
                try:
                    if t == "invest":
                        g.handle(p.id, "choose", {"option": 0, "qty": 1})
                    elif t == "credit":
                        g.handle(p.id, "take_loan", {"amount": g.pending["options"][0]})
                    elif t == "dream":
                        g.handle(p.id, "buy_dream")
                except GameError:
                    g.handle(p.id, "skip")
            if g.status != "playing":
                break
            if g.phase == "decide":
                g.handle(p.id, "skip")
            while p.cash < 0 and (p.assets or p.stocks):
                if p.stocks:
                    t = next(iter(p.stocks))
                    g.handle(p.id, "sell_stock", {"ticker": t, "qty": p.stocks[t]})
                else:
                    g.handle(p.id, "sell_asset", {"asset_id": p.assets[0].id})
            if p.cash < 0:
                g.handle(p.id, "bankrupt")
            else:
                g.handle(p.id, "end_turn")
        g.to_dict()


def test_emergency_loan_covers_negative_cash():
    g, (a, b) = make_game()
    a.salary, a.loan, a.cash = 200, 0, -400
    g.phase = "end"
    assert g.emergency_loan_amount(a) == 1000
    g.handle(a.id, "emergency_loan")
    assert a.cash == 600 and a.loan == 1000
    a.cash = -5000
    assert g.emergency_loan_amount(a) == 0
    with pytest.raises(GameError):
        g.handle(a.id, "emergency_loan")
