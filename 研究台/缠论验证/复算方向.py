"""从已校验的公开源和仓库底本离线重建方向报告。工作目录必须是新目录。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

BASE=Path(__file__).resolve().parent
REPO=BASE.parents[1]
DLL=BASE/'bin/Release/net8.0/XYResearch.ChanChecks.dll'
RANGES={
    'OKX':['2020-01-01','2020-09-01','2024-01-01','2025-01-01','2025-08-18'],
    'Binance':['2020-09-01','2024-01-01','2025-01-01','2025-08-18','2026-12-01','2026-12-26']}
RUNS=[
    ('realL','OKX仓库','replicate','仓库'),
    ('stressO','OKX早期','2020-09-01','OKX'),
    ('peerB','币安同期','2026-12-01','Binance'),
    ('decO','OKX十二月','december','仓库'),
    ('decB','币安十二月','2026-12-26','Binance'),
    ('realO','OKX历史','2025-08-18','OKX'),
    ('realB','币安历史','2025-08-18','Binance')]
PREFIX={'realO':['2024-01-01','2025-01-01'],'realB':['2024-01-01','2025-01-01'],'realL':['develop']}


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def run(*cmd):
    print('执行',*(Path(t).name if isinstance(t,Path) else t for t in cmd),flush=True)
    subprocess.run([str(s) for s in cmd],cwd=REPO,check=True)


def py(file,*argv):
    run(sys.executable,'-B','-u',BASE/file,*argv)


def ensure_sources(cache,report,download):
    for venue,dates in RANGES.items():
        copies=report/'输入清单'/venue
        copies.mkdir(parents=True,exist_ok=False)
        for low,high in zip(dates,dates[1:]):
            path=cache/venue/f'manifest_{low}_{high}.json'
            if download and not path.is_file():
                py('公开历史.py',venue,cache,low,high)
            if not path.is_file():
                raise FileNotFoundError(f'缺少公开缓存 {path}，如需获取可指定 --download')
            cfg=json.loads(path.read_bytes())
            assert cfg['venue']==venue and cfg['start']==low and cfg['end']==high
            for row in cfg['inputs']:
                assert not row['gaps'] and sha(path.parent/row['file'])==row['sha256'].lower()
            shutil.copyfile(path,copies/path.name)


def compare(work,report,cache,with_prefix):
    for frozen in (False,True):
        for key,label,cut,venue in RUNS:
            if frozen and key not in PREFIX:
                continue
            src=REPO/'行情数据' if venue=='仓库' else cache/venue
            op='direction-frozen' if frozen else 'direction'
            folder=work/(key.replace('real','all') if frozen else key)
            stats=report/('冻结统计' if frozen else '统计')/label
            pre=[]
            for end in PREFIX.get(key,[]) if with_prefix else []:
                prior=work/(folder.name+'-prefix-'+end)
                run('dotnet',DLL,op,end,src,prior)
                pre.append(prior)
            if not frozen and key=='decB':
                pre.append(work/'peerB')
            if not frozen and key=='decO':
                # 截止 00:00 的底稿生成后，在下面对仓库末尾追加的 35 根复核。
                assert (work/'realL'/'design.json').exists()
            run('dotnet',DLL,op,cut,src,folder)
            py('方向统计.py',folder,stats)
            py('方向复核.py',folder,stats/'独立复核','--prefix',*pre)
            if not frozen:
                run('dotnet',DLL,'direction-board',folder,work/('app-'+key))
                py('原柱验证.py',folder,stats/'原柱对照.csv')
                for suffix in ['正式逐条','正式分组']:
                    (stats/('原柱对照-'+suffix+'.csv')).rename(stats/(suffix+'.csv'))
    for label,series,recent in [('OKX','realO','realL'),('币安','realB','peerB')]:
        py('方向预热.py',work/series,work/recent,report/'统计'/(label+'加长预热.csv'))
    for venue in RANGES:
        joined=work/('long-'+venue)
        py('连续底稿.py',work,venue,joined)
        run('dotnet',DLL,'direction-board',joined,work/('app-long-'+venue))
    py('连续检验.py',work,report/'统计'/'连续复查')
    py('固定历史.py',work,report/'统计'/'固定历史')
    py('快验分支.py',work,report/'统计'/'快验分支')
    py('方向回放页.py',work,report,report/'打开方向核验.html')


def verify_tail(work):
    for prefix,full in [('decO','realL'),('peerB','decB')]:
        through=json.loads((work/prefix/'design.json').read_bytes())['end']
        for sym in ('BTC','ETH'):
            def get(folder):
                return json.loads((work/('app-'+folder)/(sym+'.json')).read_bytes())
            earlier,later=get(prefix),get(full)
            for k in ('notices','outcomes','paths'):
                assert earlier[k]==[v for v in later[k] if v['at']<=through],(full,sym,k)
            print('盘面三条时间流前缀一致',prefix,full,sym,flush=True)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('output',type=Path,help='新建的工作目录，底稿和报表分开保存')
    cli.add_argument('--source',type=Path,help='只读复用的公开缓存，默认使用新工作目录下的 source')
    cli.add_argument('--download',action='store_true',help='用交易所公开接口补取缺失的独立区间')
    cli.add_argument('--prefix',action='store_true',help='额外做冻结版和桌面版的年界及选型界物理截断')
    args=cli.parse_args()
    if not __debug__:
        raise RuntimeError('复算不能关闭断言')
    os.environ.update(PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',OPENBLAS_NUM_THREADS='1')
    work=args.output.resolve()
    cache=args.source.resolve() if args.source else work/'source'
    report=work/'报告'
    if work==cache or any(p==REPO/'行情数据' for p in (work,*work.parents)):
        raise ValueError('请把底稿与输入行情分开')
    work.mkdir(parents=True,exist_ok=False)
    ensure_sources(cache,report,args.download)
    run('dotnet','build',BASE/'缠论验证.csproj','-c','Release','-p:NuGetAudit=false','--nologo')
    compare(work,report,cache,args.prefix)
    verify_tail(work)
    (report/'验证结论.md').write_text('# 复算说明\n\n这是独立生成的复算件。请在同目录打开方向核验页，查阅各组统计及逐条处置记录。'
        '规则、时间范围、版本与成本定义见仓库文档及每组口径文件。该复算未接入账户或模拟交易。\n',encoding='utf-8')
    files={f.relative_to(report).as_posix():sha(f) for f in sorted(report.rglob('*')) if f.is_file()}
    (report/'复算指纹.json').write_text(json.dumps(files,ensure_ascii=False,indent=2),encoding='utf-8')
    print('完整方向复算通过',report,flush=True)


if __name__=='__main__':
    main()
