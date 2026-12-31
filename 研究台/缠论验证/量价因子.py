"""MVS1。输入仅包含本时点及以前已完成的五分钟柱，不接收标签或结局。"""
from __future__ import annotations
import math
from 分型样本 import W,EXT,TURN,TYPES


def div(x,d):
    return float(x/d) if d>0 else 0.


def cap(x,scale=1.):
    return max(-1.,min(1.,x/scale))


def factors(p,bars):
    """周期从当前相位首日 UTC 0 时加该相位的偏移算起。高周期只在完整边界推进。"""
    n=len(bars)
    assert n==p.idx+1 and bars[-1,0]+W==p.at
    assert int(bars[0,0])%(48*W)<W
    if n<240:return None
    side=p.side
    closes=bars[:,4]
    vol=bars[:,5]
    def pressure(step,number):
        end=n//step*step-1
        assert end>=number*step and int(bars[end,0])+W<=p.at
        ds=[float(closes[j]-closes[j-step]) for j in range(end-(number-1)*step,end+1,step)]
        # 有向净变动除以相同周期变动的均方根乘根数。按步长独立收盘。
        return side*div(sum(ds),math.sqrt(number*sum(x*x for x in ds)))
    a,b,c=[pressure(k,4) for k in (3,12,48)]
    stack=(a+b+c)/3
    agree=(math.copysign(1,a) if a else 0)+(math.copysign(1,b) if b else 0)+(math.copysign(1,c) if c else 0)
    u=bars[-1];op,high,low,close,now=map(float,u[1:])
    size=high-low
    body=side*div(close-op,size)
    place=side*div(2*close-high-low,size)
    mean20=sum(float(z) for z in vol[-21:-1])/20
    base=sum(float(z) for z in vol[-42:-6])/36
    short=sum(float(z) for z in vol[-6:])/6
    def logratio(x,d):
        return math.log2(min(4.,max(.25,x/d)))*.5 if d>0 else 0.
    q=logratio(now,mean20)
    v=logratio(short,base)
    r=pressure(1,6)
    slow=pressure(1,36)
    last=pressure(1,3)
    absdev=[abs(float(closes[i]-closes[i-1])) for i in range(n-72,n)]
    avg=sum(absdev)/72
    speed=logratio(sum(absdev[-6:])/6,sum(absdev[:-6])/66)
    stride=side*cap(div(close-closes[-2],avg),3.)
    dist=side*cap(div(close-p.price,avg),10.)
    # 一类偏重逆向衰减，二类与跟随类二看长短周期差，三类看放量离开后的承接。
    first=p.family=='一类'
    third=p.family=='三类'
    shape=(a-c)*.5 if first else (a+c)*.5 if third else (b+c-2*last)*.25
    thrust=place*max(0,q) if first else (v-q)*.5 if third else -q*min(0.,last)
    strength=(last-slow)*.5 if first else r*slow if third else (slow-last)*.5
    return dict(十五分=a,一小时=b,四小时=c,多周期合力=stack,多周期投票=agree/3,长短分歧=abs(a-c)*.5,
                当柱量比对数=q,近段量比对数=v,收盘位置=place,量价响应=q*body,放量受阻=q*(body-place)*.5,
                三柱冲力=last,六柱冲力=r,三十六柱冲力=slow,相对波动=speed,当根进展=stride,极值距离=dist,
                分型周期=shape,分型量能=thrust,分型强弱=strength,合力量价=stack*(v-q)*.5,冲力量价=r*q)


M_COL=['十五分','一小时','四小时','多周期合力','多周期投票','长短分歧','分型周期']
V_COL=['当柱量比对数','近段量比对数','收盘位置','量价响应','放量受阻','分型量能']
S_COL=['三柱冲力','六柱冲力','三十六柱冲力','相对波动','当根进展','极值距离','分型强弱']
ALL_COL=M_COL+V_COL+S_COL+['合力量价','冲力量价']
