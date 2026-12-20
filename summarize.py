# -*- coding: utf-8 -*-
"""汇总本批 manifest, 打印状态分布。用法: python3 summarize.py <manifest.jsonl>"""
import json, sys
from collections import Counter

path = sys.argv[1]
c = Counter()
rows = []
with open(path, encoding='utf-8') as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        c[d.get('status', '?')] += 1
        rows.append(d)

print('=== 本批结果 ===')
for k, v in c.most_common():
    print(f'  {k}: {v}')
print(f'  合计: {len(rows)}')
errs = [r for r in rows if r.get('status') not in ('OK', 'NOMATCH')]
if errs:
    print(f'  需重试 {len(errs)} 个:')
    for r in errs[:20]:
        print(f"    {r.get('code')} {r.get('status')} {r.get('detail','')}")
