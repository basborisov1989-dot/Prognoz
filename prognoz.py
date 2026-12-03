# -*- coding: utf-8 -*-
# Дневник прогнозиста — полностью самодостаточный скрипт
# Ключи берутся из GitHub Secrets, в коде их нет

import os
import math
import requests
from datetime import datetime, timedelta, timezone

# ================= НАСТРОЙКИ =================
ODDS_API_KEY = os.environ.get("ODDS_API_KEY")
FD_API_KEY   = os.environ.get("FOOTBALL_DATA_KEY")
TG_TOKEN     = os.environ.get("TELEGRAM_TOKEN")
TG_CHAT      = os.environ.get("TELEGRAM_CHAT_ID")

HOURS = 24            # окно поиска матчей: сейчас + N часов
ODDS_MIN = 1.50       # минимальный кэф
ODDS_MAX = 2.40       # максимальный кэф
EDGE_MIN = 1.15       # преимущество от 15%
EDGE_MAX = 1.30       # до 30% — выше модель скорее бредит
FALLBACK_PROB_MIN = 0.99   # прогнозы «по кэзам» без статистики — отключены
MP_MIN = 0.65         # вероятность по модели от 65%
MP_MAX = 0.80         # и до 80% — слишком сладкое не берём
TOP = 4               # максимум прогнозов за день

LEAGUES = [
    {"label": "Англия",   "odds": "soccer_epl",                "fd": "PL"},
    {"label": "Испания",  "odds": "soccer_spain_la_liga",      "fd": "PD"},
    {"label": "Италия",   "odds": "soccer_italy_serie_a",      "fd": "SA"},
    {"label": "Германия", "odds": "soccer_germany_bundesliga", "fd": "B1"},
    {"label": "Франция",  "odds": "soccer_france_ligue_one",   "fd": "FL1"},
]

MSK = timezone(timedelta(hours=3))
# =============================================


def norm_name(s):
    s = (s or "").lower().strip()
    out = []
    for ch in s:
        out.append(ch if ch.isalpha() or ch == " " else " ")
    return " ".join("".join(out).split())


def names_match(a, b):
    if a == b:
        return True
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    ta, tb = a.split(), b.split()
    if ta and tb and ta[0] == tb[0] and len(ta[0]) >= 4:
        return True
    return False


def fmt_pct(x):
    return f"{x * 100:.0f}%"


def fd_league_stats(code):
    """Статистика лиги с football-data.org: голы дома/в гостях по командам."""
    try:
        r = requests.get(
            f"https://api.football-data.org/v4/competitions/{code}/matches",
            headers={"X-Auth-Token": FD_API_KEY},
            params={"status": "FINISHED"},
            timeout=30,
        )
        if r.status_code != 200:
            return None, f"API {r.status_code}"
        matches = r.json().get("matches", [])
    except Exception as e:
        return None, str(e)

    teams = {}
    lg_home, lg_away, games = 0.0, 0.0, 0
    for mt in matches[-200:]:
        h = mt.get("homeTeam") or {}
        a = mt.get("awayTeam") or {}
        sc = mt.get("score") or {}
        hs = (sc.get("fullTime") or {}).get("home")
        asg = (sc.get("fullTime") or {}).get("away")
        if hs is None or asg is None:
            continue
        hn = norm_name(h.get("name") or "?")
        an = norm_name(a.get("name") or "?")
        th = teams.setdefault(hn, {"h_m": 0, "h_s": 0, "h_c": 0, "a_m": 0, "a_s": 0, "a_c": 0})
        ta = teams.setdefault(an, {"h_m": 0, "h_s": 0, "h_c": 0, "a_m": 0, "a_s": 0, "a_c": 0})
        th["h_m"] += 1; th["h_s"] += hs; th["h_c"] += asg
        ta["a_m"] += 1; ta["a_s"] += asg; ta["a_c"] += hs
        lg_home += hs; lg_away += asg; games += 1

    if games < 20:
        return None, "мало матчей"
    stats = {"teams": teams, "lg_home": lg_home / games, "lg_away": lg_away / games}
    return stats, None


def expected_goals(stats, home, away):
    """Ожидаемые голы: сила атаки против силы обороны, с поправкой на хозяев/гостей."""
    t = stats["teams"]
    h = t.get(norm_name(home))
    a = t.get(norm_name(away))
    if not h or not a:
        return None
    if h["h_m"] == 0 or a["a_m"] == 0:
        return None
    lgh, lga = stats["lg_home"], stats["lg_away"]
    h_att = (h["h_s"] / h["h_m"]) / lgh
    h_def = (h["h_c"] / h["h_m"]) / lga
    a_att = (a["a_s"] / a["a_m"]) / lga
    a_def = (a["a_c"] / a["a_m"]) / lgh
    lh = lgh * h_att * a_def
    la = lga * a_att * h_def
    return max(0.2, min(lh, 4.5)), max(0.2, min(la, 4.5))


def score_matrix(lh, la):
    """Матрица счёта по распределению Пуассона."""
    n = 10
    ph = [math.exp(-lh) * lh ** k / math.factorial(k) for k in range(n)]
    pa = [math.exp(-la) * la ** k / math.factorial(k) for k in range(n)]
    m = [[ph[i] * pa[j] for j in range(n)] for i in range(n)]
    s = sum(sum(r) for r in m) or 1.0
    return [[v / s for v in row] for row in m]


def model_prob(key, outcome, home_n, away_n, mx):
    """Вероятность исхода по матрице счёта."""
    n = len(mx)
    if key == "h2h":
        name = norm_name(outcome.get("name") or "")
        if names_match(name, home_n):
            return sum(mx[i][j] for i in range(n) for j in range(n) if i > j)
        if names_match(name, away_n):
            return sum(mx[i][j] for i in range(n) for j in range(n) if i < j)
        if name.startswith("draw") or "ничья" in name:
            return sum(mx[i][i] for i in range(n))
        return None
    if key == "totals":
        pts = outcome.get("points")
        if pts is None:
            return None
        name = (outcome.get("name") or "").lower()
        tot = [(i + j, mx[i][j]) for i in range(n) for j in range(n)]
        if name.startswith("over"):
            return sum(v for p, v in tot if p > pts)
        if name.startswith("under"):
            return sum(v for p, v in tot if p < pts)
        return None
    if key == "spreads":
        pts = outcome.get("points")
        if pts is None:
            return None
        name = norm_name(outcome.get("name") or "")
        if names_match(name, home_n):
            return sum(mx[i][j] for i in range(n) for j in range(n) if (i - j) + pts > 0)
        if names_match(name, away_n):
            return sum(mx[i][j] for i in range(n) for j in range(n) if (j - i) - pts > 0)
        return None
    return None


def bet_label(key, outcome):
    if key == "h2h":
        return f"Победа {outcome.get('name')}"
    if key == "totals":
        side = "Больше" if (outcome.get("name") or "").lower().startswith("over") else "Меньше"
        return f"Тотал {outcome.get('points')} {side}"
    if key == "spreads":
        return f"Фора {outcome.get('points')} {outcome.get('name')}"
    return outcome.get("name") or "?"


def send(text):
    try:
        for i in range(0, len(text), 4000):
            requests.post(
                f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                data={"chat_id": TG_CHAT, "text": text[i:i + 4000]},
                timeout=30,
            )
    except Exception:
        pass


now = datetime.now(timezone.utc)
report = ["📋 Дневник прогнозиста — " + now.astimezone(MSK).strftime("%d.%m %H:%M") + " Минск"]
all_picks = []
total = 0
remains = "?"

for lg in LEAGUES:
    label = lg["label"]
    fd_code = lg["fd"]

    stats, err = (None, None)
    if fd_code:
        stats, err = fd_league_stats(fd_code)

    try:
        r = requests.get(
            f"https://api.the-odds-api.com/v4/sports/{lg['odds']}/odds",
            params={
                "apiKey": ODDS_API_KEY,
                "regions": "eu",
                "markets": "h2h,totals,spreads",
                "oddsFormat": "decimal",
            },
            timeout=30,
        )
        if r.status_code != 200:
            report.append(f"⚠ {label}: API вернул {r.status_code}")
            continue
        rem = r.headers.get("x-requests-remaining")
        if rem is not None:
            remains = rem
        events = r.json()
    except Exception as e:
        report.append(f"⚠ {label}: ошибка {e}")
        continue

    if err:
        report.append(f"⚠ {label}: статистика недоступна ({err}) — по кэзам")
        stats = None

    in_window = 0
    picks = []
    for m in events:
        try:
            kick = datetime.fromisoformat(m["commence_time"].replace("Z", "+00:00"))
        except Exception:
            continue
        if not (now <= kick <= now + timedelta(hours=HOURS)):
            continue
        in_window += 1
        home = m.get("home_team") or "?"
        away = m.get("away_team") or "?"
        bookmakers = m.get("bookmakers") or []
        if not bookmakers:
            continue
        markets = bookmakers[0].get("markets") or []

        home_n, away_n = norm_name(home), norm_name(away)
        mx = None
        if stats:
            eg = expected_goals(stats, home, away)
            if eg:
                mx = score_matrix(eg[0], eg[1])

        cands = []
        for mk in markets:
            key = mk.get("key")
            outcomes = mk.get("outcomes") or []
            if not outcomes:
                continue
            if mx is not None:
                for o in outcomes:
                    price = o.get("price") or 0
                    if not (ODDS_MIN <= price <= ODDS_MAX):
                        continue
                    mp = model_prob(key, o, home_n, away_n, mx)
                    if mp is None:
                        continue
                    edge = mp * price
                    if edge < EDGE_MIN:
                        continue
                    if edge > EDGE_MAX:
                        continue
                    if mp < MP_MIN:
                        continue
                    if mp > MP_MAX:
                        continue
                    cands.append((edge, mp, price, bet_label(key, o)))
            else:
                prices = [o.get("price") or 0 for o in outcomes]
                if not prices or min(prices) <= 0:
                    continue
                inv = [1 / p for p in prices]
                s = sum(inv)
                for o, iv in zip(outcomes, inv):
                    price = o.get("price") or 0
                    prob = iv / s
                    if not (ODDS_MIN <= price <= ODDS_MAX):
                        continue
                    if prob < FALLBACK_PROB_MIN:
                        continue
                    edge = prob * price
                    if edge < EDGE_MIN:
                        continue
                    if edge > EDGE_MAX:
                        continue
                    if prob < MP_MIN:
                        continue
                    if prob > MP_MAX:
                        continue
                    cands.append((edge, prob, price, bet_label(key, o)))

        if not cands:
            continue
        cands.sort(key=lambda x: -x[0])
        edge, mp, price, bet = cands[0]
        start = kick.astimezone(MSK).strftime("%d.%m %H:%M") + " Минск"
        tail = f"Кэф: {price} | По модели: {fmt_pct(mp)} (у букмекера: {fmt_pct(1 / price)})"
        picks.append((edge, f"⚽ {label}\n{home} — {away}\n{start}\nСтавка: {bet}\n{tail}\nПреимущество: {round((edge - 1) * 100)}%"))

    report.append(f"{label}: матчей в окне {in_window}, кандидатов {len(picks)}")
    all_picks.extend(picks)

all_picks.sort(key=lambda x: -x[0])
all_picks = all_picks[:TOP]
total = len(all_picks)

report.append(f"Квота линий: осталось {remains}")
report.append(f"Итого прогнозов: {total}")

send("\n".join(report))
for p in all_picks:
    send(p[1])
        
