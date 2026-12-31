"""所有正式点保留，早报及未覆盖正式点分别从自己的次开计价。只读连续行情复算账本。"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from statistics import median

from 方向统计 import W, ms, stamp
from 连续检验 import calendar, week
from 统计 import table
import numpy as np

LABELS = ('纯正式', '精选优先', '快验优先', '延伸优先', '分型优先', '观察优先')
BASE, SELECT, QUICK, EXT, TURN, WATCH = LABELS
MAIN = ('两段迁移合并', '九月至末段', '十二月')
GROUPS = ('全部', 'BTC', 'ETH', '买', '卖', '一类', '二类', '三类', '类二')
LAG = 48 * W
HIT = '原极值确认'


def token(row):
    return row['id'], row['follow'], row['extreme'], row['price']


def groups(coin, row):
    return ('全部', coin, '买' if row['side'] > 0 else '卖',
            '类二' if row['follow'] else ('', '一类', '二类', '三类')[row['kind']])


def offers(row):
    """只读早报当根的布尔字段。即使方向观察换版也不再分配原快验的分支。"""
    if row['selected']:
        yield SELECT
    if row['quick']:
        assert row['origin'] == row['at'] and type(row['extension']) is bool
        yield QUICK
        yield EXT if row['extension'] else TURN
    if row['watch']:
        yield WATCH


@dataclass
class Track:
    sent: set = field(default_factory=set)
    used: dict = field(default_factory=dict)  # 正式记录 -> 首次提示或正式本身


def replay(ticks):
    """接收各收盘此刻的发报和处置，不接收任何价格路径或全期处置表。"""
    tracks = {name: Track() for name in LABELS}
    pending = {}
    deadlines = defaultdict(list)
    prior = -1
    for t, changes, notices in ticks:
        assert t > prior
        prior = t
        confirmed = {}
        for key, state in changes:
            # 段首可能收到上段早报的处置，不能移作本段发报。
            if key not in pending:
                continue
            at, identity, tags = pending.pop(key)
            assert at < t
            if t > at + LAG:
                continue
            if state == HIT:
                for tag in tags:
                    assert (tag, identity) not in confirmed
                    confirmed[tag, identity] = key
        # 与桌面相同，第 48 根收盘仍能确认。此后未处置视为超期，不能抵扣后续正式。
        for due in tuple(deadlines):
            if due <= t:
                for expired in deadlines.pop(due):
                    pending.pop(expired, None)
        for key, r in notices:
            assert r['at'] == t and r['seen'] <= t and r['ready']
            match = token(r)
            if r['formal']:
                for tag, item in tracks.items():
                    earlier = confirmed.pop((tag, match), None)
                    if earlier is None:
                        item.sent.add(key)
                        item.used[key] = key
                    else:
                        assert earlier in item.sent
                        item.used[key] = earlier
            else:
                tags = tuple(offers(r))
                assert tags and key not in pending
                pending[key] = t, match, tags
                deadlines[t + LAG].append(key)
                for tag in tags:
                    tracks[tag].sent.add(key)
        assert not confirmed, (t, confirmed)
    return tracks


def load(work, venue):
    root = work / ('app-long-' + venue)
    notices, prices, results, hashes = {}, {}, {}, {}
    frames = defaultdict(lambda: ([], []))
    for coin in ('BTC', 'ETH'):
        raw = (root / (coin + '.json')).read_bytes()
        hashes[coin] = hashlib.sha256(raw).hexdigest()
        data = json.loads(raw)
        assert data['version'] == 'chan-price-1.0.1'
        for e in data['notices']:
            k = (coin, e['key'])
            assert k not in notices and e['id'].startswith(coin)
            assert e['at'] % W == e['extreme'] % W == 0 and e['extreme'] + W <= e['at']
            e['groups'] = groups(coin, e)
            notices[k] = e
            frames[e['at']][1].append((k, e))
        for c in data['outcomes']:
            k = (coin, c['key'])
            assert k not in results and not notices[k]['formal']
            results[k] = c
            frames[c['at']][0].append((k, c['status']))
        for p in data['paths']:
            k = (coin, p['key'])
            r = notices[k]
            assert k not in prices and p['at'] == r['at'] + 6 * W
            direct = (p['finish'] - p['entry']) * r['side'] / p['entry']
            assert (direct > 0) == (p['move'] > 0) and abs(direct - p['move']) < 1e-12
            prices[k] = p
    ticks = [(t, *frames[t]) for t in sorted(frames)]
    return notices, prices, results, ticks, hashes


def check(ticks, tracks, cuts, venue, name):
    # 断在首个正式、早报、被撤销、换极值、周初或最后 48 根附近。
    stamps = {ticks[0][0], ticks[-1][0] - LAG, ticks[len(ticks)//2][0]}
    for event in ('撤销', '极值变更', HIT):
        t = next((t for t, changes, _ in ticks if any(v == event for _, v in changes)), None)
        if t is not None:
            stamps.update((t - W, t))
    for t in sorted(stamps):
        cut = [frame for frame in ticks if frame[0] <= t]
        available = {k for _, _, batch in cut for k, _ in batch}
        sub = replay(cut)
        for tag, track in tracks.items():
            assert sub[tag].sent == track.sent & available
            assert sub[tag].used == {k:v for k, v in track.used.items() if k in available}
            assert all(k in available for k in sub[tag].used.values())
        cuts.append(dict(平台=venue,分段=name,截止UTC=stamp(t),可见记录=len(available),
                         六方案发报合计=sum(len(s.sent) for s in sub.values()),逐字段差异=0))


def combine(spans, portions):
    tracks = {tag:Track() for tag in LABELS}
    for span in spans:
        for tag, tr in portions[span].items():
            dest = tracks[tag]
            assert dest.sent.isdisjoint(tr.sent) and dest.used.keys().isdisjoint(tr.used)
            dest.sent.update(tr.sent)
            dest.used.update(tr.used)
    return tracks


def quant(a):
    return round(median(a), 4) if a else None


def percent(n, total):
    return round(n * 100 / total, 4) if total else None


def summarize(item, group, notices, prices, results, mature):
    sent = sorted(k for k in item.sent if group in notices[k]['groups'])
    used = {k:v for k,v in item.used.items() if group in notices[k]['groups']}
    early = [k for k in sent if not notices[k]['formal']]
    covered = {k:v for k,v in used.items() if k != v}
    fill = [k for k in sent if notices[k]['formal']]
    assert len(used) == len(covered) + len(fill)
    assert len(covered) == len(set(covered.values()))
    assert set(covered.values()) <= set(early)
    def lag(k):
        return (notices[k]['at'] - notices[k]['extreme']) // W - 1
    def win(k):
        return int(prices[k]['move'] > 0)
    leads = [lag(k) - lag(v) for k,v in covered.items()]
    assert all(0 < a <= 48 for a in leads)
    mature_early = [k for k in early if k in mature]
    matched = [k for k in mature_early if k in results and results[k]['status'] == HIT
               and results[k]['at'] <= notices[k]['at'] + LAG]
    failed = set(mature_early).difference(matched)
    counted = [k for k in sent if k in mature]
    common = [(k, v) for k, v in covered.items() if k in mature]
    strict = [k for k in used if k in mature]
    edge = set(matched).difference(v for k,v in common)
    assert all(v in mature and results[v]['at'] == notices[k]['at'] for k,v in common)
    assert len(counted) == len(strict) + len(failed) + len(edge)
    flipup = sum(win(v) > win(k) for k,v in common)
    flipdown = sum(win(v) < win(k) for k,v in common)
    score = sum(map(win, counted))
    control = sum(map(win, strict))
    assert score == control + flipup - flipdown + sum(map(win, edge)) + sum(map(win, failed))
    duration = sum(leads)*5
    n = len(counted)
    row = dict(全部提示=len(sent),全部正式=len(used),提前覆盖=len(covered),提前覆盖率=percent(len(covered),len(used)),
               正式补位=len(fill),早至少三根=sum(a>=3 for a in leads),平均提前分钟=round(duration/len(used),4) if used else None,
               命中早中位=quant(leads),正式延迟中位=quant([lag(k) for k in used]),
               提示延迟中位=quant([lag(k) for k in used.values()]),
               满期早报=len(mature_early),原极值确认=len(matched),预判准确率=percent(len(matched),len(mature_early)),
               误报=len(failed),早报顺向=sum(map(win,mature_early)),满期补位=sum(k in mature for k in fill),
               补位顺向=sum(win(k) for k in fill if k in mature),满期总数=n,六根顺向=score,顺向率=percent(score,n),
               均值bp=round(sum(prices[k]['move'] * 10000 for k in counted)/n,4) if n else None)
    attribution = dict(满期正式=len(strict),正式顺向=control,共同改时=len(common),早报由逆转顺=flipup,早报由顺转逆=flipdown,
                       误报=len(failed),误报顺向=sum(map(win,failed)),边界新增=len(edge),边界顺向=sum(map(win,edge)),
                       最终满期=n,最终顺向=score)
    return row, attribution, counted

def intervals(spans, chosen, notices, prices, base):
    """按实际发报 UTC 周同步重抽两币所有方案。补位和原正式可能落在不同周。"""
    first = week(spans[0][0])
    count = week(spans[-1][1] - LAG) - first + 1
    point = np.zeros((count, len(LABELS), 2))
    for i, tag in enumerate(LABELS):
        for k in chosen[tag]:
            point[week(notices[k]['at'])-first, i] += (1, prices[k]['move'] > 0)
    summary = point.sum(0)
    assert (summary[:,0] > 0).all()
    rates = 100*summary[:,1]/summary[:,0]
    if count >= 8:
        rng = np.random.default_rng(20261227)
        repeats = np.empty((10000,len(LABELS)))
        for i in range(0,10000,200):
            idx = rng.integers(0,count,(200,count))
            s = point[idx].sum(1)
            repeats[i:i+len(idx)] = np.divide(100*s[:,:,1],s[:,:,0],out=np.full_like(s[:,:,1],np.nan),where=s[:,:,0]>0)
    output = []
    for j, method in enumerate(LABELS):
        entry = dict(**base,方案=method,周数=count)
        for ref, text in ((0,'对正式'), (2,'对快验优先')):
            region = [None, None]
            n = 0
            if count >= 8 and ref != j:
                delta = repeats[:,j]-repeats[:,ref]
                delta = delta[np.isfinite(delta)]
                n = len(delta)
                region = [round(float(x),4) for x in np.percentile(delta,[2.5,97.5])]
            entry.update({text+'差pp':round(float(rates[j]-rates[ref]),4),
                          text+'下限':region[0],text+'上限':region[1],text+'有效重抽':n})
        output.append(entry)
    return output


def details(base, tracks, notices, prices, results, mature):
    keys = set().union(*(v.sent for v in tracks.values()))
    for k in sorted(keys, key=lambda k:(notices[k]['at'],k)):
        n = notices[k]
        p = prices[k] if k in mature else None
        outcome = results.get(k) if k in mature else None
        if outcome and outcome['at'] > n['at']+LAG:
            outcome = None
        expired = k in mature and not n['formal'] and not outcome
        out = dict(**base,币种=k[0],买卖=n['groups'][2],类别=n['groups'][3],序号=k[1],收盘UTC=stamp(n['at']),点型=n['name'],编号=n['id'],跟随=n['follow'],
                   版号=n['version'],极值开盘UTC=stamp(n['extreme']),原极值=n['price'],收盘=n['close'],
                   原阶段='正式' if n['formal'] else '早报',
                   处置=outcome['status'] if outcome else ('超出48根' if expired else None),
                   处置UTC=stamp(outcome['at']) if outcome else (stamp(n['at']+LAG) if expired else None),
                   已满48根=int(k in mature),次开=p['entry'] if p else None,第六根收盘=p['finish'] if p else None,
                   顺向基点=round(p['move']*1e4,6) if p else None)
        for tag, item in tracks.items():
            if n['formal']:
                out[tag] = '当根正式' if k in item.sent else '已早报#'+str(item.used[k][1])
            else:
                out[tag] = '首发' if k in item.sent else ''
        yield out


def run(work, target):
    windows = calendar()
    windows['2021至八月长段'] = [(ms('2021-01-01'),ms('2026-09-01'))]
    assert len(windows) == 14
    main, grouped, terms, cuts, changes, evidence = [], [], [], [], [], []
    proofs = {}
    for venue in ('OKX','Binance'):
        notices, prices, results, ticks, proofs[venue] = load(work, venue)
        portions = {}
        for title, spans in windows.items():
            for lo,hi in spans:
                if (lo,hi) not in portions:
                    frames = [f for f in ticks if lo<=f[0]<hi]
                    local = replay(frames)
                    check(frames, local, cuts, venue, stamp(lo)+'至'+stamp(hi))
                    portions[lo,hi] = local
            tracks = combine(spans,portions)
            mature = {k for k,r in notices.items() if any(lo<=r['at']<=hi-LAG for lo,hi in spans)}
            assert mature <= prices.keys()
            common = dict(平台=venue,分期=title)
            choices = {}
            for tag, item in tracks.items():
                assert item.used.keys() == tracks[BASE].used.keys()
                for group in GROUPS:
                    row, attrib, scored = summarize(item,group,notices,prices,results,mature)
                    entry = dict(**common,方案=tag,分组=group,**row)
                    assert row['早报顺向']+row['补位顺向'] == row['六根顺向']
                    changes.append(dict(**common,方案=tag,分组=group,**attrib))
                    if group=='全部':
                        main.append(entry)
                        choices[tag] = scored
                    else:
                        grouped.append(entry)
            terms.extend(intervals(spans,choices,notices,prices,common))
            if title in MAIN:
                evidence.extend(details(common,tracks,notices,prices,results,mature))
        print(venue,'核对完成',len(notices))
    target.mkdir(parents=True,exist_ok=False)
    for fname, values in [('总表',main),('分组',grouped),('周区间',terms),('顺向变化分解',changes),
                          ('逐条',evidence),('截断',cuts)]:
        table(target/(fname+'.csv'),values)
        print(fname,len(values))
    def digest(f):
        return hashlib.sha256(f.read_bytes()).hexdigest()
    meta = dict(版本='chan-1.0 / chan-price-1.0.1 / keep-13.0',周期分钟=5,价格='次开至第六根收盘，卖点反向，走平未顺向',
                费率='无交易模拟，未用手续费、资金费或滑点',满期根数=48,时区='UTC',整周重抽种子=20261227,
                分期={k:[[stamp(a),stamp(b)] for a,b in v] for k,v in windows.items()},账本=proofs,
                程序={n:digest(Path(__file__).with_name(n)) for n in [Path(__file__).name,'统计.py','连续检验.py','方向统计.py']},
                结果={f.name:digest(f) for f in sorted(target.glob('*.csv'))})
    with (target/'核对.json').open('w',encoding='utf-8',newline='\n') as f:
        json.dump(meta,f,ensure_ascii=False,indent=2)
        f.write('\n')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work',type=Path,help='完整方向复算目录')
    parser.add_argument('out',type=Path,help='另建空目录')
    args = parser.parse_args()
    if not __debug__:
        raise ValueError('请启用断言')
    run(args.work,args.out)
