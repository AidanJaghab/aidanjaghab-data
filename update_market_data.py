import csv
import datetime as dt
import io
import json
import sys
import time
import urllib.request

DATA = "data.json"
UP, DOWN, FLAT = "#34D399", "#F87171", "#A1A1AA"
HEADERS = {"User-Agent": "Mozilla/5.0 (aidanjaghab.netlify.app market data)"}

RATES = [
    ("Fed funds (effective)", "DFF", "Policy rate behind cash yields"),
    ("3-month T-bill", "DGS3MO", "Cash and short-term reserves"),
    ("2-year Treasury", "DGS2", "Short bond ladders"),
    ("10-year Treasury", "DGS10", "Benchmark for bonds and lending"),
    ("30-year Treasury", "DGS30", "Long-duration income"),
    ("2s10s curve spread", "DGS10-DGS2", "Recession and rate signal"),
    ("10-year TIPS real yield", "DFII10", "Return after inflation"),
    ("10-year breakeven inflation", "T10YIE", "Market inflation outlook"),
    ("30-year fixed mortgage", "MORTGAGE30US", "Home purchases and refinancing"),
]

WEI = [
    ("S&P 500", "US", "^GSPC", "index"),
    ("DOW JONES", "US", "^DJI", "index"),
    ("NASDAQ COMPOSITE", "US", "^IXIC", "index"),
    ("NASDAQ 100", "US", "^NDX", "index"),
    ("RUSSELL 2000", "US", "^RUT", "index"),
    ("VIX", "US", "^VIX", "index"),
    ("US 10Y YIELD", "US", "^TNX", "yield"),
    ("GOLD", "US", "GC=F", "index"),
    ("FTSE 100", "UK", "^FTSE", "index"),
    ("DAX 40", "GERMANY", "^GDAXI", "index"),
    ("IBEX 35", "SPAIN", "^IBEX", "index"),
    ("NIKKEI 225", "JAPAN", "^N225", "index"),
]

TAPE_INDEXES = [("S&P 500", "^GSPC"), ("NASDAQ", "^IXIC"), ("DOW", "^DJI")]


def fetch(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode("utf-8")
        except Exception as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise last


def fred_series(series_id):
    text = fetch("https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + series_id)
    rows = [r for r in csv.reader(io.StringIO(text))][1:]
    obs = [(r[0], float(r[1])) for r in rows if len(r) > 1 and r[1] not in ("", ".")]
    return obs[-1]


def yahoo_quote(symbol):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.request.quote(symbol) + "?range=5d&interval=1d"
    data = json.loads(fetch(url))["chart"]["result"][0]
    stamps = data["timestamp"]
    closes = data["indicators"]["quote"][0]["close"]
    points = [(s, c) for s, c in zip(stamps, closes) if c is not None]
    last_time, last = points[-1]
    prev = data["meta"].get("chartPreviousClose") if len(points) < 2 else points[-2][1]
    day = dt.datetime.fromtimestamp(last_time, dt.timezone.utc).date()
    return last, prev, day


def color(change):
    if change > 0:
        return UP
    if change < 0:
        return DOWN
    return FLAT


def arrow(pct):
    return ("▲ " if pct >= 0 else "▼ ") + "%.1f%%" % abs(pct)


def short_date(d):
    return "%d/%d" % (d.month, d.day)


def long_date(d):
    return d.strftime("%b ") + str(d.day)


def main():
    with open(DATA, encoding="utf-8") as f:
        md = json.load(f)
    old_items = {i["sym"]: i for i in md["items"]}
    old_rates = {r["id"]: r for r in md["rates"]}
    old_wei = {w["n"]: w for w in md["wei"]}
    failures = []

    fred = {}
    for _, sid, _ in RATES:
        if "-" in sid:
            continue
        try:
            fred[sid] = fred_series(sid)
        except Exception:
            failures.append(sid)
    for extra in ("UNRATE",):
        try:
            fred[extra] = fred_series(extra)
        except Exception:
            failures.append(extra)

    rates = []
    for name, sid, use in RATES:
        row = dict(old_rates.get(sid, {"n": name, "id": sid, "v": "", "d": "", "u": use}))
        row.update({"n": name, "id": sid, "u": use})
        if sid == "DGS10-DGS2" and "DGS10" in fred and "DGS2" in fred:
            bp = round((fred["DGS10"][1] - fred["DGS2"][1]) * 100)
            row["v"] = ("+" if bp >= 0 else "") + "%d bp" % bp
            row["d"] = short_date(dt.date.fromisoformat(max(fred["DGS10"][0], fred["DGS2"][0])))
        elif sid in fred:
            day, val = fred[sid]
            row["v"] = "%.2f%%" % val
            row["d"] = short_date(dt.date.fromisoformat(day))
        rates.append(row)

    quotes = {}
    symbols = [s for _, _, s, _ in WEI] + list(md.get("watch", []))
    for sym in symbols:
        if sym in quotes:
            continue
        try:
            quotes[sym] = yahoo_quote(sym)
        except Exception:
            failures.append(sym)

    wei = []
    for name, region, sym, kind in WEI:
        row = dict(old_wei.get(name, {"n": name, "r": region, "v": "", "ch": "", "c": FLAT}))
        if sym in quotes:
            last, prev, _ = quotes[sym]
            if kind == "yield":
                bp = (last - prev) * 100
                row.update({"v": "%.2f%%" % last, "ch": "%+.1f bp" % bp, "c": color(bp)})
            else:
                pct = (last / prev - 1) * 100
                digits = 0 if last >= 10000 else 2
                row.update({"v": "{:,.{}f}".format(last, digits), "ch": "%+.2f%%" % pct, "c": color(pct)})
        wei.append(row)

    items = []
    for sym in md.get("watch", []):
        row = dict(old_items.get(sym, {"sym": sym, "val": "", "arrow": "", "color": FLAT}))
        if sym in quotes:
            last, prev, _ = quotes[sym]
            pct = (last / prev - 1) * 100
            row.update({"sym": sym, "val": "${:,.2f}".format(last), "arrow": arrow(pct), "color": color(pct)})
        items.append(row)
    for label, sym in TAPE_INDEXES:
        row = dict(old_items.get(label, {"sym": label, "val": "", "arrow": "", "color": FLAT}))
        if sym in quotes:
            last, prev, _ = quotes[sym]
            pct = (last / prev - 1) * 100
            row.update({"val": "{:,.0f}".format(last), "arrow": ("▲ " if pct >= 0 else "▼ ") + "%.2f%%" % abs(pct), "color": color(pct)})
        items.append(row)
    for label, sid in (("UST 10Y", "DGS10"), ("FED FUNDS", "DFF"), ("UNEMP", "UNRATE")):
        row = dict(old_items.get(label, {"sym": label, "val": "", "arrow": "●", "color": FLAT}))
        if sid in fred:
            row["val"] = ("%.1f%%" if sid == "UNRATE" else "%.2f%%") % fred[sid][1]
        items.append(row)

    us_days = [quotes[s][2] for s in ("^GSPC", "^IXIC", "^DJI") if s in quotes]
    intl_days = [quotes[s][2] for s in ("^FTSE", "^GDAXI", "^IBEX", "^N225") if s in quotes]
    if us_days:
        us_day = max(us_days)
        md["asOfLine"] = "Prices: %s close · Rates: FRED" % long_date(us_day)
        note = "US: %s close." % long_date(us_day)
        if intl_days:
            note += " Europe and Japan: latest close as of %s." % long_date(max(intl_days))
        md["weiNote"] = note

    md.update({"items": items, "rates": rates, "wei": wei})
    md["updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(md, f, ensure_ascii=False, indent=1)
    print("Updated. Failed:", ", ".join(failures) if failures else "none")
    if not quotes and not fred:
        sys.exit(1)


if __name__ == "__main__":
    main()
