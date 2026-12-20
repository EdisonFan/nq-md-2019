# -*- coding: utf-8 -*-
"""联网预检: 确认 runner 能访问官网与网盘API, 失败时给出明确日志(而非等到转换中途才报错)。"""
import os, sys, time
import requests

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36'
H = {'User-Agent': UA, 'Referer': 'https://www.neeq.com.cn/'}

ok = True

t = time.time()
try:
    r = requests.get('https://www.neeq.com.cn/', headers=H, timeout=30)
    print(f'[precheck] 官网 neeq.com.cn -> HTTP {r.status_code} '
          f'({time.time()-t:.1f}s, {len(r.content)} 字节)')
    if r.status_code != 200:
        ok = False
except Exception as e:
    print(f'[precheck] 官网不可达: {type(e).__name__}: {e}')
    ok = False

t = time.time()
try:
    r = requests.get('https://open-api-drive.quark.cn/open/v1/user/info',
                     headers={'Authorization': 'Bearer ' + os.environ.get('QUARK_ACCESS_TOKEN', 'x'),
                              'Accept': 'application/json'}, timeout=30)
    print(f'[precheck] 网盘API -> HTTP {r.status_code} ({time.time()-t:.1f}s) {r.text[:120]}')
except Exception as e:
    print(f'[precheck] 网盘API不可达: {type(e).__name__}: {e}')
    ok = False

print(f'[precheck] 结论: {"通过" if ok else "不通过"}')
sys.exit(0 if ok else 1)
