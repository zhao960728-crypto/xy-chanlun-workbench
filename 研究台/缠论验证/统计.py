"""逐根底稿的事后评分。不能被盘面读取。Python 3.10+、NumPy 即可。"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np

DAY = 86400000
BJ = timezone(timedelta(hours=8))
MAIN = ('原始首报', '首报增强', '精选预判', '快验', '回踩观察')
POINTS = ('全部', '一类', '二类', '三类', '类二')
SEGMENTS = ('开发', '选型复核', '最终留段')
STARTS = ('development', 'selection', 'validation', 'end')


def clock(t):
    return datetime.fromtimestamp(t/1000, BJ).strftime('%Y-%m-%d %H:%M') if np.isfinite(t) else ''


def pct(a, b):
    return round(float(a*100/b), 3) if b else None


def measure(x, q=None):
    if not len(x):
        return None
    return round(float(np.mean(x) if q is None else np.percentile(x, q)), 4)


def table(path, data):
    if not data:
        return
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)


def read(root, tf, kind):
    rows = []
    for m in ('BTC', 'ETH'):
        with (root/f'{m}_{tf}_{kind}.csv').open(encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            names = next(reader)
            rows.extend(reader)
    arrays = {}
    for k, name in enumerate(names):
        if name in ('id', 'status', 'reason'):
            arrays[name] = np.array([r[k] for r in rows])
        else:
            arrays[name] = np.array([float(r[k]) if r[k] else np.nan for r in rows])
    d = SimpleNamespace(**arrays, width=tf*60000, tf=tf)
    d.market = np.array([s[:3] for s in d.id])
    d.point = np.where(d.follow > 0, 4, d.kind).astype(int)
    ids = {}
    d.code = np.array([ids.setdefault((s, int(k)), len(ids)) for s, k in zip(d.id, d.follow)])
    d.key = d.code * (int(d.version.max())+1) + d.version.astype(int)
    return d


def first(d, mask, versions=False):
    rows = np.flatnonzero(mask)
    keys = (d.key if versions else d.code)[rows]
    return rows[np.sort(np.unique(keys, return_index=True)[1])]


def rules(d, versions=False):
    # 重做门槛和首报去重，检查 CSV 与桌面使用的状态机是否一致。
    x = (d.extending > 0) & (d.span >= 4)
    o = d.opposite > 0
    ok = d.eligible > 0
    picked = ok & x
    quick = ok & ((x & (d.move >= 2.5)) | (o & (d.move >= 1.25)))
    raw = first(d, d.wait == 0, versions)
    result = {
        '原始首报': raw,
        '首报增强': raw[(ok & (d.move >= 1.5))[raw]],
        '精选预判': first(d, picked, versions),
        '快验': first(d, quick, versions),
        '回踩观察': first(d, ok & (d.fastSeen > 0) & (d.move >= 1) & (d.drawdown >= 1.5), versions)
    }
    if versions:
        return result
    for name, values in [('原始首报', d.first), ('首报增强', d.first*d.impulse),
                         ('精选预判', d.firstSelected), ('快验', d.firstQuick)]:
        if not np.array_equal(result[name], np.flatnonzero(values)):
            raise ValueError(f'{d.tf} {name} 和引擎首报不一致')
    if not (np.array_equal(picked, d.selected > 0) and np.array_equal(quick, d.quick > 0)):
        raise ValueError('逐版本达标条件不一致')
    for n in (1, 2, 3, 4, 5, 6, 8):
        result[f'单等{n}根'] = first(d, d.wait >= n)
    for n in (4, 5, 6, 7, 8):
        result[f'极值后等到{n}根'] = first(d, d.age >= n)
    for n in (1.5, 2, 2.5):
        result[f'单看{n}ATR'] = first(d, d.move >= n)
    result['顺向MACD柱'] = first(d, d.momentum > 0)
    result['三跨距加幅度或四跨距'] = first(d, ok & (x | ((d.span >= 3) & (d.extending > 0) & (d.move >= 1.5))))
    result['四跨距未查上级段'] = first(d, x)
    result['反向分型初现'] = first(d, o & ok)
    for a, b in ((2, 1.5), (2.5, 1), (2.5, 1.5), (3, 1.5)):
        result[f'阈值{a}/{b}'] = first(d, ok & ((x & (d.move >= a)) | (o & (d.move >= b))))
    return result


def validate(d, s, raw, strict, hi):
    if np.any((d.at-d.seen) != d.wait*d.width) or np.any(d.at <= d.extreme):
        raise ValueError('版本出现时刻校验失败')
    if len(strict) != len(s.at) or len(raw) != len(set(d.code)):
        raise ValueError('有重复或缺失的编号')
    if (np.any(d.resolved <= d.at) or np.any(d.resolved > np.minimum(d.at + 48*d.width, hi))
            or np.any((d.match == 1) != (d.status == '原极值确认'))):
        raise ValueError('核验时界有误')
    # 所有逐根命中都在原严格确认表中查找，逐一核对腿、方向、跟随、时间和原价。
    for i in np.flatnonzero(d.match > 0):
        j = strict.get((d.id[i], d.follow[i], d.resolved[i]))
        if j is None or d.extreme[i] != s.extreme[j] or d.price[i] != s.price[j] or d.side[i] != s.side[j]:
            raise ValueError(f'命中找不到原极值确认 {d.id[i]}')


def restrict(d, rows, market, point, side):
    if market != '双币':
        rows = rows[d.market[rows] == market]
    if point != '全部':
        rows = rows[d.point[rows] == POINTS.index(point)]
    if side != '双向':
        rows = rows[d.side[rows] == (1 if side == '买' else -1)]
    return rows


def within(d, rows, lo, hi, last=False):
    return rows[(d.at[rows] >= lo) & (d.at[rows] < hi+int(last))]


def scoring(d, rows, hi, bars):
    ix = rows[d.at[rows] <= hi - d.width*48]
    n = len(ix)
    hits = ix[d.match[ix] > 0]
    lead = (d.resolved[hits]-d.at[hits])/d.width
    if not (np.isfinite(d.move6[ix]).all() and np.isfinite(d.boundary[ix]).all()):
        raise ValueError('成熟样本缺少六根或十二根结果')
    return {
        '提示': n, '命中': len(hits), '未中': n-len(hits), '原极值确认率%': pct(len(hits), n),
        '尾端剔除': len(rows)-n, '每千根提示': round(1000*n/bars, 3) if bars else None,
        '提示距极值P50': measure(d.age[ix], 50), '等待版本P50': measure(d.wait[ix], 50),
        '命中提前P50': measure(lead, 50), '命中提前均值': measure(lead),
        '命中提前P10': measure(lead, 10), '命中提前P90': measure(lead, 90),
        '六根顺向%': pct(np.sum(d.move6[ix] > 0), n), '六根均值bp': measure(d.move6[ix]*1e4),
        '顺向先达%': pct(np.sum(d.boundary[ix] > 0), n), '逆向先达%': pct(np.sum(d.boundary[ix] < 0), n),
        '未触达%': pct(np.sum(d.boundary[ix] == 0), n),
        '六根顺向数':int(np.sum(d.move6[ix] > 0)), '顺向先达数':int(np.sum(d.boundary[ix] > 0))
    }


def coverage(s, ix, gain):
    lead = gain[ix]
    age = s.age[ix]
    adjusted = age-lead
    n = len(ix)
    covered = int(np.sum(lead > 0))
    return {
        '严格点': n, '提前覆盖': covered, '未提前': n-covered, '严格点覆盖%': pct(covered, n),
        '早至少3根%': pct(np.sum(lead >= 3), n), '早至少6根%': pct(np.sum(lead >= 6), n),
        '严格延迟P50': measure(age, 50), '严格延迟P90': measure(age, 90), '严格延迟均值': measure(age),
        '含回退延迟P50': measure(adjusted, 50), '含回退延迟P90': measure(adjusted, 90),
        '含回退延迟均值': measure(adjusted), '全体平均提前': measure(lead)
    }


def gains(d, s, strict, rows, lo):
    saved = np.zeros(len(s.at), dtype=int)
    for i in rows[(d.match[rows] > 0) & (d.at[rows] >= lo)]:
        j = strict[d.id[i], d.follow[i], d.resolved[i]]
        if saved[j]:
            raise ValueError('同一正式点重复计入覆盖')
        saved[j] = (s.at[j]-d.at[i])//d.width
    return saved


def price_timing(d, s, strict, rows, hi):
    """只比较同极值最终命中时的提示收盘和严格收盘。不能据此删去实时时的误报。"""
    mature = rows[d.at[rows] <= hi-48*d.width]
    ix = mature[d.match[mature] > 0]
    other = np.asarray([strict[d.id[i], d.follow[i], d.resolved[i]] for i in ix], dtype=int)
    delta = d.side[ix]*(s.close[other]/d.close[ix]-1)*1e4
    distance = d.side[ix]*(d.close[ix]/d.price[ix]-1)*1e4
    official = d.side[ix]*(s.close[other]/d.price[ix]-1)*1e4
    # 逐币去除同柱同向重复提示。结构保守要求该组全部命中。方向再逐币剔除六根重叠。
    groups = {}
    free = {}
    spaced = []
    for i in mature:
        key = (d.market[i], d.at[i], d.side[i])
        groups[key] = min(groups.get(key, 1), int(d.match[i]))
        if d.at[i] >= free.get(d.market[i], 0):
            spaced.append(i)
            free[d.market[i]] = d.at[i]+6*d.width
    return {
        '命中配对数':len(ix), '提示距极值中位bp':measure(distance, 50),
        '严格距极值中位bp':measure(official, 50), '提示距极值中位ATR':measure(d.move[ix], 50),
        '提前价较优%':pct(np.sum(delta > 0), len(ix)), '提前价相同%':pct(np.sum(delta == 0), len(ix)),
        '提前价较差%':pct(np.sum(delta < 0), len(ix)), '配对价差中位bp':measure(delta, 50),
        '配对价差均值bp':measure(delta), '同柱同向组':len(groups), '全组皆中':sum(groups.values()),
        '保守去重确认率%':pct(sum(groups.values()), len(groups)), '六根不重叠数':len(spaced),
        '六根不重叠顺向%':pct(np.sum(d.move6[spaced] > 0), len(spaced))
    }


def paired(d, raw, other):
    """同一批编号，从原始首报起只给 48 根，不能为后报延长期限。"""
    lookup = {d.code[i]: i for i in other}
    present = [(i, lookup[c]) for i, c in zip(raw, d.code[raw]) if c in lookup and
               d.at[lookup[c]] <= d.at[i]+48*d.width]
    before, after = (np.asarray(a, dtype=int) for a in zip(*present)) if present else (raw[:0], raw[:0])
    source_hit = d.match[before] > 0
    new_hit = (d.match[after] > 0) & (d.resolved[after] <= d.at[before]+48*d.width)
    unchanged = (d.price[before] == d.price[after]) & (d.extreme[before] == d.extreme[after])
    same = d.seen[before] == d.seen[after]
    n = len(present)
    return {
        '首报数': len(raw), '首报命中': int(d.match[raw].sum()), '有提示': n, '未提示': len(raw)-n,
        '同批提示率%': pct(n, len(raw)), '同批原报命中': int(source_hit.sum()),
        '同批原报命中率%': pct(source_hit.sum(), n), '同截止命中': int(new_hit.sum()),
        '同截止命中率%': pct(new_hit.sum(), n), '同版本提示': int(same.sum()),
        '同版本命中': int((same & new_hit).sum()), '同极值换版提示': int((unchanged & ~same).sum()),
        '换极值提示': int((~unchanged).sum()), '换极值占比%': pct((~unchanged).sum(), n),
        '换极值命中': int((~unchanged & new_hit).sum()), '保住原始命中': int((source_hit & new_hit & unchanged).sum()),
        '后报较首报晚P50': measure((d.at[after]-d.at[before])/d.width, 50)
    }

def bootstrap(d, s, rows, strict_ix, gains_by_mode, lo, hi, phase):
    """两个市场的同一周整块抽取。末块不足 7 天也保留。"""
    size = 7*DAY
    count = int((hi-lo+size-1)//size)
    sample = np.random.default_rng(20261227).integers(count, size=(10000, count))

    def ratio(times, numerator):
        groups = np.minimum(count-1, ((times-lo)//size).astype(int))
        x = np.bincount(groups, weights=numerator, minlength=count)
        n = np.bincount(groups, minlength=count)
        total = n[sample].sum(axis=1)
        return np.divide(x[sample].sum(axis=1), total, out=np.full(len(total), np.nan), where=total>0)

    results = []
    for name in MAIN:
        valid = rows[name][d.at[rows[name]] <= hi-48*d.width]
        stats = {
            '原极值确认率%': 100*ratio(d.at[valid], d.match[valid]),
            '六根顺向%': 100*ratio(d.at[valid], d.move6[valid] > 0),
            '严格点覆盖%': 100*ratio(s.at[strict_ix], gains_by_mode[name][strict_ix] > 0),
            '全体平均提前': ratio(s.at[strict_ix], gains_by_mode[name][strict_ix])
        }
        if name == MAIN[0]:
            baseline = stats
        else:
            for k in ('原极值确认率%', '六根顺向%'):
                stats[k+'与原报差值(百分点)'] = stats[k]-baseline[k]
        for metric, values in stats.items():
            low, mid, high = np.nanpercentile(values, [2.5, 50, 97.5])
            results.append({'阶段':phase, '方案':name, '周块':count, '指标':metric,
                            '2.5%':round(low,3), '50%':round(mid,3), '97.5%':round(high,3)})
    return results


def details(d, ix, name, phase, hi):
    for i in ix:
        mature = d.at[i]+48*d.width <= hi
        known = d.resolved[i] <= hi
        hit = known and d.match[i] == 1
        result = d.status[i] if known else ('48根超时' if mature else '截至分段末待定')
        yield {
            '阶段':phase, '币种':d.market[i], '周期分钟':d.tf, '方案':name, '类型':POINTS[d.point[i]],
            '方向':'买' if d.side[i]>0 else '卖', '编号':d.id[i], '跟随层级':int(d.follow[i]), '版本':int(d.version[i]),
            '极值柱开盘北京':clock(d.extreme[i]), '极值价':d.price[i], '版本可见北京':clock(d.seen[i]),
            '提示收盘北京':clock(d.at[i]), '提示UTC毫秒':int(d.at[i]), '提示收盘价':d.close[i],
            '标准跨距':int(d.span[i]), '反向分型初现':int(d.opposite[i]), '距极值ATR':round(d.move[i],5),
            '满48根':int(mature), '评分':int(hit) if mature else '', '当段48根内结果':result,
            '处置北京':clock(d.resolved[i]) if known else '', '原因':d.reason[i] if known else '',
            '命中提前根数':int((d.resolved[i]-d.at[i])//d.width) if hit else '',
            '六根变化bp':round(d.move6[i]*1e4,4) if d.at[i]+6*d.width<=hi else '',
            '12根先达':int(d.boundary[i]) if d.at[i]+12*d.width<=hi else ''
        }


def months(lo, hi):
    at = int(lo)
    while at < hi:
        t = datetime.fromtimestamp(at/1000, timezone.utc)
        end = (t.replace(day=28)+timedelta(days=4)).replace(day=1)
        finish = min(hi, int(end.timestamp()*1000))
        yield t.strftime('%Y-%m'), at, finish
        at = finish


def evaluate(root, out):
    info = json.loads((root/'design.json').read_text(encoding='utf-8'))
    if info['version'] != 'chan-1.0' or info['horizon'] != 48 or info['venue'] != 'OKX':
        raise ValueError('输入不属于固定设计')
    out.mkdir(parents=True, exist_ok=True)
    limits = [info[k] for k in STARTS]
    count = 3 if info['mode'] == 'verify' else 2
    summary, pairs, slices, versioned, intervals, controls = [], [], [], [], [], []
    reasons, strict_results, strict_rows, monthly, timeframe_log, prices = [], [], [], [], [], []
    for tf in [5, 1, 15, 30, 60, 240, 1440]:
        d = read(root, tf, 'watch')
        s = read(root, tf, 'strict')
        strict = {(s.id[i], s.follow[i], s.at[i]):i for i in range(len(s.at))}
        selected = rules(d)
        by_version = rules(d, True)
        validate(d, s, selected[MAIN[0]], strict, info['end'])
        print(f'{tf}m 底稿 {len(d.at)} 行，有效版本 {len(by_version[MAIN[0]])}，正式点 {len(s.at)}', flush=True)
        timeframe_log.append({'周期分钟':tf, '活跃候选逐根数':len(d.at), '原始有效版本':len(by_version[MAIN[0]]),
                              '原始编号':len(selected[MAIN[0]]), '严格点含预热':len(s.at)})
        all_details = []
        for part in range(count):
            phase = SEGMENTS[part]
            lo, hi = limits[part:part+2]
            last = part == count-1
            bars = 2*((hi-48*d.width)//d.width - (lo+d.width-1)//d.width + 1)
            sx = within(s, np.arange(len(s.at)), lo, hi, last)
            settled = sx[s.at[sx] <= hi-48*d.width]
            samples = {k:within(d, v, lo, hi, last) for k, v in selected.items()}
            mature_raw = samples[MAIN[0]][d.at[samples[MAIN[0]]] <= hi-48*d.width]
            base = {'阶段':phase, '周期分钟':tf}
            saved = {}
            for name, rows in samples.items():
                lead = gains(d, s, strict, rows, lo)
                metrics = {**base, '方案':name, **scoring(d, rows, hi, bars), **coverage(s, sx, lead)}
                controls.append(metrics)
                if name not in MAIN:
                    continue
                summary.append(metrics)
                saved[name] = lead
                prices.append({**base, '方案':name, **price_timing(d, s, strict, rows, hi)})
                pairs.append({**base, '方案':name, **paired(d, mature_raw, selected[name])})
                vr = within(d, by_version[name], lo, hi, last)
                versioned.append({**base, '方案':name, **scoring(d, vr, hi, bars)})
                all_details.extend(details(d, rows, name, phase, hi))
                miss = rows[(d.at[rows] <= hi-48*d.width) & (d.match[rows] == 0)]
                counts = Counter(d.reason[i] if np.isfinite(d.resolved[i]) else '48根超时' for i in miss)
                for why, n in counts.most_common():
                    reasons.append({**base, '方案':name, '原因':why, '次数':n})
                for market in ('双币', 'BTC', 'ETH'):
                    for point in POINTS:
                        for side in ('双向', '买', '卖'):
                            subset = restrict(d, rows, market, point, side)
                            sub_s = restrict(s, sx, market, point, side)
                            if len(subset)+len(sub_s) == 0:
                                continue
                            slices.append({**base, '方案':name, '币种':market, '类型':point, '方向':side,
                                           **scoring(d, subset, hi, bars if market=='双币' else bars//2),
                                           **coverage(s, sub_s, lead)})
                if tf == 5:
                    for month, begin, end in months(lo, hi):
                        # 按提示归月，观察期可以跨月，但不得超出该研究阶段。
                        z = within(d, rows, begin, end, last and end==hi)
                        nbar = 2*max(0, (min(end-1,hi-48*d.width)-begin)//d.width+1)
                        monthly.append({**base, '月份UTC':month, '方案':name, **scoring(d, z, hi, nbar)})
            if tf == 5:
                intervals.extend(bootstrap(d, s, samples, sx, saved, lo, hi, phase))
            strict_results.append({
                **base, '严格点':len(sx), '严格延迟P50':measure(s.age[sx], 50),
                '严格延迟P90':measure(s.age[sx], 90), '严格延迟均值':measure(s.age[sx]),
                '方向考核满48根':len(settled), '六根顺向%':pct(np.sum(s.move6[settled] > 0), len(settled)),
                '六根均值bp':measure(s.move6[settled]*1e4), '顺向先达%':pct(np.sum(s.boundary[settled] > 0), len(settled))
            })
            for j in sx:
                strict_rows.append({
                    **base, '币种':s.market[j], '编号':s.id[j], '类型':POINTS[s.point[j]],
                    '方向':'买' if s.side[j]>0 else '卖', '跟随层级':int(s.follow[j]),
                    '极值柱开盘北京':clock(s.extreme[j]), '极值价':s.price[j], '严格确认北京':clock(s.at[j]),
                    '严格UTC毫秒':int(s.at[j]), '严格收盘价':s.close[j], '严格延迟':int(s.age[j]),
                    **{name+'提前根数':int(saved[name][j]) for name in MAIN}
                })
        table(out/f'逐次提示_{tf}m.csv', sorted(all_details, key=lambda a:a['提示UTC毫秒']))
    for title, rows in [
        ('各周期汇总', summary), ('分币分型及买卖', slices), ('同编号配对', pairs),
        ('逐版本敏感性', versioned), ('五分钟月度', monthly), ('五分钟周块区间', intervals),
        ('等待与条件对照', controls), ('误报归因', reasons), ('严格确认基线', strict_results),
        ('严格确认逐点', strict_rows), ('底稿核对', timeframe_log), ('价格滞后与去重', prices)
    ]:
        table(out/f'{title}.csv', rows)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('raw', type=Path, help='包含 design.json 的底稿目录')
    parser.add_argument('folder', type=Path, help='新建统计目录')
    args = parser.parse_args()
    if args.folder.exists() and any(args.folder.iterdir()):
        parser.error('请提供新的空统计目录')
    evaluate(args.raw, args.folder)
