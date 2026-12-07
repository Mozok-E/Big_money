"""Розмітка ігрових кіл."""

CELL_INFO = {
    "start":     {"label": "Старт", "icon": "💰"},
    "invest":    {"label": "Інвестиції", "icon": "📈"},
    "market":    {"label": "Ринок", "icon": "📰"},
    "tax":       {"label": "Податкова", "icon": "🏛️"},
    "jail":      {"label": "Тюрма", "icon": "🚔"},
    "expense":   {"label": "Витрати", "icon": "💸"},
    "credit":    {"label": "Кредит", "icon": "🏦"},
    "payday":    {"label": "Дохід", "icon": "💰"},
    "fast_deal": {"label": "Велика угода", "icon": "🏢"},
    "dream":     {"label": "Мрія", "icon": "⭐"},
    "disaster":  {"label": "Неприємність", "icon": "⚡"},
    "lucky":     {"label": "Удача", "icon": "🍀"},
}

# Перше коло: 24 клітинки, 0 — старт (зарплата при проходженні).
INNER = [
    "start", "invest", "market", "expense", "invest", "credit",
    "jail", "invest", "market", "invest", "invest", "tax",
    "invest", "market", "expense", "invest", "credit", "invest",
    "tax", "invest", "market", "invest", "expense", "market",
]

# Друге коло: 32 клітинки.
OUTER_DREAM_POS = [2, 6, 10, 14, 18, 22, 26, 30]
_OUTER_SPECIAL = {0: "payday", 8: "payday", 16: "payday", 24: "payday", 5: "lucky", 13: "disaster",
                  21: "lucky", 29: "disaster", 9: "lucky", 25: "lucky"}
OUTER = [
    "dream" if i in OUTER_DREAM_POS else _OUTER_SPECIAL.get(i, "fast_deal")
    for i in range(32)
]
OUTER_PAYDAYS = {0, 8, 16, 24}


def board_layout(dreams: list[dict]) -> dict:
    """Опис дошки для клієнта."""
    inner = [{"type": t, **CELL_INFO[t]} for t in INNER]
    outer = []
    for i, t in enumerate(OUTER):
        cell = {"type": t, **CELL_INFO[t]}
        if t == "dream":
            d = dreams[OUTER_DREAM_POS.index(i) % len(dreams)]
            cell.update(label=d["title"], icon=d["icon"], dream_id=d["id"])
        outer.append(cell)
    return {"inner": inner, "outer": outer}


