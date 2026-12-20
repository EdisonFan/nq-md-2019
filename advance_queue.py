#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""推进待处理队列: 消费 pending.txt 头部 N 个 code, 剩余部分写回; 未拿到终态结果的 code 排到队尾重试。

由 collect job 调用, 保证下一次 push 触发的新一轮能接着跑, 形成自持链路。
**不丢数据**: 本批里任何没有拿到 OK/NOMATCH 终态的 code(失败job/下载失败/查询失败)都会重新入队。

用法:
  python3 advance_queue.py <N> <manifest.jsonl> <batch_codes.json>
"""
import json
import os
import sys

PENDING = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pending.txt')
FINAL = ('OK', 'NOMATCH')


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    manifest_path = sys.argv[2] if len(sys.argv) > 2 else ''
    batch_path = sys.argv[3] if len(sys.argv) > 3 else ''

    if not os.path.exists(PENDING):
        print('[queue] pending.txt 不存在, 跳过')
        return

    with open(PENDING, encoding='utf-8') as f:
        lines = [l.strip() for l in f if l.strip()]

    # 本批实际拿到的结果
    got = {}
    if manifest_path and os.path.exists(manifest_path):
        with open(manifest_path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                got[str(d.get('code'))] = d.get('status')

    # 本批 code 清单
    batch = []
    if batch_path and os.path.exists(batch_path):
        with open(batch_path, encoding='utf-8') as f:
            try:
                batch = [str(x) for x in json.load(f)]
            except Exception:
                batch = []

    if n <= 0:
        print(f'[queue] N={n}, 队列不动 (剩余 {len(lines)})')
        return

    rest = lines[n:]
    retry = [c for c in batch if got.get(c) not in FINAL]
    # 去重(队列里已有的不再重复入队)
    in_queue = set(rest)
    retry = [c for c in retry if c not in in_queue]

    out = rest + retry
    with open(PENDING, 'w', encoding='utf-8') as f:
        if out:
            f.write('\n'.join(out) + '\n')

    ok_n = sum(1 for c in batch if got.get(c) == 'OK')
    nm_n = sum(1 for c in batch if got.get(c) == 'NOMATCH')
    print(f'[queue] 本批 {len(batch)} 个: OK={ok_n} NOMATCH={nm_n} 需重试={len(retry)}')
    print(f'[queue] 消耗 {n}, 队列剩余 {len(out)}')
    if retry:
        print(f'[queue] 重试清单: {retry[:20]}{" ..." if len(retry) > 20 else ""}')
    if not out:
        print('[queue] 队列已清空, 全量处理完成')


if __name__ == '__main__':
    main()
