#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""汇总各批次 result_*.json -> 生成 manifest, 推进 pdf_pending.txt。

终态(OK/NOMATCH)从队列移除; ERR_DL/ERR_QUERY 非终态, 回到队列尾部重试。
用法: python3 advance_pdf.py <batch_count> <manifest_out>
"""
import glob, json, sys

manifest_out = sys.argv[1]

rows = []
for fp in glob.glob('result_*.json'):
    try:
        d = json.load(open(fp, encoding='utf-8'))
        rows.extend(d.get('results', []))
    except Exception:
        pass

if not rows:
    print('无 result 数据, 跳过')
    sys.exit(0)

with open(manifest_out, 'w', encoding='utf-8') as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + '\n')

# 推进队列: 移除已处理的, 非终态回队
pending = [l.strip() for l in open('pdf_pending.txt', encoding='utf-8') if l.strip()]
handled = {r['code'] for r in rows}
retry = [r['code'] for r in rows if r.get('status') in ('ERR_DL', 'ERR_QUERY')]
new_pending = [c for c in pending if c not in handled] + retry
with open('pdf_pending.txt', 'w', encoding='utf-8') as f:
    f.write('\n'.join(new_pending) + ('\n' if new_pending else ''))

from collections import Counter
c = Counter(r.get('status') for r in rows)
print(f'汇总 {len(rows)} 条: {dict(c)} | 队列剩余 {len(new_pending)} (回队重试 {len(retry)})')
