#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闭环同步器: 以网盘实际产出为事实来源, 推进 2019 年报处理队列。

做三件事:
  1) 扫描网盘 md 目录 -> 已完成的 code 集合 (真实产出, 而非本地记忆)
  2) 把网盘有、state.csv 缺失的补记为 OK (state.csv 断档也能自愈)
  3) 重算待处理队列, 写入 pending.txt (供 GitHub Actions 消费)

用法:
  python3 sync_queue.py --scan        # 只扫网盘并更新 state.csv
  python3 sync_queue.py --scan --write-pending --limit 500
"""
import argparse, csv, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quark_rest

WORK = '/workspace/mdwork_2019'
STATE = os.path.join(WORK, 'state.csv')
SEED = '/workspace/nq2019_种子代码.txt'
PENDING = '/workspace/gh_nq_md_2019/pending.txt'
MD_FID = '~1q0SoU48ER84vRUBkAXyiAkIKGJd4DPo6gb5ESlifhM0ct4IXMjoj3OeKY7eccpSExNAi8aMpr_LLpkkS6gaAoU|x6951XUlhZc'
PDF_FID = '~1pLvlQTu57_QkfnkNm_e0LGHv2DLLGj8aPKPjo21trUe5Uk44RNFlieb-RyeEsOypTdN215wDrcwjZc37TUGd5U|K-U8u4m_OwY'


def load_state():
    """返回 code -> 最新状态 (按文件出现顺序取最后一条)"""
    latest = {}
    if os.path.exists(STATE):
        for r in csv.DictReader(open(STATE, encoding='utf-8-sig')):
            code = (r.get('code') or '').strip()
            if code:
                latest[code] = r
    return latest


def scan_drive(q, fid, label, ext='.md'):
    """扫描网盘目录, 返回 {code: filename} (按扩展名过滤)"""
    t = time.time()
    out = {}
    for f in q.list_all(fid, size=100):
        fn = f.get('filename') or ''
        if fn.endswith(ext) and not fn.startswith('('):
            code = fn.split('_')[0]
            if code:
                out[code] = fn
    print(f'[{label}] 网盘扫描到 {len(out)} 个 {ext} 文件对应的 code ({time.time()-t:.1f}s)')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scan', action='store_true', help='扫描网盘并补记state')
    ap.add_argument('--write-pending', action='store_true', help='重算并写 pending.txt')
    ap.add_argument('--limit', type=int, default=500, help='pending 队列长度上限')
    args = ap.parse_args()

    codes = [l.strip() for l in open(SEED, encoding='utf-8') if l.strip()]
    latest = load_state()
    print(f'种子 {len(codes)}, state 记录 {len(latest)}')

    if args.scan:
        q = quark_rest.QuarkRest()
        drive_md = scan_drive(q, MD_FID, 'MD', '.md')
        drive_pdf = scan_drive(q, PDF_FID, 'PDF', '.pdf')
        # 补记: 网盘有 MD 但 state 里没有终态的
        add = []
        for code, fn in drive_md.items():
            st = latest.get(code, {}).get('status')
            if st not in ('OK', 'ERR_NOMATCH'):
                add.append((code, fn, 'OK', 'drive_scan'))
        if add:
            with open(STATE, 'a', newline='', encoding='utf-8-sig') as f:
                csv.writer(f).writerows(add)
            print(f'补记 {len(add)} 条 OK 到 state.csv')
            for code, fn, _, _ in add:
                latest[code] = {'code': code, 'filename': fn, 'status': 'OK'}
        # PDF 缺失但 MD 在的 -> 记为待补
        miss_pdf = [c for c in drive_md if c not in drive_pdf]
        if miss_pdf:
            print(f'⚠️ 有MD但缺PDF: {len(miss_pdf)} 个 -> {miss_pdf[:10]}')

    done = {c for c, r in latest.items() if r.get('status') in ('OK', 'ERR_NOMATCH')}
    todo = [c for c in codes if c not in done]
    print(f'已完成(终态) {len(done)}, 待处理 {len(todo)}')

    if args.write_pending:
        sel = todo[:args.limit]
        with open(PENDING, 'w', encoding='utf-8') as f:
            f.write('\n'.join(sel) + ('\n' if sel else ''))
        print(f'已写 pending.txt: {len(sel)} 个 (todo 位置 0..{len(sel)-1})')
        print(f'  首5: {sel[:5]}')
        print(f'  末5: {sel[-5:] if sel else []}')


if __name__ == '__main__':
    main()
