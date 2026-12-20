#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把沉淀在 GitHub 仓库 out/ 的 MD 产物补传到网盘 md 目录, 并更新 state.csv。

稳定优先: 低并发(2线程) + 完整重试 + 幂等(已存在则跳过)。
用法:
  python3 sync_to_drive.py --limit 3      # 处理最近3个 zip
  python3 sync_to_drive.py --all
"""
import argparse, csv, io, json, os, subprocess, sys, threading, time, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quark_rest

REPO = '/workspace/gh_nq_md_2019'
OUT_DIR = os.path.join(REPO, 'out')
STATE = '/workspace/mdwork_2019/state.csv'
MD_FID = '~1q0SoU48ER84vRUBkAXyiAkIKGJd4DPo6gb5ESlifhM0ct4IXMjoj3OeKY7eccpSExNAi8aMpr_LLpkkS6gaAoU|x6951XUlhZc'

_lock = threading.Lock()


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', flush=True)


def git_pull():
    log('拉取仓库最新产物...')
    r = subprocess.run(['git', '-C', REPO, 'pull', '--ff-only'],
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        log(f'  git pull 失败: {(r.stderr or r.stdout)[:200]}')
        return False
    log(f'  {(r.stdout or "").strip().splitlines()[-1] if (r.stdout or "").strip() else "已是最新"}')
    return True


def existing_codes(q):
    """网盘 md 目录已有的 code (用于幂等跳过)"""
    out = set()
    for f in q.list_all(MD_FID, size=100):
        fn = f.get('filename') or ''
        if fn.endswith('.md') and not fn.startswith('('):
            out.add(fn.split('_')[0])
    return out


def upload_one(q, name, data):
    """上传单个MD(bytes)到网盘。返回 (ok, detail)"""
    import hashlib
    sha1 = hashlib.sha1(data).hexdigest()
    md5 = hashlib.md5(data).hexdigest()
    now = int(time.time() * 1000)
    body = {
        'file_name': name, 'size': len(data), 'sha1': sha1, 'md5': md5,
        'pdir_fid': MD_FID, 'format_type': 'text/x-web-markdown',
        'l_created_at': now, 'l_updated_at': now, 'l_shot_at': now,
        'same_path_file_reuse': True, 'parallel_upload': True,
        'hash_update': False, 'device_id': q.device_id, 'device_name': 'WorkBuddy',
    }
    for attempt in range(4):
        try:
            pre = q.call('POST', '/open/v1/file/upload_pre', body)
            if pre.get('status') != 0:
                log(f'    upload_pre status={pre.get("status")} '
                    f'{str(pre.get("error_info"))[:80]}')
                time.sleep(3 * (attempt + 1))
                continue
            d = pre.get('data') or {}
            if not d.get('task_id'):
                log('    upload_pre 无 task_id (限流), 重试')
                time.sleep(3 * (attempt + 1))
                continue
            for u in d.get('upload_urls') or []:
                h = dict(d.get('common_headers') or {})
                si = u.get('signature_info') or {}
                if si.get('signature'):
                    h['Authorization'] = si['signature']
                if si.get('auth_type') == 'header' and si.get('header'):
                    h.update(si['header'])
                put = q.sess.put(u['upload_url'], data=data, headers=h, timeout=300)
                put.raise_for_status()
            fin = q.call('POST', '/open/v1/file/upload_finish', {'task_id': d['task_id']})
            if fin.get('status') == 0 and (fin.get('data') or {}).get('finish'):
                return True, 'ok'
            log(f'    upload_finish 未完成: {str(fin)[:100]}')
        except Exception as e:
            log(f'    上传异常 {type(e).__name__}: {str(e)[:100]}')
        time.sleep(3 * (attempt + 1))
    return False, 'retry exhausted'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=1, help='处理最近N个 zip')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--no-pull', action='store_true')
    args = ap.parse_args()

    if not args.no_pull:
        git_pull()

    zips = sorted([f for f in os.listdir(OUT_DIR) if f.startswith('md_') and f.endswith('.zip')],
                  key=lambda x: int(x.split('_')[1].split('.')[0]))
    if not args.all:
        zips = zips[-args.limit:]
    if not zips:
        log('out/ 下没有 md_*.zip')
        return
    log(f'待处理 zip: {zips}')

    q = quark_rest.QuarkRest()
    have = existing_codes(q)
    log(f'网盘已有 {len(have)} 个 MD')

    done_rows = []
    for zf in zips:
        path = os.path.join(OUT_DIR, zf)
        log(f'--- {zf} ({os.path.getsize(path)/1e6:.2f}MB) ---')
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.endswith('.md')]
            ok_n = skip_n = fail_n = 0
            for n in names:
                base = os.path.basename(n)
                code = base.split('_')[0]
                if code in have:
                    skip_n += 1
                    done_rows.append((code, base, 'OK', 'gh_sync'))
                    continue
                data = z.read(n)
                ok, _ = upload_one(q, base, data)
                if ok:
                    ok_n += 1
                    have.add(code)
                    done_rows.append((code, base, 'OK', 'gh_sync'))
                else:
                    fail_n += 1
                    log(f'  ❌ 上传失败: {base}')
            log(f'  上传 {ok_n} / 跳过 {skip_n} / 失败 {fail_n}')

    if done_rows:
        with _lock:
            with open(STATE, 'a', newline='', encoding='utf-8-sig') as f:
                csv.writer(f).writerows(done_rows)
        log(f'已写入 state.csv: {len(done_rows)} 条')
    log('完成')


if __name__ == '__main__':
    main()
