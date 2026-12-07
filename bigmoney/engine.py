"""Правила гри Big Money. Сервер — єдине джерело правди: клієнти лише надсилають дії."""
from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field

from . import config
from .board import INNER, OUTER, OUTER_PAYDAYS, board_layout
from .data import GameData

ASSET_KIND_NAMES = {
    "small_business": "Малий бізнес",
    "big_business": "Великий бізнес",
    "real_estate": "Нерухомість",
    "car": "Автомобіль",
    "fast_deal": "Корпорація",
    "stock": "Акції",
    "lucky": "Випадковий заробіток",
}


class GameError(Exception):
    """Недозволена дія. Текст показується гравцю."""


@dataclass
class Asset:
    id: int
    kind: str
    title: str
    description: str
    price: int
    income: int
    expense: int = 0

    def to_dict(self) -> dict:
        return {**self.__dict__, "kind_name": ASSET_KIND_NAMES.get(self.kind, self.kind)}


@dataclass
class Player:
    id: str
    name: str
    color: str
    dream_id: str | None = None
    profession: str = ""
    salary: int = 0
    base_expense: int = 0
    cash: int = 0
    track: str = "inner"
    pos: int = 0
    laps: int = 0
    assets: list[Asset] = field(default_factory=list)
    stocks: dict[str, int] = field(default_factory=dict)
    loan: int = 0
    jail: int = 0
    bankrupt: bool = False
    connected: bool = False

    @property
    def passive(self) -> int:
        return sum(a.income for a in self.assets)

    @property
    def loan_payment(self) -> int:
        return round(self.loan * config.LOAN_RATE)

    @property
    def expenses(self) -> int:
        asset_exp = sum(a.expense for a in self.assets)
        base = self.base_expense if self.track == "inner" else 0
        return base + asset_exp + self.loan_payment

    @property
    def payday(self) -> int:
        salary = self.salary if self.track == "inner" else 0
        return salary + self.passive - self.expenses

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "color": self.color,
            "dream_id": self.dream_id, "profession": self.profession,
            "salary": self.salary, "base_expense": self.base_expense,
            "cash": self.cash, "track": self.track, "pos": self.pos, "laps": self.laps,
            "assets": [a.to_dict() for a in self.assets],
            "stocks": dict(self.stocks), "loan": self.loan,
            "loan_payment": self.loan_payment, "jail": self.jail,
            "bankrupt": self.bankrupt, "connected": self.connected,
            "passive": self.passive, "expenses": self.expenses, "payday": self.payday,
        }


class Game:
    def __init__(self, code: str, data: GameData, rng: random.Random | None = None):
        self.code = code
        self.data = data
        self.rng = rng or random.Random()
        self.players: list[Player] = []
        self.host_id: str | None = None
        self.status = "lobby"          # lobby | playing | finished
        self.turn = 0                  # індекс поточного гравця
        self.turn_number = 0
        self.phase = "roll"            # roll | jail | decide | end
        self.pending: dict | None = None
        self.prices = {s["ticker"]: s["price"] for s in data.stocks}
        self.stock_names = {s["ticker"]: s["name"] for s in data.stocks}
        self.log: list[dict] = []
        self.last_roll: dict | None = None
        self.roll_seq = 0
        self.winner: str | None = None
        self._next_asset_id = 1
        self.layout = board_layout(data.dreams)

    # ---------- службове ----------
    def _log(self, text: str, kind: str = "info") -> None:
        self.log.append({"t": text, "k": kind})
        del self.log[:-200]

    def _phrase(self, key: str, p: Player) -> str:
        return self.rng.choice(self.data.phrases[key]).format(name=p.name)

    def player(self, pid: str) -> Player:
        for p in self.players:
            if p.id == pid:
                return p
        raise GameError("Гравця не знайдено")

    @property
    def current(self) -> Player:
        return self.players[self.turn]

    def _dream(self, dream_id: str | None) -> dict | None:
        return next((d for d in self.data.dreams if d["id"] == dream_id), None)

    def _new_asset(self, card: dict, kind: str) -> Asset:
        a = Asset(self._next_asset_id, kind, card["title"], card.get("description", ""),
                  card["price"], card.get("income", 0), card.get("expense", 0))
        self._next_asset_id += 1
        return a

    # ---------- лобі ----------
    def add_player(self, name: str) -> Player:
        if self.status != "lobby":
            raise GameError("Гра вже почалася")
        if len(self.players) >= config.MAX_PLAYERS:
            raise GameError("Кімната заповнена")
        name = name.strip()[:20] or f"Гравець {len(self.players) + 1}"
        used = {p.color for p in self.players}
        color = next(c for c in config.PLAYER_COLORS if c not in used)
        p = Player(id=uuid.uuid4().hex[:8], name=name, color=color)
        self.players.append(p)
        if self.host_id is None:
            self.host_id = p.id
        self._log(f"{p.name} приєднується до гри")
        return p

    def leave(self, pid: str) -> None:
        if self.status != "lobby":
            return
        self.players = [p for p in self.players if p.id != pid]
        if self.host_id == pid:
            self.host_id = self.players[0].id if self.players else None

    def _choose_dream(self, p: Player, dream_id: str) -> None:
        if self.status != "lobby":
            raise GameError("Мрію обирають до початку гри")
        if not self._dream(dream_id):
            raise GameError("Невідома мрія")
        p.dream_id = dream_id

    def _start(self, p: Player) -> None:
        if self.status != "lobby":
            raise GameError("Гра вже почалася")
        if p.id != self.host_id:
            raise GameError("Почати гру може лише власник кімнати")
        if len(self.players) < config.MIN_PLAYERS:
            raise GameError(f"Потрібно щонайменше {config.MIN_PLAYERS} гравців")
        missing = [x.name for x in self.players if not x.dream_id]
        if missing:
            raise GameError("Ще не обрали мрію: " + ", ".join(missing))
        profs = self.rng.sample(self.data.professions, len(self.players))
        for pl, prof in zip(self.players, profs):
            pl.profession = prof["title"]
            pl.salary = prof["salary"]
            pl.base_expense = prof["expense"]
            pl.cash = prof["cash"]
            self._log(f"{pl.name} — {pl.profession}: готівка {pl.cash}, зарплата {pl.salary}, витрати {pl.base_expense}")
        self.status = "playing"
        self.turn = 0
        self._begin_turn()

    # ---------- хід ----------
    def _begin_turn(self) -> None:
        p = self.current
        self.pending = None
        self.turn_number += 1
        if p.jail > 0:
            self.phase = "jail"
            self.pending = {"type": "jail_turn", "bail": self._bail(p), "turns": p.jail}
        else:
            self.phase = "roll"

    def _bail(self, p: Player) -> int:
        return max(200, p.salary)

    def _next_turn(self) -> None:
        active = [p for p in self.players if not p.bankrupt]
        if not active:
            self.status = "finished"
            self._log("Усі гравці збанкрутували. Гру завершено.", "bad")
            return
        if len(self.players) > 1 and len(active) == 1:
            self._win(active[0], "залишився єдиним платоспроможним гравцем")
            return
        for _ in range(len(self.players)):
            self.turn = (self.turn + 1) % len(self.players)
            if not self.current.bankrupt:
                break
        self._begin_turn()

    def _require_turn(self, p: Player) -> None:
        if self.status != "playing":
            raise GameError("Гра не йде")
        if p.id != self.current.id:
            raise GameError("Зараз не ваш хід")

    def _roll(self, p: Player) -> None:
        if self.phase != "roll":
            raise GameError("Кубик уже кинуто")
        value = self.rng.randint(1, 6)
        self.roll_seq += 1
        self.last_roll = {"value": value, "player": p.id, "seq": self.roll_seq, "from": p.pos, "track": p.track}
        self._log(f"{p.name} кидає кубик: {value}", "roll")
        self._move(p, value)

    def _move(self, p: Player, steps: int) -> None:
        track = INNER if p.track == "inner" else OUTER
        start = p.pos
        dream = self._dream(p.dream_id)
        for i in range(1, steps + 1):
            cell = (start + i) % len(track)
            p.pos = cell
            passed_payday = cell == 0 if p.track == "inner" else cell in OUTER_PAYDAYS
            if passed_payday:
                self._payday(p)
            # Маючи достатньо грошей, гравець зупиняється біля своєї мрії.
            if (p.track == "outer" and dream and p.cash >= dream["price"]
                    and self.layout["outer"][cell].get("dream_id") == p.dream_id):
                if i < steps:
                    self._log(f"⭐ {p.name} зупиняється біля своєї мрії", "win")
                break
        self.last_roll["to"] = p.pos
        self._resolve_cell(p)

    def _payday(self, p: Player) -> None:
        amount = p.payday
        p.cash += amount
        p.laps += 1
        if p.track == "inner":
            self._log(f"💰 {p.name} отримує дохід за коло: зарплата {p.salary} + пасивний {p.passive} − витрати {p.expenses} = {amount:+}", "money")
        else:
            self._log(f"💰 {p.name} отримує дохід: {amount:+}", "money")

    def _resolve_cell(self, p: Player) -> None:
        cell = (INNER if p.track == "inner" else OUTER)[p.pos]
        self.phase = "end"
        self.pending = None
        handler = getattr(self, f"_cell_{cell}")
        handler(p)

    # ---------- клітинки ----------
    def _cell_start(self, p: Player) -> None:
        self.pending = {"type": "info", "title": "Старт", "text": "Новий оберт кола!"}

    _cell_payday = _cell_start

    def _draw_invest_card(self, outer: bool = False) -> dict:
        kinds = list(config.INVEST_WEIGHTS)
        kind = self.rng.choices(kinds, weights=[config.INVEST_WEIGHTS[k] for k in kinds])[0]
        if kind == "stock":
            ticker = self.rng.choice(list(self.prices))
            return {"category": "stock", "category_name": ASSET_KIND_NAMES["stock"],
                    "ticker": ticker, "title": self.stock_names[ticker], "price": self.prices[ticker],
                    "description": f"Акції компанії {self.stock_names[ticker]} за поточною ціною"}
        if kind == "lucky":
            c = self.rng.choice(self.data.lucky)
            return {"category": "lucky", "category_name": ASSET_KIND_NAMES["lucky"], **c}
        c = self.rng.choice(self.data.assets[kind])
        return {"category": kind, "category_name": ASSET_KIND_NAMES[kind], **c}

    def _cell_invest(self, p: Player) -> None:
        options = [self._draw_invest_card(), self._draw_invest_card()]
        while options[1]["title"] == options[0]["title"]:
            options[1] = self._draw_invest_card()
        self.pending = {"type": "invest", "options": options}
        self.phase = "decide"

    def _cell_fast_deal(self, p: Player) -> None:
        c = self.rng.choice(self.data.assets["fast_deal"])
        self.pending = {"type": "invest", "options": [{"category": "fast_deal", "category_name": ASSET_KIND_NAMES["fast_deal"], **c}]}
        self.phase = "decide"

    def _cell_lucky(self, p: Player) -> None:
        c = self.rng.choice(self.data.lucky)
        amount = c["amount"] * config.OUTER_LUCKY_MULT
        p.cash += amount
        self.pending = {"type": "info", "title": c["title"], "text": f"{c['description']}. +{amount}"}
        self._log(f"🍀 {p.name}: {c['title']} (+{amount})", "money")

    def _cell_market(self, p: Player) -> None:
        ev = self.rng.choice(self.data.market)
        kind, target, value = ev["kind"], ev["target"], ev["value"]
        card = {"type": "market", "title": ev["title"], "text": ev["description"], "kind": kind}
        if kind == "stock_change":
            tickers = list(self.prices) if target == "*" else [target]
            changes = []
            for t in tickers:
                old = self.prices[t]
                self.prices[t] = max(1, round(old * (1 + value / 100)))
                changes.append(f"{self.stock_names[t]}: {old} → {self.prices[t]}")
            card["text"] += ". " + "; ".join(changes)
        elif kind == "stock_split":
            ratio = int(value)
            self.prices[target] = max(1, self.prices[target] // ratio)
            for pl in self.players:
                if pl.stocks.get(target):
                    pl.stocks[target] *= ratio
            card["text"] += f". Нова ціна {self.prices[target]}, кількість акцій у власників ×{ratio}"
        elif kind == "dividend":
            for pl in self.players:
                qty = pl.stocks.get(target, 0)
                if qty and not pl.bankrupt:
                    gain = round(qty * value)
                    pl.cash += gain
                    self._log(f"{pl.name} отримує дивіденди {gain}", "money")
            card["text"] += f": {value:g} за акцію"
        elif kind == "buyer":
            card["buyer"] = {"kind": target, "mult": value, "kind_name": ASSET_KIND_NAMES[target]}
            card["text"] += f". {ASSET_KIND_NAMES[target]} можна продати за ×{value:g} від ціни"
        self.pending = card
        self._log(f"📰 Ринок: {ev['title']}", "market")

    def _cell_expense(self, p: Player) -> None:
        c = self.rng.choice(self.data.expenses)
        scale = min(config.EXPENSE_SCALE_MAX, max(config.EXPENSE_SCALE_MIN, p.salary / config.EXPENSE_BASE_SALARY))
        amount = round(c["amount"] * scale / 10) * 10
        p.cash -= amount
        self.pending = {"type": "info", "title": c["title"], "text": f"{c['description']}. −{amount}", "bad": True}
        self._log(f"💸 {p.name}: {c['title']} (−{amount})", "bad")

    def _cell_tax(self, p: Player) -> None:
        amount = round((p.salary + p.passive) * config.TAX_RATE)
        p.cash -= amount
        self.pending = {"type": "info", "title": "Податкова", "text": f"Податок {round(config.TAX_RATE * 100)}% від доходу за коло: −{amount}", "bad": True}
        self._log(f"🏛️ {p.name} сплачує податок {amount}", "bad")

    def _cell_jail(self, p: Player) -> None:
        p.jail = config.JAIL_TURNS
        self.pending = {"type": "info", "title": "Тюрма", "text": f"Ви пропускаєте {config.JAIL_TURNS} ходи або можете внести заставу на початку ходу", "bad": True}
        self._log(f"🚔 {p.name} потрапляє до тюрми", "bad")

    def _loan_limit(self, p: Player) -> int:
        return max(0, p.salary * config.MAX_LOAN_SALARY_MULT - p.loan)

    def _cell_credit(self, p: Player) -> None:
        limit = self._loan_limit(p)
        opts = [a for a in config.LOAN_OPTIONS if a <= limit]
        self.pending = {"type": "credit", "options": opts, "rate": config.LOAN_RATE, "limit": limit}
        self.phase = "decide" if opts else "end"
        if not opts:
            self.pending["text"] = "Банк відмовляє: ліміт кредиту вичерпано"

    def _cell_dream(self, p: Player) -> None:
        dream_id = self.layout["outer"][p.pos].get("dream_id")
        dream = self._dream(dream_id)
        own = dream_id == p.dream_id
        self.pending = {"type": "dream", "dream": dream, "own": own}
        self.phase = "decide" if own else "end"

    def _cell_disaster(self, p: Player) -> None:
        d = self.rng.choice(self.data.disasters)
        text = d["description"]
        if d["kind"] == "cash_pct":
            loss = max(0, round(p.cash * -d["value"] / 100))
            p.cash -= loss
            text += f". −{loss}"
        elif d["kind"] == "lose_asset" and p.assets:
            lost = self.rng.choice(p.assets)
            p.assets.remove(lost)
            text += f". Втрачено: {lost.title}"
        self.pending = {"type": "info", "title": d["title"], "text": text, "bad": True}
        self._log(f"⚡ {p.name}: {d['title']}", "bad")

    # ---------- рішення ----------
    def _choose(self, p: Player, option: int, qty: int = 0) -> None:
        if self.phase != "decide" or not self.pending or self.pending["type"] != "invest":
            raise GameError("Зараз нічого купувати")
        opts = self.pending["options"]
        if not 0 <= option < len(opts):
            raise GameError("Немає такого варіанта")
        card = opts[option]
        if card["category"] == "lucky":
            p.cash += card["amount"]
            self._log(f"🍀 {p.name}: {card['title']} (+{card['amount']})", "money")
        elif card["category"] == "stock":
            qty = int(qty)
            if qty <= 0:
                raise GameError("Вкажіть кількість акцій")
            cost = qty * card["price"]
            if cost > p.cash:
                raise GameError(self._phrase("no_money", p))
            p.cash -= cost
            p.stocks[card["ticker"]] = p.stocks.get(card["ticker"], 0) + qty
            self._log(f"📈 {p.name} купує {qty} акцій {card['title']} по {card['price']} (−{cost})", "buy")
        else:
            if card["price"] > p.cash:
                raise GameError(self._phrase("no_money", p))
            p.cash -= card["price"]
            p.assets.append(self._new_asset(card, card["category"]))
            self._log(f"🛒 {self._phrase('buy_ok', p)} {card['title']} за {card['price']}, дохід +{card['income']}", "buy")
        self.phase = "end"
        self.pending = {**self.pending, "chosen": option}

    def _skip(self, p: Player) -> None:
        if self.phase != "decide":
            raise GameError("Нема що пропускати")
        if self.pending and self.pending["type"] == "invest":
            self._log(self._phrase("skip", p), "info")
        self.phase = "end"
        if self.pending:
            self.pending = {**self.pending, "skipped": True}

    def _take_loan(self, p: Player, amount: int) -> None:
        if self.phase != "decide" or not self.pending or self.pending["type"] != "credit":
            raise GameError("Кредит можна взяти лише на полі «Кредит»")
        amount = int(amount)
        if amount not in self.pending["options"]:
            raise GameError("Недоступна сума кредиту")
        p.loan += amount
        p.cash += amount
        self._log(f"🏦 {p.name} бере кредит {amount} (платіж {round(amount * config.LOAN_RATE)} за коло)", "money")
        self.phase = "end"
        self.pending = {**self.pending, "taken": amount}

    def _repay_loan(self, p: Player, amount: int) -> None:
        amount = int(amount)
        if amount <= 0 or amount > p.loan:
            raise GameError("Невірна сума")
        if amount % config.LOAN_STEP and amount != p.loan:
            raise GameError(f"Гасити можна кратно {config.LOAN_STEP} або повністю")
        if amount > p.cash:
            raise GameError(self._phrase("no_money", p))
        p.cash -= amount
        p.loan -= amount
        self._log(f"🏦 {p.name} гасить кредит на {amount}", "money")

    def _sell_stock(self, p: Player, ticker: str, qty: int) -> None:
        qty = int(qty)
        have = p.stocks.get(ticker, 0)
        if qty <= 0 or qty > have:
            raise GameError("Невірна кількість акцій")
        gain = qty * self.prices[ticker]
        p.cash += gain
        p.stocks[ticker] = have - qty
        if not p.stocks[ticker]:
            del p.stocks[ticker]
        self._log(f"📉 {p.name} продає {qty} акцій {self.stock_names[ticker]} по {self.prices[ticker]} (+{gain})", "money")

    def sale_price(self, a: Asset) -> int:
        buyer = (self.pending or {}).get("buyer")
        if buyer and buyer["kind"] == a.kind:
            return round(a.price * buyer["mult"])
        return round(a.price * config.SELL_RATIO)

    def _sell_asset(self, p: Player, asset_id: int) -> None:
        a = next((x for x in p.assets if x.id == int(asset_id)), None)
        if not a:
            raise GameError("Актив не знайдено")
        price = self.sale_price(a)
        p.assets.remove(a)
        p.cash += price
        self._log(f"🤝 {p.name} продає «{a.title}» за {price}", "money")

    def _buy_dream(self, p: Player) -> None:
        if self.phase != "decide" or not self.pending or self.pending["type"] != "dream" or not self.pending["own"]:
            raise GameError("Ви не на клітинці своєї мрії")
        price = self.pending["dream"]["price"]
        if p.cash < price:
            raise GameError(self._phrase("no_money", p))
        p.cash -= price
        self._win(p, f"здійснює мрію «{self.pending['dream']['title']}»")

    def _win(self, p: Player, why: str) -> None:
        self.status = "finished"
        self.winner = p.id
        self.phase = "end"
        self._log(f"🏆 {p.name} {why} і перемагає!", "win")

    def _jail_pay(self, p: Player) -> None:
        if self.phase != "jail":
            raise GameError("Ви не в тюрмі")
        bail = self._bail(p)
        if p.cash < bail:
            raise GameError(self._phrase("no_money", p))
        p.cash -= bail
        p.jail = 0
        self.phase = "roll"
        self.pending = None
        self._log(f"{p.name} вносить заставу {bail} і виходить на волю", "info")

    def _jail_wait(self, p: Player) -> None:
        if self.phase != "jail":
            raise GameError("Ви не в тюрмі")
        p.jail -= 1
        self._log(f"{p.name} відбуває покарання (залишилось ходів: {p.jail})", "info")
        self._next_turn()

    def _end_turn(self, p: Player) -> None:
        if self.phase != "end":
            raise GameError("Спершу завершіть дію цього ходу")
        if p.cash < 0:
            raise GameError("Готівка в мінусі: продайте активи чи акції або візьміть екстрений кредит")
        if p.track == "inner" and p.passive >= config.EXIT_PASSIVE:
            p.track = "outer"
            p.pos = 0
            bonus = p.passive * config.OUTER_START_MULT
            p.cash += bonus
            self._log(f"🚀 {p.name} виходить на друге коло! Стартовий капітал +{bonus}", "win")
        self._next_turn()

    def emergency_loan_amount(self, p: Player) -> int:
        """Скільки треба позичити, щоб вийти з мінуса (0 — якщо не треба або понад ліміт)."""
        if p.cash >= 0:
            return 0
        step = config.LOAN_STEP
        amount = -(p.cash // step) * step
        return amount if amount <= self._loan_limit(p) else 0

    def _emergency_loan(self, p: Player) -> None:
        amount = self.emergency_loan_amount(p)
        if not amount:
            raise GameError("Банк не може видати екстрений кредит")
        p.loan += amount
        p.cash += amount
        self._log(f"🏦 {p.name} бере екстрений кредит {amount} (платіж {round(amount * config.LOAN_RATE)} за коло)", "bad")

    def _bankrupt(self, p: Player) -> None:
        if p.cash >= 0:
            raise GameError("Ви ще платоспроможні")
        p.bankrupt = True
        p.assets.clear()
        p.stocks.clear()
        self._log(f"☠️ {p.name} оголошує банкрутство", "bad")
        self._next_turn()

    # ---------- вхідна точка ----------
    LOBBY_ACTIONS = {"choose_dream", "start"}
    ANYTIME_ACTIONS = {"sell_stock", "sell_asset", "repay_loan"}

    def handle(self, pid: str, action: str, params: dict | None = None) -> None:
        params = params or {}
        p = self.player(pid)
        try:
            if action == "choose_dream":
                return self._choose_dream(p, params.get("dream_id", ""))
            if action == "start":
                return self._start(p)
            self._require_turn(p)
            match action:
                case "roll": self._roll(p)
                case "choose": self._choose(p, int(params.get("option", -1)), params.get("qty", 0))
                case "skip": self._skip(p)
                case "take_loan": self._take_loan(p, params.get("amount", 0))
                case "repay_loan": self._repay_loan(p, params.get("amount", 0))
                case "sell_stock": self._sell_stock(p, params.get("ticker", ""), params.get("qty", 0))
                case "sell_asset": self._sell_asset(p, params.get("asset_id", 0))
                case "buy_dream": self._buy_dream(p)
                case "jail_pay": self._jail_pay(p)
                case "jail_wait": self._jail_wait(p)
                case "end_turn": self._end_turn(p)
                case "emergency_loan": self._emergency_loan(p)
                case "bankrupt": self._bankrupt(p)
                case _: raise GameError("Невідома дія")
        except (ValueError, TypeError, KeyError) as e:
            raise GameError("Невірні параметри дії") from e

    # ---------- стан для клієнта ----------
    def to_dict(self) -> dict:
        return {
            "code": self.code, "status": self.status, "host_id": self.host_id,
            "players": [p.to_dict() for p in self.players],
            "turn_player": self.current.id if self.players and self.status == "playing" else None,
            "turn_number": self.turn_number, "phase": self.phase, "pending": self.pending,
            "prices": self.prices, "stock_names": self.stock_names,
            "dreams": self.data.dreams, "board": self.layout,
            "log": self.log[-60:], "last_roll": self.last_roll, "winner": self.winner,
            "emergency_loan": self.emergency_loan_amount(self.current) if self.players and self.status == "playing" else 0,
            "sale_prices": {str(a.id): self.sale_price(a) for p in self.players for a in p.assets},
            "rules": {"exit_passive": config.EXIT_PASSIVE, "loan_step": config.LOAN_STEP, "loan_rate": config.LOAN_RATE,
                      "sell_ratio": config.SELL_RATIO},
        }
