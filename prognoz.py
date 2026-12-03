import os
import math
import traceback
import requests
from datetime import datetime, timezone, timedelta

ODDS_KEY = os.environ.get("ODDS_API_KEY", "")
FD_KEY = os.environ.get("FD_API_KEY", "")
TOKEN = os.environ.get("TG_TOKEN", "")
CHAT = os.environ.get("TG_CHAT", "")

BASE_ODDS = "https://api.the-odds-api.com/v4"
BASE_FD = "https://api.football-data.org/v4"

HOURS = 24
ODDS_MIN = 1.50
ODDS_MAX = 2.40
TOP = 2
EDGE_MIN = 1.10
FALLBACK_PROB_MIN = 0.60
MAX_GOALS = 8

LEAGUES = [
    ("soccer_epl", "Англия", "PL"),
    ("soccer_spain_la_liga", "Испания", "PD"),
    ("soccer_italy_serie_a", "Италия", "SA"),
    ("soccer_germany_bundesliga", "Германия", "BL1"),
    ("soccer_france_ligue_one", "Франция", "FL1"),
    ("soccer_uefa_champs_league", "Лига чемпионов", "CL"),
    ("soccer_netherlands_eredivisie", "Нидерланды", "DED"),
    ("soccer_portugal_primeira_liga", "Португалия", "PPL"),
    ("soccer_uefa_europa_league", "Лига Европы", None),
    ("soccer_uefa_europa_conference_league", "Лига конференций", None),
    ("soccer_belgium_first_div", "Бельгия", None),
    ("soccer_turkey_super_league", "Турция", None),
    ("soccer_russia_premier_league", "РПЛ", None),
]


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
                print("TG error:", r.text[:300])
        except Exception as e:
            print("TG error:", e)


def fmt_pct(x):
    return str(int(round(x * 100))) + "%"


def fmt_point(p):
    if p is None:
        return ""
    f = float(p)
    if f == int(f):
        return f"{int(f):+d}" if int(f) != 0 else "0"
    return f"{f:+g}"


def norm_name(s):
    s = (s or "").lower()
    for c in ".,'’":
        s = s.replace(c, "")
    s = s.replace("-", " ").replace("&", " ")
    return " ".join(s.split())


def match_team(name, stats):
    n = norm_name(name)
    if n in stats:
        return stats[n]
    toks = set(n.split())
    best, best_score = None, 0
    for key in stats:
        common = len(toks & set(key.split()))
        if common > best_score:
            best, best_score = key, common
    return stats[best] if best_score >= 1 else None


def poisson_p(lam, k):
    return math.exp(-lam) * (lam ** k) / math.factorial(k)


def score_matrix(lh, la):
    return [[poisson_p(lh, i) * poisson_p(la, j) for j in range(MAX_GOALS + 1)]
            for i in range(MAX_GOALS + 1)]


def p_home(mx):
    return sum(mx[i][j] for i in range(MAX_GOALS + 1) for j in range(MAX_GOALS + 1) if i > j)


def p_draw(mx):
    return sum(mx[i][i] for i in range(MAX_GOALS + 1))


def p_away(mx):
    return 1.0 - p_home(mx) - p_draw(mx)


def p_over(mx, point):
    return sum(mx[i][j] for i in range(MAX_GOALS + 1) for j in range(MAX_GOALS + 1) if i + j > point)


def p_hand_home(mx, point):
    return sum(mx[i][j] for i in range(MAX_GOALS + 1) for j in range(MAX_GOALS + 1) if i - j + point > 0)


def p_hand_away(mx, point):
    return sum(mx[i][j] for i in range(MAX_GOALS + 1) for j in range(MAX_GOALS + 1) if j - i + point > 0)


def fd_league_stats(code):
    try:
        r = requests.get(
            f"{BASE_FD}/competitions/{code}/standings",
            headers={"X-Auth-Token": FD_KEY},
            timeout=30,
        )
        if r.status_code != 200:
            return None, f"API вернул {r.status_code}"
        data = r.json()
        stats = {}
        tot_gf = tot_ga = tot_pl = 0
        for st in data.get("standings", []):
            if st.get("type") != "TOTAL":
                continue
            for row in st.get("table", []):
                team = (row.get("team") or {}).get("name") or ""
                pl = row.get("playedGames") or 0
                if pl < 4:
                    continue
                gf = row.get("goalsFor") or 0
                ga = row.get("goalsAgainst") or 0
                stats[norm_name(team)] = (gf / pl, ga / pl)
                tot_gf += gf
                tot_ga += ga
                tot_pl += pl
        if len(stats) < 10:
            return None, "мало команд со статистикой"
        avg = tot_gf / max(tot_pl, 1)
        return {"teams": stats, "avg": avg}, None
    except Exception as e:
        return None, str(e)


def expected_goals(st, home, away):
    hs = match_team(home, st["teams"])
    as_ = match_team(away, st["teams"])
    if hs is None or as_ is None:
        return None
    avg = st["avg"]
    lh = min(max(avg * hs[0] * as_[1] * 1.12, 0.2), 4.0)
    la = min(max(avg * as_[0] * hs[1] * 0.88, 0.2), 4.0)
    return lh, la


def model_prob(key, o, home_n, away_n, mx):
    if key == "h2h":
        n = norm_name(o["name"])
        if n == "draw":
            return p_draw(mx)
        if n == home_n:
            return p_home(mx)
        if n == away_n:
            return p_away(mx)
        return None
    point = o.get("point")
    if point is None or float(point) == int(float(point)):
        return None
    if key == "totals":
        return p_over(mx, float(point)) if o["name"] == "Over" else (1.0 - p_over(mx, float(point)))
    if key == "spreads":
        if norm_name(o["name"]) == home_n:
            return p_hand_home(mx, float(point))
        if norm_name(o["name"]) == away_n:
            return p_hand_away(mx, float(point))
    return None


def bet_label(key, o):
    if key == "h2h":
        return f"Победа: {o['name']}"
    if key == "totals":
        side = "Больше" if o["name"] == "Over" else "Меньше"
        return f"Тотал {fmt_point(o.get('point'))} {side}"
    return f"Фора {fmt_point(o.get('point'))} {o['name']}"


def main():
    now = datetime.now(timezone.utc)
    report = [f"📔 Дневник прогнозиста — прогон {now.strftime('%d.%m %H:%M')} UTC"]
    all_picks = []
    total = 0
    remains = "?"

    for odds_key, label, fd_code in LEAGUES:
        try:
            r = requests.get(
                f"{BASE_ODDS}/sports/{odds_key}/odds",
                params={
                    "apiKey": ODDS_KEY,
                    "regions": "eu",
                    "markets": "h2h,totals,spreads",
                    "oddsFormat": "decimal",
                },
                timeout=30,
            )
            if r.status_code != 200:
                report.append(f"⚠️ {label}: API вернул {r.status_code}")
                continue
            rem = r.headers.get("x-requests-remaining")
            if rem is not None:
                remains = rem
            events = r.json()
        except Exception as e:
            report.append(f"⚠️ {label}: ошибка {e}")
            continue

        stats = None
        if fd_code:
            stats, err = fd_league_stats(fd_code)
            if err:
                report.append(f"⚠️ {label}: статистика недоступна ({err}) — по кэфам")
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
                        cands.append((edge, mp, price, bet_label(key, o), True))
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
                        cands.append((prob, prob, price, bet_label(key, o), False))

            if not cands:
                continue
            start = kick.strftime("%d.%m %H:%M") + " UTC"
            for edge, mp, price, bet, from_model in cands:
                if from_model:
                    tail = f"Кэф: {price} | По модели: {fmt_pct(mp)} (у букмекера: {fmt_pct(1 / price)})"
                else:
                    tail = f"Кэф: {price} | Вероятность: {fmt_pct(mp)}"
                picks.append((edge,
                    f"⚽ {label}\n{home} — {away}\n{start}\nСтавка: {bet}\n{tail}\nПреимущество: {round((edge - 1) * 100)}%"))

        picks.sort(key=lambda x: -x[0])
        top = [p[1] for p in picks[:TOP]]
        mode = "модель" if stats else "по кэфам"
        report.append(f"{label}: матчей в окне {in_window}, прогнозов {len(top)} ({mode})")
        all_picks.extend(top)
        total += len(top)

    report.append(f"Квота линий: осталось {remains}")
    report.append(f"Итого прогнозов: {total}")

    send("\n".join(report))
    for p in all_picks:
        send(p)


send("🚀 Прогон запущен — начинаю сбор данных")

try:
    main()
except Exception:
    send("❌ Ошибка прогона:\n" + traceback.format_exc()[:3000])
    raise
               
