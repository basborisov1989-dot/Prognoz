# Дневник прогнозиста — дневной скан матчей
import os, requests
from datetime import datetime, timezone, timedelta

KEY = os.environ["ODDS_API_KEY"]
TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT = os.environ["CHAT_ID"]

LEAGUES = [
    ("soccer_epl", "АПЛ"),
    ("soccer_spain_la_liga", "Испания"),
    ("soccer_italy_serie_a", "Италия"),
    ("soccer_germany_bundesliga", "Германия"),
    ("soccer_france_ligue_one", "Франция"),
    ("soccer_uefa_champs_league", "ЛЧ"),
    ("soccer_uefa_europa_league", "ЛЕ"),
    ("soccer_uefa_europa_conference_league", "ЛК"),
    ("soccer_netherlands_eredivisie", "Нидерланды"),
    ("soccer_portugal_primeira_liga", "Португалия"),
    ("soccer_belgium_first_div", "Бельгия"),
    ("soccer_turkey_super_league", "Турция"),
    ("soccer_russia_premier_league", "РПЛ"),
]

PROB_MIN = 0.70   # минимальная вероятность для попадания в подборку
ODDS_MAX = 1.75   # не берём кэфы выше этой планки
TOP = 2           # сколько лучших матчей показывать на лигу

def send(text):
    chunks = [text[i:i + 3500] for i in range(0, len(text), 3500)]
    for ch in chunks:
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                json={"chat_id": CHAT, "text": ch},
                timeout=15,
            )
            if r.status_code != 200:
                requests.post(
                    f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                    json={"chat_id": CHAT, "text": "Ошибка отправки: " + r.text[:300]},
                    timeout=15,
                )
        except Exception as e:
            print("TG error:", e)


def best_pick(outs):
    prices = [o.get("price") or 0 for o in outs]
    if not prices or min(prices) <= 0:
        return None
    inv = [1 / p for p in prices]
    s = sum(inv)
    i = inv.index(max(inv))
    return inv[i] / s, prices[i], outs[i]

def fmt_point(p):
    if p is None:
        return "?"
    return f"{p:+g}".replace(".0", "", 1) if p == int(p) else f"{p:+g}".replace(".", ",")

report = [f"📒 Дневник прогнозиста — прогон {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", "🛰 Радар:"]
total = 0
remains = "?"

for key, name in LEAGUES:
    games = "?"
    picks = []
    try:
        r = requests.get(
            f"https://api.the-odds-api.com/v4/sports/{key}/odds",
            params={"apiKey": KEY, "regions": "eu", "markets": "spreads,totals"},
            timeout=20,
        )
        r.raise_for_status()
        data = r.json()
        games = len(data)
        remains = r.headers.get("x-requests-remaining", "?")
        for m in data:
            bks = m.get("bookmakers") or []
            mkts = bks[0].get("markets") if bks else []
            cands = []
            for mk in mkts:
                outs = mk.get("outcomes") or []
                k = mk.get("key")
                if k == "spreads":
                    # перебираем ВСЕ линии фор, включая четвертные (-0.25, +0.75...)
                    lines = sorted({o.get("point") for o in outs if o.get("point") is not None})
                    for line in lines:
                        pick = best_pick([o for o in outs if o.get("point") == line])
                        if pick:
                            prob, price, o = pick
                            bet = f"фора {fmt_point(line)} {o.get('name','?')}"
                            cands.append((prob, price, bet))
                elif k == "totals":
                    # перебираем ВСЕ линии тотала: 1.5, 2.0, 2.5, 3.0, 3.5...
                    lines = sorted({o.get("point") for o in outs if o.get("point") is not None})
                    for line in lines:
                        pick = best_pick([o for o in outs if o.get("point") == line])
                        if pick:
                            prob, price, o = pick
                            side = "больше" if str(o.get("name", "")).startswith("Over") else "меньше"
                            cands.append((prob, price, f"тотал {side} {fmt_point(line)}"))
            if not cands:
                continue
            prob, price, bet = max(cands)
            if prob >= PROB_MIN and price <= ODDS_MAX:
                start = m.get("commence_time", "")[:16].replace("T", " ")
                picks.append((prob, (
                    f"⚽ {name}: {m.get('home_team','?')} — {m.get('away_team','?')}\n"
                    f"Начало: {start} UTC\n"
                    f"Ставка: {bet} (кэф {price})\n"
                    f"Вероятность: {prob:.0%}"
                )))
    except Exception as e:
        print(key, "error:", e)
    picks.sort(key=lambda x: -x[0])
    top = [t for _, t in picks[:TOP]]
    report.append(f"{name}: матчей {games}, прогнозов {len(top)}")
    report.extend(top)
    total += len(top)

report.append(f"Квота API: осталось {remains}")
report.append(f"Итого прогнозов: {total}")
send("\n\n".join(report))
print("\n\n".join(report))
    
