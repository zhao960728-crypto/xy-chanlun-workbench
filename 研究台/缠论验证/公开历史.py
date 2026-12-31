"""仅研究用。两个公开行情端点，不读取交易台工作区、账户或任何交易接口。"""
from __future__ import annotations
import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import requests

M = 60000
OKX_URL = 'https://www.okx.com/api/v5/market/history-candles'
BN_URL = 'https://data.binance.vision/data/futures/um/monthly/klines'
DAY_URL = 'https://data.binance.vision/data/futures/um/daily/klines'
LOCAL = threading.local()
LOCK = threading.Lock()
NEXT = 0.


def ms(d):
    return int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.timezone.utc).timestamp()*1000)


def stamp(t):
    return dt.datetime.fromtimestamp(t/1000, dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def get(url, args=None):
    global NEXT
    if not hasattr(LOCAL, 'session'):
        LOCAL.session = requests.Session()
    for i in range(6):
        with LOCK:
            delay = NEXT - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            NEXT = time.monotonic() + (0.205 if args else 0.30)
        try:
            r = LOCAL.session.get(url, params=args, timeout=(10, 40))
            r.raise_for_status()
            if args:
                v = r.json()
                if v['code'] != '0' or not v['data']:
                    raise ValueError(f"行情缺页 {args} code={v['code']}")
                return v['data']
            return r.content
        except (ValueError, KeyError, requests.RequestException):
            if i == 5:
                raise
            time.sleep(2**i)


def put(file, raw):
    if file.exists():
        if file.read_bytes() != raw:
            raise ValueError('已存在不同内容，请换用独立目录核对 '+str(file))
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(file.suffix+'.part')
    temp.write_bytes(raw)
    temp.replace(file)


def ok_page(args):
    folder, sym, lo, hi = args
    path = folder/'pages'/sym/f'{lo}-{hi}.json'
    if path.exists():
        page = json.loads(path.read_bytes())
    else:
        page = get(OKX_URL, dict(instId=sym+'-USDT-SWAP', bar='5m', limit=300, after=hi))
        if (len(page) > 300 or any(len(b) != 9 or b[8] != '1' for b in page)
                or any(int(b[0]) >= hi for b in page)
                or any(int(a[0]) <= int(b[0]) for a, b in zip(page, page[1:]))):
            raise ValueError(f'未收盘、逆序或超界 {sym} {lo} {hi}')
        put(path, json.dumps(page, separators=(',', ':')).encode('ascii'))
    return [[b[0], *b[1:5], b[6]] for b in reversed(page) if lo <= int(b[0]) < hi and b[8] == '1']


def bn_archive(args):
    folder, sym, lo, hi = args
    daily = lo >= ms('2026-12-01')
    label = stamp(lo)[:10 if daily else 7]
    pair = sym+'USDT'
    name = f'{pair}-1m-{label}.zip'
    file = folder/'zips'/name
    check = folder/'zips'/(name+'.CHECKSUM')
    url = f'{DAY_URL if daily else BN_URL}/{pair}/1m/{name}'
    checksum = check.read_bytes() if check.exists() else get(url+'.CHECKSUM')
    h, archive = checksum.decode('ascii').split()
    if archive.lstrip('*') != name or len(h) != 64:
        raise ValueError('压缩包名异常 '+name)
    content = file.read_bytes() if file.exists() else get(url)
    if digest(content) != h.lower():
        raise ValueError('压缩包校验不符 '+name)
    put(check, checksum)
    put(file, content)
    rows = []
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        csvname = name[:-4]+'.csv'
        if z.namelist() != [csvname] or z.getinfo(csvname).file_size > 32_000_000:
            raise ValueError('压缩包结构异常 '+name)
        with z.open(csvname) as f:
            for n, b in enumerate(csv.reader(io.TextIOWrapper(f, encoding='utf-8-sig'))):
                if n == 0 and b[0] == 'open_time':
                    continue
                if len(b) != 12 or int(b[6])-int(b[0]) != M-1:
                    raise ValueError('分钟格式异常 '+name)
                if lo <= int(b[0]) < hi:
                    rows.append(b[:6])
    if daily and (len(rows)!=1440 or any(int(row[0])!=lo+i*M for i,row in enumerate(rows))):
        raise ValueError('日包时钟异常 '+name)
    return rows


def chunks(venue, folder, sym, lo, hi):
    while lo < hi:
        if venue == 'OKX':
            end = lo + 300*5*M
        elif lo >= ms('2026-12-01'):
            end = lo+1440*M
        else:
            d = dt.datetime.fromtimestamp(lo/1000, dt.timezone.utc)
            end = int((d+dt.timedelta(days=32)).replace(day=1).timestamp()*1000)
        yield folder, sym, lo, min(hi,end)
        lo = end


def generate(venue, out, low, high):
    folder = out/venue
    folder.mkdir(parents=True, exist_ok=True)
    unit = 5 if venue == 'OKX' else 1
    inputs = []
    for sym in ('BTC','ETH'):
        path = folder/f'{sym}_{unit}m_{low}_{high}.csv'
        items = list(chunks(venue, folder, sym, ms(low), ms(high)))
        expected = ms(low)
        count = 0
        gaps = []
        h = hashlib.sha256()
        tmp = path.with_suffix('.tmp')
        with ThreadPoolExecutor(4 if unit == 5 else 2) as pool, tmp.open('wb') as w:
            header = b'open_ms,open,high,low,close,base_volume\n'
            w.write(header)
            h.update(header)
            for j, rows in enumerate(pool.map(ok_page if unit == 5 else bn_archive, items)):
                for b in rows:
                    t = int(b[0])
                    o, a, l, c, vol = map(Decimal, b[1:])
                    if (t < expected or t % (unit*M) or l <= 0 or l > min(o,c)
                            or a < max(o,c) or vol < 0 or not all(x.is_finite() for x in (o,a,l,c,vol))):
                        raise ValueError(f'重复、时间或OHLCV异常 {sym} {t} {expected}')
                    if t > expected:
                        gaps.append([expected, t])
                    raw = (','.join(b)+'\n').encode('ascii')
                    h.update(raw)
                    w.write(raw)
                    expected = t+unit*M
                    count += 1
                if not j % (100 if unit == 5 else 10):
                    print(f'{venue} {sym} {j+1}/{len(items)} 分页，{count} 根，截至 {stamp(expected)}，缺口 {len(gaps)}', flush=True)
        if expected < ms(high):
            gaps.append([expected, ms(high)])
        if count+sum((b-a)//(unit*M) for a,b in gaps) != (ms(high)-ms(low))//(unit*M):
            raise ValueError('数量异常')
        if path.exists():
            with path.open('rb') as prior:
                if hashlib.file_digest(prior, 'sha256').hexdigest() != h.hexdigest():
                    raise ValueError('已存在不同数据 '+str(path))
            tmp.unlink()
        else:
            tmp.rename(path)
        inputs.append(dict(symbol=sym, file=path.name, count=count, gaps=gaps, sha256=h.hexdigest()))
        print(venue, sym, count, '缺口数', len(gaps), h.hexdigest(), flush=True)
    manifest = dict(venue=venue, start=low, end=high, unit=unit, utc=True,
                    url=OKX_URL if unit == 5 else DAY_URL if low>='2026-12-01' else BN_URL, inputs=inputs)
    put(folder/f'manifest_{low}_{high}.json', json.dumps(manifest, indent=2).encode('ascii'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('venue', choices=('OKX','Binance'))
    parser.add_argument('out', type=Path)
    parser.add_argument('start', choices=('2020-01-01','2020-09-01','2024-01-01','2025-01-01','2025-08-18','2026-12-01'))
    parser.add_argument('end', choices=('2020-09-01','2024-01-01','2025-01-01','2025-08-18','2026-12-01','2026-12-26'))
    args = parser.parse_args()
    if ms(args.start) >= ms(args.end):
        parser.error('截止必须晚于开始')
    if args.end=='2026-12-26' and (args.venue!='Binance' or args.start!='2026-12-01'):
        parser.error('十二月补查单独使用币安 2026-12-01 至 2026-12-26 前的日包')
    if any(p.name in ('行情数据', 'XYResearch') for p in [args.out.resolve(), *args.out.resolve().parents]):
        parser.error('请使用独立的研究缓存，不写入交易台目录')
    generate(args.venue, args.out, args.start, args.end)
