"""从补位统计制作完全离线的分母与时点对照，不写入主盘面。"""
import argparse
import csv
import hashlib
import json
from pathlib import Path


def build(folder, target):
    root = Path(__file__).resolve().parent
    header = json.loads((folder / '核对.json').read_bytes())
    data = {'windows': header['分期']}
    # 原始统计已固定，避免误用其它试验的逐条文件。
    for name, key in [('总表','top'), ('分组','groups'), ('顺向变化分解','flips'), ('周区间','bounds'), ('逐条','cases')]:
        f = folder / (name+'.csv')
        if hashlib.sha256(f.read_bytes()).hexdigest() != header['结果'][f.name]:
            raise ValueError('文件指纹与复算不一致 '+f.name)
        with f.open(encoding='utf-8-sig', newline='') as reader:
            data[key] = list(csv.reader(reader))
    template = (root/'正式补位模板.html').read_text(encoding='utf-8')
    script = (root/'正式补位页.js').read_text(encoding='utf-8')
    if template.count('/*PAYLOAD*/') != 1 or template.count('/*SCRIPT*/') != 1:
        raise ValueError('页面模板占位有误')
    raw = json.dumps(data, ensure_ascii=False, separators=(',',':')).replace('<',r'\u003c')
    with target.open('x',encoding='utf-8',newline='\n') as f:
        f.write(template.replace('/*SCRIPT*/',script).replace('/*PAYLOAD*/',raw))
    print('CREATED',target.name,len(data['top'])-1,len(data['groups'])-1,len(data['cases'])-1)


if __name__=='__main__':
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('report',type=Path)
    args = cmd.parse_args()
    build(args.report,args.report/'提示时点对照.html')
