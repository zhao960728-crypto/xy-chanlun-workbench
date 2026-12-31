"""在空目录按已登记步骤离线复算分型研究。不请求行情，不读账户，也不替换旧结果。"""
from __future__ import annotations
import argparse,hashlib,json,os
from pathlib import Path
import subprocess,sys,time

HERE=Path(__file__).resolve().parent
DLL=HERE/'bin/Release/net8.0/XYResearch.ChanChecks.dll'
STAGES=('native','binance','okx','timing','pages','stability','latency','overview')


def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def compute(prior,cache,extra,minutes,out,stages):
    if not DLL.is_file():
        raise FileNotFoundError('请先构建缠论验证 Release')
    env=dict(os.environ,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',OPENBLAS_NUM_THREADS='1',
             MKL_NUM_THREADS='1',OMP_NUM_THREADS='1',DOTNET_CLI_TELEMETRY_OPTOUT='1')
    out.mkdir(parents=True,exist_ok=True)
    logs=out/'运行记录'
    logs.mkdir(exist_ok=True)
    if 'native' in stages and any(f!=logs for f in out.iterdir()):
        raise FileExistsError('主研究须指定新目录')
    if 'native' not in stages and not (logs/'native.json').is_file():
        raise ValueError('此输出目录尚无成功的主研究阶段')
    if not set(stages)<=set(STAGES) or len(set(stages))!=len(stages):
        raise ValueError('复算阶段重复或不存在')

    def run(name,*args):
        if name.endswith('.py'):
            cmd=[sys.executable,'-B','-u',HERE/name]
        elif name.endswith('.mjs'):
            cmd=['node',HERE/name]
        else:
            cmd=['dotnet',DLL,name]
        step=(str(len(done)+1).zfill(2)+'_'+name).replace('.py','').replace('.mjs','')
        target=logs/(stage+'_'+step+'.log')
        print(stage,step,flush=True)
        start=time.perf_counter()
        with target.open('xb') as f:
            p=subprocess.run(list(map(str,cmd+list(args))),env=env,stdout=f,stderr=subprocess.STDOUT,cwd=HERE)
        if p.returncode!=0:
            print(target.read_text('utf8',errors='replace')[-1800:],flush=True)
            raise RuntimeError(f'{name} 失败，详见 {target}')
        done.append(dict(步骤=step,退出码=p.returncode,耗秒=round(time.perf_counter()-start,3),日志=sha(target)))
    detail=out/'detail-c';d1=out/'d1-b';c1=out/'c1'
    movement=out/'board-2120'
    for stage in (s for s in STAGES if s in stages):
        done=[]
        if (logs/(stage+'.json')).exists():
            raise FileExistsError('该阶段已有结果 '+stage)
        if stage=='native':
            run('分型底稿.py',prior,cache,out)
            run('分型归因.py',prior,out,detail)
            run('分型追加.py',extra,out/'extra')
            for step in ('cut','fit','replay'):
                run('分型协同.py',step,prior,out,c1)
            run('分型协同.py','extra',prior,out,c1,'--extra',out/'extra')
            run('分型接续.py',prior,out,c1/'prefix',d1)
            run('价格增量.py',prior,out,c1/'prefix',d1,out/'g1-a')
            run('分型分钟.py',prior,cache,out,out/'minute-d')
            for v in ('OKX','Binance'):
                run('regime-board',prior/('long-'+v),movement/v)
            run('等待时钟核验.py',movement,d1,prior)
            run('等待分组验收.mjs',movement,d1)
            run('行情分组验收.mjs',prior,out,detail,movement.name)
            run('快验历史核验.py',prior,movement)
            run('盘面分组验收.mjs',prior)
            run('行情回放页.py','data',prior,out,detail,out/'web-final')
            run('行情回放页.py','render',out/'web-final',out/'打开分型回放.html')
            run('行情页面核验.py',prior,out/'打开分型回放.html',out/'分型页检查')
        elif stage in ('binance','okx'):
            ok=stage=='okx'
            if ok:
                if not (minutes/'分钟补取.json').is_file():
                    raise FileNotFoundError('缺少完整的 OKX 分钟扩展，请参照分型研究说明准备')
                run('分钟扩展.py','all',prior,minutes,out,out/'x1')
            venue='OKX' if ok else 'Binance'
            k='O' if ok else 'B'
            raw=minutes if ok else cache
            fit=out/('g2'+k+'-a')
            choice=out/('g2'+k+'-final')
            run('分钟估计.py',venue,raw,fit)
            run('分钟择时.py',venue,prior,raw,out,fit,choice)
            run('继续等待.py',venue,prior,raw,out,choice,out/('v1'+k+'-a'))
            run('分钟对照页.py','data',venue,out,prior,raw,choice,out/('tweb'+k+'-final'))
        elif stage=='timing':
            for parent in ('binance','okx'):
                if not (logs/(parent+'.json')).is_file():
                    raise FileNotFoundError('缺少时钟阶段 '+parent)
            for venue,raw in (('Binance',cache),('OKX',minutes)):
                k=venue[0]
                run('共同路径.py',venue,raw,out,out/('p1'+k))
                run('双币抢先.py',venue,prior,raw,out,out/('j1'+k))
                run('右翼分钟.py',venue,prior,raw,out,out/('u1'+k))
                run('分钟盘面验收.py',venue,raw,out/('g2'+k+'-final'),out/('wing1'+k),'--edge',out/('u1'+k))
            run('五种提示.py',prior,out,out/'compare5')
        elif stage=='pages':
            if not (logs/'timing.json').is_file():
                raise FileNotFoundError('请先完成 timing 阶段')
            page=out/'打开分钟对照.html'
            run('分钟对照页.py','render',page,out/'twebO-final',out/'twebB-final','--edge',out)
            run('分钟页面核验.py',page,out/'分钟页检查',
                '--input','OKX',minutes,out/'g2O-final','--input','Binance',cache,out/'g2B-final','--edge',out)
        elif stage=='stability':
            if not (logs/'timing.json').is_file():
                raise FileNotFoundError('请先完成 timing 阶段')
            for venue,raw in (('Binance',cache),('OKX',minutes)):
                run('错相时钟.py',venue,raw,out,out/('w1'+venue[0]))
            run('错相汇总.py',out,out/'w1')
            for venue,raw in (('Binance',cache),('OKX',minutes)):
                run('错相提前.py',venue,raw,out,out/('w2'+venue[0]+'-full'))
            run('提前对照.py',out,out/'w2')
        elif stage=='latency':
            if not (logs/'stability.json').is_file():
                raise FileNotFoundError('请先完成 stability 阶段')
            run('一根等待.py',out,out/'w3')
            for venue,raw in (('Binance',cache),('OKX',minutes)):
                run('越界限时.py',venue,raw,out,out/('w4'+venue[0]))
        elif stage=='overview':
            for parent in ('pages','stability','latency'):
                if not (logs/(parent+'.json')).is_file():
                    raise FileNotFoundError('请先完成 '+parent+' 阶段')
            page=out/'打开研究结论.html'
            run('提前时长.py',out,out/'leads')
            run('提前与顺向.py',out,out/'l2')
            run('联合分档验收.mjs',out)
            run('提前一柱.py',out,out/'t3')
            run('研究总览.py',out,page)
            run('研究总览验收.py',out,page,out/'总览检查')
        with (logs/(stage+'.json')).open('x',encoding='utf8') as f:
            json.dump(dict(程序=sha(Path(__file__)),阶段=stage,步骤=done),f,ensure_ascii=False,indent=2)
        print('PASS',stage,len(done),flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('请启用断言')
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('prior','cache','extra','minutes','out'):
        cli.add_argument(name,type=lambda x:Path(x).resolve())
    cli.add_argument('--stages',choices=STAGES,nargs='+',default=STAGES)
    compute(**vars(cli.parse_args()))
