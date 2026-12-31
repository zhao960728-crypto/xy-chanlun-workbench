"""核对交易台独立产生的等待对照与 D1 逐根研究时钟。含全部未发、撤销、改价及尾部。"""
from pathlib import Path
import csv,json,gzip,argparse
from collections import Counter
from 分型样本 import VENUES,COINS,W,END,stamp,digest


def run(root,results,prior):
    with gzip.open(results/'全时钟.csv.gz','rt',encoding='utf-8-sig',newline='') as f:
        rows=[r for r in csv.DictReader(f) if r['方案'] in ('D1','等到分型')]
    counts=Counter()
    for ven in VENUES:
        for c in COINS:
            d=json.loads((root/ven/(c+'_timing.json')).read_bytes())
            assert d['version']=='chan-timing-1.0'
            native=root/ven/(c+'.json')
            assert digest(native)==digest(prior/('app-long-'+ven)/(c+'.json'))
            base=json.loads(native.read_bytes())
            keys={(s['id'],s['follow']):s for s in base['notices'] if s['quick']}
            events={(s['id'],s['follow'],'D1' if s['plan']=='tier' else '等到分型'):s for s in d['notices']}
            assert len(events)==len(d['notices']) and all(a['at']<=b['at'] for a,b in zip(d['notices'],d['notices'][1:]))
            outcomes={s['key']:s for s in d['outcomes']}
            paths={s['key']:s for s in d['paths']}
            assert len(paths)==len(d['paths']) and len(outcomes)==len(d['outcomes'])
            counts['原快验']+=len(keys)
            for r in rows:
                if (r['平台'],r['币'])!=(ven,c):
                    continue
                k=(r['编号'],int(r['跟随']))
                q=keys[k]
                assert stamp(q['at'])==r['原快验'] and q['version']==int(r['原版本'])
                s=events.pop((*k,r['方案']),None)
                if r['动作']=='未发':
                    assert s is None
                    counts['未发']+=1
                    continue
                counts[r['方案']]+=1
                assert s['at']==int(r['发出毫秒']) and q['at']==s['earlyAt'] and s['at']>=s['seen']
                assert q['version']==s['earlyVersion'] and q['extension']==s['earlyExtension'] and q['close']==s['earlyClose']
                assert s['action']==r['动作'] and s['name']==r['点型']
                assert s['price']==float(r['极值价']) and s['extreme']==int(r['极值毫秒'])
                assert s['version']==int(r['版本']) and s['earlyAt']<=s['at']
                if s['plan']=='tier' and s['action']!='重新达标':
                    assert s['at']-s['earlyAt']<=W*s['limit']
                z=outcomes.pop(s['key'],None)
                if r['处置毫秒']:
                    assert z['at']==int(r['处置毫秒']) and z['status']==r['处置'] and s['at']<z['at']<=s['at']+48*W
                    counts['处置']+=1
                else:
                    assert z is None
                p=paths.pop(s['key'],None)
                if r['次开']:
                    assert p['at']==s['at']+6*W<=END and p['entry']==float(r['次开']) and p['finish']==float(r['第六收'])
                    assert abs(p['move']*1e4-float(r['六根bp']))<1e-8
                    counts['价格']+=1
                else:
                    assert p is None
            assert not events and not paths and not outcomes
    print('桌面与逐根底稿完全一致',dict(counts))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('请启用断言')
    cmd=argparse.ArgumentParser(description=__doc__)
    for key in ('root','results','prior'):
        cmd.add_argument(key,type=Path)
    run(**vars(cmd.parse_args()))
