# Дневник прогнозиста — дневной скан матчей
import os, requests
from datetime import datetime

KEY = os.environ["ODDS_API_KEY"]
TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT = os.environ["CHAT_ID"]

LEAGUES = [
    "soccer_epl",                          # АПЛ
    "soccer_spain_la_liga",                # Ла Лига
    "soccer_italy_serie_a",                # Серия А
    "soccer_germany_bundesliga",           # Бундеслига
    "soccer_france_ligue_one",             # Лига 1
    "soccer_uefa_champs_league",           # Лига чемпионов
    "soccer_uefa_europa_league",           # Лига Европы
    "soccer_uefa_europa_conference_league",# Лига конференций
    "soccer_netherlands_eredivisie",       # Нидерланды
    "soccer_portugal_primeira_liga",       # Португалия
    "soccer_belgium_first_div",            # Бельгия
    "soccer_turkey_super_league",          # Турция
    "soccer_russia_premier_league",        # РПЛ
]

def send(text):
    try:
        requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            json={"chat_id": CHAT, "text": text},
            timeout=15,
        )
    except Exception as e:
        print("TG error:", e)

now = datetime.utcnow().strftime("%Y-%m-%d %H:%M")
report = [f"📔 Дневник прогнозиста — прогон {now} UTC", "📡 Радар:"]

total = 0
remaining = "?"
for lg in LEAGUES:
    games = "?"
    lines = 0
    try:
        r = requests.get(
            f"https://api.the-odds-api.com/v4/sports/{lg}/odds",
            params={"apiKey": KEY, "regions": "eu", "markets": "h2h"},
            timeout=20,
        )
        r.raise_for_status()
        data = r.json()
        games = len(data)
        remaining = r.headers.get("x-requests-remaining", "?")
        for m in data:
            # простой фильтр: берем только тоталы по игре (1.65–2.30 среднее)
            if m.get("bookmakers"):
                b = m["bookmakers"][0]
                odds = [o.get("price", 0) for o in b.get("markets", [{}])[0].get("outcomes", [])]
                if odds and 1.65 <= sum(odds) / len(odds) <= 2.30:
                    lines += 1
    except Exception as e:
        print(lg, "error:", e)
    name = {"soccer_epl": "АПЛ", "soccer_spain_la_liga": "Испания",
            "soccer_italy_serie_a": "Италия", "soccer_germany_bundesliga": "Германия",
            "soccer_france_ligue_one": "Франция", "soccer_uefa_champs_league": "ЛЧ",
            "soccer_uefa_europa_league": "ЛЕ", "soccer_uefa_europa_conference_league": "ЛК",
            "soccer_netherlands_eredivisie": "Нидерланды", "soccer_portugal_primeira_liga": "Португалия",
            "soccer_belgium_first_div": "Бельгия", "soccer_turkey_super_league": "Турция",
            "soccer_russia_premier_league": "РПЛ"}[lg]
    report.append(f"{name}: матчей {games}, строк {lines}")
    total += lines if isinstance(lines, int) else 0

report.append(f"Квота API: осталось {remaining}")
report.append(f"Итого строк: {total}")
send("\n".join(report))
print("\n".join(report))
