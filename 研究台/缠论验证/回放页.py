"""从 verify 的五分钟收盘与提示底稿生成本地报告，无远程依赖。"""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

WIDTH = 300000
MAIN = ('原始首报', '首报增强', '精选预判', '快验', '回踩观察')


def rows(file):
    with file.open(encoding='utf-8-sig', newline='') as f:
        yield from csv.DictReader(f)


def number(x):
    return float(x) if x else None


def package(root, stats):
    info = json.loads((root/'design.json').read_text(encoding='utf-8'))
    if info['mode'] != 'verify' or info['version'] != 'chan-1.0':
        raise ValueError('需要完整固定版本的逐根底稿')
    fields = ['提示', '命中', '原极值确认率%', '严格点覆盖%', '命中提前P50', '六根顺向%', '提示距极值P50',
              '严格点', '提前覆盖', '严格延迟P50', '含回退延迟P50', '全体平均提前', '尾端剔除', '顺向先达%', '六根均值bp']
    summary = defaultdict(dict)
    for r in rows(stats/'分币分型及买卖.csv'):
        key = '/'.join(r[k] for k in ['阶段', '周期分钟', '币种', '类型', '方向'])
        values = [number(r[k]) for k in fields]
        # 从分子分母计算展示比例，避免将 CSV 中三位小数再次四舍五入。
        for i, numerator, denominator in [(2,'命中','提示'), (3,'提前覆盖','严格点'),
                                          (5,'六根顺向数','提示'), (13,'顺向先达数','提示')]:
            count = int(r[denominator])
            values[i] = int(r[numerator])*100/count if count else None
        summary[key][r['方案']] = values
    for key, values in summary.items():
        for name in MAIN:
            if name not in values:
                values[name] = [0, 0]+[None]*(len(fields)-2)
    series, cases, events = {}, [], defaultdict(list)
    pullbacks = {(r['编号'], r['跟随层级'], int(r['提示UTC毫秒'])) for r in rows(stats/'逐次提示_5m.csv')
                 if r['阶段']=='最终留段' and r['方案']=='回踩观察'}
    start = info['validation']-WIDTH*90
    for market in ['BTC','ETH']:
        candles = []
        for q in rows(root/f'{market}_5_prices.csv'):
            t = int(q['at'])
            if t < start:
                continue
            if t != start+len(candles)*WIDTH:
                raise ValueError('行情缺少完整收盘')
            candles.append([round(float(q[k])*100) for k in ['open', 'high', 'low', 'close']])
        series[market] = candles
        dispositions = {}
        for r in rows(root/f'{market}_5_watch.csv'):
            at = int(r['at'])
            if at < start:
                continue
            t = (at-start)//WIDTH
            key = r['id']+'~'+r['follow']
            phase = int(r['first']) + int(r['first'])*int(r['impulse'])*2 + int(r['firstSelected'])*4 + int(r['firstQuick'])*8
            if (r['id'], r['follow'], at) in pullbacks:
                phase |= 16
            kind = '类二' if int(r['follow']) else '一二三'[int(r['kind'])-1]
            side = int(r['side'])
            name = kind+('买' if side>0 else '卖')
            version = int(r['version'])
            if phase or r['wait']=='0':
                events[key].append([t, phase, version, int(r['age']), round(float(r['price'])*100),
                                    int(r['span']), round(float(r['move']), 3), int(r['opposite']), int(r['eligible'])])
            if phase and info['validation'] <= at <= info['end']-48*WIDTH:
                cases.append([t, key, market, name, side, phase, version, int(r['match'])])
            if r['resolved']:
                time = (int(r['resolved'])-start)//WIDTH
                dispositions[key,version] = [time, -1, version, r['status'], r['reason']]
        for (key,version), event in dispositions.items():
            events[key].append(event)
    # 同一时刻先结算旧版，再列新版。处置只在自己的发生时刻加入时间线。
    for events_for_key in events.values():
        events_for_key.sort(key=lambda a:(a[0],a[1]))
    cases.sort(reverse=True)
    for bit, name in enumerate(MAIN):
        chosen = [c for c in cases if c[5] & (1<<bit)]
        detail = summary['最终留段/5/双币/全部/双向'][name]
        if [len(chosen), sum(c[-1] for c in chosen)] != detail[:2]:
            raise ValueError('案例与评分未对齐 '+name)
    return {'summary':summary, 'candles':series, 'events':events, 'cases':cases, 'origin':start}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('raw', type=Path)
    parser.add_argument('stats', type=Path)
    parser.add_argument('html', type=Path)
    args = parser.parse_args()
    if args.html.exists():
        parser.error('目标已存在，请换一个文件名')
    content = json.dumps(package(args.raw, args.stats), separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    template = Path(__file__).with_name('回放模板.html').read_text(encoding='utf-8')
    args.html.write_text(template.replace('__DATA__', content.replace('<', '\\u003c')), encoding='utf-8')
    print(args.html, args.html.stat().st_size, 'bytes')
