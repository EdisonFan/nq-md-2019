# -*- coding: utf-8 -*-
"""把各 job 的 artifact 合并成: 1) MD 打包 zip  2) 结果清单 manifest.jsonl
由 collect job 调用, 产物 commit 回仓库沉淀。
用法: python3 pack_out.py <parts_dir> <out_dir> <run_tag>
"""
import glob, json, os, sys, zipfile

parts_dir, out_dir, run_tag = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(out_dir, exist_ok=True)

# --- 合并清单 ---
manifest = []
for p in sorted(glob.glob(os.path.join(parts_dir, '*', 'result_*.json'))):
    try:
        with open(p, encoding='utf-8') as f:
            manifest.append(json.load(f))
    except Exception as e:
        print(f'[pack] 跳过坏清单 {p}: {e}')
manifest.sort(key=lambda x: x.get('code', ''))
mpath = os.path.join(out_dir, f'manifest_{run_tag}.jsonl')
with open(mpath, 'w', encoding='utf-8') as f:
    for m in manifest:
        f.write(json.dumps(m, ensure_ascii=False) + '\n')

# --- 打包 MD ---
mds = sorted(glob.glob(os.path.join(parts_dir, '*', '*.md')))
zpath = os.path.join(out_dir, f'md_{run_tag}.zip')
with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for p in mds:
        z.write(p, arcname=os.path.basename(p))

ok = sum(1 for m in manifest if m.get('status') == 'OK')
nomatch = sum(1 for m in manifest if m.get('status') == 'NOMATCH')
err = len(manifest) - ok - nomatch
print(f'[pack] MD {len(mds)} 个 -> {os.path.basename(zpath)} '
      f'({os.path.getsize(zpath)/1e6:.2f}MB)')
print(f'[pack] 清单 {len(manifest)} 条: OK={ok} NOMATCH={nomatch} 其他={err} '
      f'-> {os.path.basename(mpath)}')
