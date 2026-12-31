"""离线复算多周期量价。只写新目录。默认顺序执行，不读既有预测或分档结果。"""
from __future__ import annotations
from pathlib import Path
import sys,os,argparse,subprocess,platform
from time import monotonic
from 量价底稿 import RAW,CODE,digest,dump,DLL

# 每一项的最后一个目录为本轮新增的输出。构建命令见多周期量价.md。
PLAN=(
    ('量价底稿','reflow',True),
    ('量价样本','reflow samples',True),
    ('量价前推','samples pred2',False),
    ('量价核算','samples pred2 perf2',False),
    ('量价连续','reflow samples dense',True),
    ('量价短等','reflow samples waits',True),
    ('连续核算','samples dense waits denseperf2',False),
    ('同类位置','samples dense relatives',False),
    ('量价桌面','flowfull',True),
    ('量价对账','reflow dense relatives flowfull flowverify',False),
)

def run(out,raw=RAW,extra=False):
    import numpy as np
    if not DLL.is_file():raise FileNotFoundError('请先构建缠论验证 Release')
    env=dict(os.environ,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',
             MKL_NUM_THREADS='1')
    out,raw=out.resolve(),raw.resolve(strict=True)
    out.mkdir(parents=True,exist_ok=False)
    info=[]
    start=monotonic()
    for name,parts,minute in PLAN:
        script=CODE/(name+'.py')
        args=[sys.executable,'-B','-u',str(script)]+parts.split()
        if minute:args+=['--raw',str(raw)]
        t=monotonic()
        print(f'{name} 开始',flush=True)
        log=out/(name+'.log')
        with log.open('xb') as stream:
            result=subprocess.run(args,cwd=out,env=env,stdout=stream,stderr=subprocess.STDOUT)
        if result.returncode:
            print(log.read_text(encoding='utf-8',errors='replace')[-2000:],file=sys.stderr)
            result.check_returncode()
        sec=round(monotonic()-t,2)
        info.append(dict(脚本=name,用时秒=sec,哈希=digest(script),日志=digest(log)))
        print(f'{name} 完成 {sec:.2f}s',flush=True)
    files={p.relative_to(out).as_posix():digest(p) for _,spec,_ in PLAN for p in sorted((out/spec.split()[-1]).rglob('*')) if p.is_file()}
    dump(out/'复算记录.json',dict(版本='MVS1+MVT1,D2,D3',Python=platform.python_version(),numpy=np.__version__,
        内核=digest(DLL),步骤=info,输出=files,总用时秒=round(monotonic()-start,2)))
    print('PASS',len(files),'files',flush=True)
    if extra:extend(out,raw)


def extend(out,raw=RAW):
    """在生成主账后追加双币、逐根价格路径、确认节奏、极值量价和单文件历史页。只允许尚未创建的输出。"""
    out,raw=out.resolve(strict=True),raw.resolve(strict=True)
    env=dict(os.environ,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',
             MKL_NUM_THREADS='1')
    steps=('双币方向','双币核算','量价路径','确认节奏','极值量价','极值核算','量价回放页')
    for name in steps:
        cmd=[sys.executable,'-B','-u',str(CODE/(name+'.py')),str(out)]
        if name=='双币方向':cmd+=['--raw',str(raw)]
        print(name,flush=True)
        with (out/(name+'.log')).open('xb') as stream:
            subprocess.run(cmd,check=True,env=env,cwd=out,stdout=stream,stderr=subprocess.STDOUT)
    hashes={p.relative_to(out).as_posix():digest(p) for group in ('pairscore','pairperf','pathstudy','tempo','anchored','anchorperf')
        for p in sorted((out/group).glob('*')) if p.is_file()}
    hashes['打开量价回放.html']=digest(out/'打开量价回放.html')
    dump(out/'追加记录.json',dict(脚本={name:digest(CODE/(name+'.py')) for name in steps},输出=hashes))
    print('EXTRA_PASS',len(hashes),flush=True)

if __name__=='__main__':
    if not __debug__:raise RuntimeError('须启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out',type=Path)
    cli.add_argument('--raw',type=Path,default=RAW)
    cmd=cli.add_mutually_exclusive_group()
    cmd.add_argument('--extra',action='store_true',help='同时生成双币复核、价格路径、确认节奏、极值量价及离线回放页')
    cmd.add_argument('--extend-only',action='store_true',help='只在已有主账上追加上述五个部分')
    args=cli.parse_args()
    if args.extend_only:extend(args.out,args.raw)
    else:run(args.out,args.raw,args.extra)
