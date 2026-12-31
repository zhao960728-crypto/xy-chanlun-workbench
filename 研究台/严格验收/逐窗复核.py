"""用标准库交叉核对 2.15.0 的双币 5 分钟 × 6 根实收、预测评分与逐笔账。
读取仓库原始行情和已导出的预测。生成预测本身由 --pulse-walk 检验。
"""
import csv
import gzip
import io
import json
import math
import struct
import zipfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "研究输出" / "20261231_大盘研判回测"
RAW = ROOT / "行情数据"
MINUTE = 60000
DAY = 1440 * MINUTE
STEP = 30 * MINUTE
START = 1755475200000  # 2025-08-18 UTC
SEPT, DEC, END = 1788220800000, 1796083200000, 1798243200000
PERIODS = {"autumn": (SEPT, DEC), "last": (DEC, END)}
MODELS = ("legacy", "recent", "local", "slow", "new", "late")
SCENARIOS = {"normal": (1, .00045, .0002), "delay": (2, .00045, .0002), "stress": (2, .0005, .0004)}
STRATEGIES = {"old": "legacy", "clock": "local", "all": "new", "oldStrong": "legacy",
              "clockStrong": "local", "strong": "new", "oldExcluded": "legacy", "excluded": "new"}


def near(x, y, label):
    if not math.isclose(x, y, rel_tol=1e-10, abs_tol=1e-9):
        raise AssertionError((label, x, y))


def original(coin):
    folder = RAW / "OKX" / (coin + "-USDT-SWAP") / "1m"
    opens, marks, fees, bars = {}, {}, {}, {}
    group, previous, total = [], None, 0.0
    with zipfile.ZipFile(RAW / "行情附表" / "OKX" / (coin + ".xyq")) as archive:
        assert archive.read("format.txt").strip() == b"XYMARK1,OHLC,100000000,UTC,Int64LE"
        for day in range(START, END, DAY):
            name = str(date(1970, 1, 1) + timedelta(days=day // DAY))
            with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
                lines = csv.reader(f)
                assert next(lines)[:5] == ["open_time_utc_ms", "open", "high", "low", "close"]
                mark = struct.iter_unpack("<qqqq", archive.read(name)) if day >= SEPT else None
                for t in range(day, day + DAY, MINUTE):
                    row = next(lines)
                    assert int(row[0]) == t
                    high, low, close = map(float, row[2:5])
                    assert 0 < low <= close <= high
                    if mark is not None:
                        opens[t] = float(row[1])
                        marks[t + MINUTE] = next(mark)[3] * 1e-8
                    group.append((high, low))
                    if len(group) < 5:
                        continue
                    top, bottom = max(p[0] for p in group), min(p[1] for p in group)
                    if previous is not None:
                        tr = max(top, previous) - min(bottom, previous)
                        total = total + tr if len(bars) <= 14 else total - total / 14 + tr
                    bars[t + MINUTE] = (top, bottom, close, total / 14)
                    previous = close
                    group.clear()
                assert next(lines, None) is None and (mark is None or next(mark, None) is None)
        for r in csv.DictReader(io.StringIO(archive.read("funding.csv").decode("ascii"))):
            t = math.ceil(int(r["actual_time_utc_ms"]) / MINUTE) * MINUTE
            assert t == int(r["booked_utc_ms"])
            if SEPT < t < END:
                assert t not in fees
                fees[t] = float(r["rate"]) * marks[t]
    assert list(fees) == list(range(SEPT + DAY // 3, END, DAY // 3))
    return bars, opens, marks, fees


def validate(rows, bars, start, end):
    assert [r["t"] for r in rows] == list(range(start, end, STEP))
    for r in rows:
        t = r["t"]
        _, _, price, atr = bars[t]
        preceding = [bars[t - i * 5 * MINUTE] for i in range(1, 21)]
        hi = max(x[0] for x in preceding)
        lo = min(x[1] for x in preceding)
        if price > hi:
            lo, hi = hi, bars[t][0]
        elif price < lo:
            lo, hi = bars[t][1], lo
        future = [bars[t + j * 5 * MINUTE][2] for j in range(1, 7)]
        assert r["price"] == price and r["after"] == future and r["gates"] == [lo, hi]
        near(atr, r["atr"], "ATR14")
        actual = next((1 if p > hi else -1 for p in future if p > hi or p < lo), 0)
        assert r["actual"] == actual
        for name in MODELS:
            q = r[name]
            lower, mid, upper = q["quantile"]
            weights = q["weights"]
            assert 0 < lower <= mid <= upper and min(weights) >= -1e-12
            near(sum(weights), 1, name)
            # 权重导出为小数，恢复平手时只容许浮点舍入误差。先区间、再上、再下。
            choice = next(c for c in [0, 1, -1] if weights[1 - c] >= max(weights) - 1e-12)
            assert q["first"] == choice and q["direction"] == (mid > price) - (mid < price)
            near(sum((weights[1 - c] - (actual == c)) ** 2 for c in [1, 0, -1]), q["brier"], name)
            outside = max(0, lower - future[-1], future[-1] - upper)
            near((upper - lower + 10 * outside) / atr, q["interval"], name)
        assert r["strong"] == (abs(r["lean"]) >= .10 and r["new"]["direction"] == r["local"]["direction"])


def score(rows, expected):
    for model in MODELS:
        facts = expected[model]
        matrix = [[0] * 3 for _ in range(3)]
        right = covered = 0
        for r in rows:
            c = r[model]
            matrix[1 - r["actual"]][1 - c["first"]] += 1
            end = r["after"][-1]
            right += (end - r["price"]) * c["direction"] > 0
            covered += c["quantile"][0] <= end <= c["quantile"][2]
        assert facts["n"] == len(rows) and facts["routeMatrix"] == matrix
        assert facts["routeHit"] == sum(matrix[i][i] for i in range(3))
        assert facts["dirHit"] == right and facts["rangeHit"] == covered
        for key in ("interval", "brier"):
            near(math.fsum(r[model][key] for r in rows) / len(rows), facts[key], key)


def ledger(rows, opens, marks, fees, end, ref):
    wait, rate, slip = SCENARIOS[ref["mode"]]
    near(rate * 10000, ref["feeBp"], "手续费")
    near(slip * 10000, ref["slipBp"], "滑点")
    assert wait == ref["lag"]
    name = ref["name"]
    key = STRATEGIES[name]
    value = peak = 100.
    draw = paid = friction = funding = gross = net_bp = gross_bp = 0.
    tail = filtered = neutral = trades = long = wins = count = events = 0

    def mark(x):
        nonlocal peak, draw
        assert x > 0
        peak = max(peak, x)
        draw = max(draw, (peak - x) * 100 / peak)

    for r in rows:
        a = r["t"] + wait * MINUTE
        b = a + STEP
        if b >= end:
            tail += 1
            continue
        if (name in ("oldStrong", "clockStrong", "strong") and not r["strong"]) or (
                name in ("excluded", "oldExcluded") and r["strong"]):
            filtered += 1
            continue
        side = r[key]["direction"]
        if not side:
            neutral += 1
            continue
        trades += 1
        long += side > 0
        base = value
        fill = opens[a] * (1 + side * slip)
        qty = base / (1 + rate) / fill
        value -= qty * fill * rate
        paid += qty * fill * rate
        friction += qty * abs(opens[a] - fill)
        mark(value + qty * side * (opens[a] - fill))
        for t in range(a + MINUTE, b + MINUTE, MINUTE):
            if t in fees:
                payment = fees[t] * qty * side
                value -= payment
                funding += payment
                events += payment != 0
            mark(value + qty * side * (marks[t] - fill))
            count += 1
        out = opens[b] * (1 - side * slip)
        value += qty * (side * (out - fill) - out * rate)
        paid += qty * out * rate
        friction += qty * abs(out - opens[b])
        change = qty * side * (opens[b] - opens[a])
        gross += change
        wins += value > base
        gross_bp += change / base
        net_bp += (value - base) / base
        mark(value)
    assert tail == 1 and tail + filtered + neutral + trades == len(rows)
    result = dict(opportunities=len(rows), complete=len(rows) - tail, tail=tail, filtered=filtered,
                  neutral=neutral, trades=trades, missed=0, unfilled=0, long=long, short=trades - long,
                  positive=wins, marks=count, events=events, coverage=trades / len(rows),
                  executableCoverage=trades / (len(rows) - tail), netPct=value - 100,
                  maxDrawdownPct=draw, grossU=gross, feesU=paid, slipU=friction, fundingU=funding,
                  grossBp=gross_bp * 10000 / trades, netBp=net_bp * 10000 / trades,
                  estimatedFunding=0, estimatedMarks=0)
    assert set(result) == set(ref) - {"period", "symbol", "name", "mode", "lag", "feeBp", "slipBp"}
    for k, v in result.items():
        near(v, ref[k], (ref["symbol"], ref["period"], name, k))
    return count


def run():
    if not __debug__:
        raise RuntimeError("请关闭 Python 的 -O 模式，确保全部校验生效")
    stats = json.loads((REPORT / "回测明细.json").read_bytes())
    by = defaultdict(list)
    with gzip.open(REPORT / "主组逐窗.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            by[r["coin"], r["part"]].append(r)
    checks = marks_seen = 0
    for coin in ["BTC", "ETH"]:
        bars, opens, marks, fees = original(coin)
        for part, (start, end) in PERIODS.items():
            rows = by[coin, part]
            validate(rows, bars, start, end)
            cell, = [r for r in stats["cells"] if r["part"] == part and r["k"] == coin and r["tf"] == 5 and r["h"] == 6]
            score(rows, cell["methods"])
            costs = [r for r in stats["costs"] if r["symbol"] == coin and r["period"] == part]
            assert {(r["mode"], r["name"]) for r in costs} == {(a, b) for a in SCENARIOS for b in STRATEGIES}
            for plan in costs:
                marks_seen += ledger(rows, opens, marks, fees, end, plan)
                checks += 1
            print(coin, part, len(rows), len(costs), flush=True)
        del bars, opens, marks, fees
    rows = [r for a in by.values() for r in a]
    assert len(by) == 4 and len(rows) == 11136 and checks == 96
    for part in ("all", *PERIODS):
        items = [r for r in rows if part == "all" or r["part"] == part]
        score(items, stats["slices"][part]["all"])
        score([r for r in items if r["strong"]], stats["slices"][part]["strong"])
    print("ORIGINS_AND_COSTS_OK", len(rows), len(MODELS), checks, marks_seen)


if __name__ == "__main__":
    run()
