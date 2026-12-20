#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单公司年报处理: 官网查年报 -> 下载PDF -> GNN结构化转MD -> 清洗 -> 上传网盘(PDF+MD)。

与沙箱生产线 (md_2019_pipeline.py) 的官网查询/命名/清洗逻辑一字不差, 保证两端产出同构。
用法: python3 convert_one.py <company_cd> [--workdir ./work] [--no-upload]
"""
import argparse, json, os, re, sys, time

import requests
import pymupdf4llm

# ---- 官网参数 (与沙箱一致) ----
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36'
H = {'User-Agent': UA,
     'Referer': 'https://www.neeq.com.cn/disclosureInfoController/disclosure.html',
     'X-Requested-With': 'XMLHttpRequest', 'Accept': '*/*'}
API = 'https://www.neeq.com.cn/disclosureInfoController/productInfoResult.do'
KW = '2019年年度报告'
DOMAIN = 'https://www.neeq.com.cn'

# ---- 网盘目标目录 (secrets 注入) ----
MD_FID = os.environ.get('MD_FID', '')
PDF_FID = os.environ.get('PDF_FID', '')


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', flush=True)


# ---- 清洗: 转换后清理GNN版式的噪声, 分四步(与沙箱一致, 均为样本核验过的安全规则) ----
#   1) 删图片OCR乱码块 <!-- Start of picture text -->...<!-- End of picture text -->
#   2) ~~2~~ 019 -> 2019 (GNN误把数字加删除线); 去剩余~~
#   3) 去 <mark>/</mark> 高亮标签 (GNN给小标题加的高亮)
#   4) 删"有中文参与"的字间空格(PDF字距): 中文↔中文/数字↔中文
#      严格不碰: 数字↔数字(1 2不粘成12), 英文↔中文(SOHO 现代城保留), <br>保留(表格内换行)
_PIC_BLOCK = re.compile(r'\s*<!-- Start of picture text -->.*?<!-- End of picture text -->\s*', re.S)
_CN_SPACE = re.compile(
    r'(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff\d])'   # 中文 + 空格 + 中文/数字
    r'|(?<=[\d]) +(?=[\u4e00-\u9fff])'               # 数字 + 空格 + 中文
)


def clean_md(md):
    md = _PIC_BLOCK.sub('\n', md)
    md = re.sub(r'~~2~~\s*019', '2019', md)
    md = md.replace('~~', '')
    md = re.sub(r'</?mark>', '', md)
    md = _CN_SPACE.sub('', md)
    return md


# ---- 官网查询 ----
def newsession():
    s = requests.Session()
    try:
        s.get('https://www.neeq.com.cn/disclosureInfoController/disclosure_type.do?type=1&callback=cb',
              headers=H, timeout=20)
    except Exception:
        pass
    return s


def query_annual(s, code):
    """查某公司的年报。返回 (info, reason)。
    reason: None=命中; 'NOMATCH'=官网正常返回但无该年报; 'ERR'=请求/解析异常(可重试)
    >>> 关键: 必须区分 '确实没有' 与 '查失败', 否则并发限流会被误判成终态缺失。"""
    data = [('callback', 'cb'), ('startTime', ''), ('endTime', ''), ('page', '0'),
            ('companyCd', code), ('keyword', KW), ('siteId', '1'),
            ('sortfield', 'publishDate'), ('sorttype', 'asc'), ('keyword1', ''),
            ('disclosureType[]', '9503'), ('newThreeArray[]', '0'),
            ('newThreeArray[]', '1'), ('newThreeArray[]', '2')]
    try:
        r = s.post(API, data=data, headers=H, timeout=20)
    except Exception:
        return None, 'ERR'
    if r.status_code != 200:
        return None, 'ERR'
    txt = r.text.strip()
    if '(' not in txt:
        return None, 'ERR'
    try:
        j = json.loads(txt[txt.find('(') + 1:txt.rfind(')')])
        lst = j[0]['listInfo']['content']
    except Exception:
        return None, 'ERR'
    annual = [x for x in lst
              if KW in (x.get('disclosureTitle') or '')
              and '摘要' not in x['disclosureTitle']
              and '英文' not in x['disclosureTitle']
              and x.get('destFilePath')]
    if not annual:
        return None, 'NOMATCH'
    annual.sort(key=lambda x: x.get('publishDate') or '9999')
    return annual[0], None


def resolve_annual(code, attempts=6, nomatch_needed=3):
    """带重试地解析年报。返回 (info, status)。
    status: 'OK' / 'NOMATCH'(官网确无, 终态) / 'ERR_QUERY'(查询异常, 非终态待重试)
    连续 nomatch_needed 次确认 'NOMATCH' 才判定官网确实没有 —— 避免并发限流被误判。"""
    nm_streak = 0
    for i in range(attempts):
        s = newsession()
        info, reason = query_annual(s, code)
        if info:
            return info, 'OK'
        if reason == 'NOMATCH':
            nm_streak += 1
            if nm_streak >= nomatch_needed:
                return None, 'NOMATCH'
        else:
            nm_streak = 0
        log(f'  查询第 {i+1}/{attempts} 次: {reason}')
        time.sleep(1.5 * (i + 1))
    return None, 'ERR_QUERY'


def make_filename(code, info):
    title = info.get('disclosureTitle') or ''
    m = re.search(r']?([^:\]]+):' + re.escape(KW), title)
    short = m.group(1).strip() if m else ''
    short = re.sub(r'[\\/:*?"<>|\s]', '', short)
    date = info.get('publishDate') or ''
    return f'{code}_2019_{short}_{KW}_{date}.pdf'


def download_pdf(info, out_path, attempts=6):
    """下载PDF。403 时重试并重建session。"""
    url = DOMAIN + info['destFilePath']
    for i in range(attempts):
        try:
            resp = requests.get(url, headers={'User-Agent': UA,
                                             'Referer': 'https://www.neeq.com.cn/'},
                                timeout=180)
            if resp.status_code == 200 and len(resp.content) > 1000 \
                    and resp.content[:4] == b'%PDF':
                with open(out_path, 'wb') as f:
                    f.write(resp.content)
                return True, len(resp.content)
            log(f'  下载第 {i+1}/{attempts} 次: HTTP {resp.status_code}, '
                f'{len(resp.content)} 字节')
        except Exception as e:
            log(f'  下载第 {i+1}/{attempts} 次异常: {type(e).__name__}')
        time.sleep(2 + i * 2)
    return False, 0


def upload_to_quark(local_path, parent_fid, fmt):
    """上传单个文件。失败不抛异常, 返回 (ok, 详情) 由调用方决定成败。
    注: 网盘上传在并发下会被限流(实测20并发约25%失败率), 因此默认不启用,
    产出统一沉淀到 GitHub 仓库, 网盘补传由沙箱侧低并发完成。"""
    from quark_rest import QuarkRest
    try:
        q = QuarkRest()
        r = q.upload(local_path, parent_fid,
                     filename=os.path.basename(local_path), fmt=fmt)
        ok = r.get('status') == 0 and (r.get('data') or {}).get('finish')
        return ok, r
    except Exception as e:
        log(f'  上传异常: {type(e).__name__}: {str(e)[:180]}')
        return False, {'error': f'{type(e).__name__}: {str(e)[:180]}'}


def write_manifest(workdir, code, status, filename='', detail=''):
    """写单条结果清单, 由 collect job 合并成 manifest.jsonl 提交回仓库。"""
    import json as _json
    p = os.path.join(workdir, f'result_{code}.json')
    with open(p, 'w', encoding='utf-8') as f:
        _json.dump({'code': code, 'status': status, 'file': filename,
                    'detail': detail}, f, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('code')
    ap.add_argument('--workdir', default='./work')
    ap.add_argument('--upload-drive', action='store_true',
                    help='同时上传到网盘 (默认关闭: 网盘并发限流不稳定, 产出默认沉淀仓库)')
    args = ap.parse_args()
    code = args.code.strip()
    os.makedirs(args.workdir, exist_ok=True)

    # 网盘上传: 默认关闭。产出统一沉淀到 GitHub 仓库, 网盘补传由沙箱侧低并发完成。
    want_drive = args.upload_drive or \
        os.environ.get('UPLOAD_DRIVE', '').strip().lower() in ('1', 'true', 'yes')

    t_all = time.time()
    log(f'=== 处理 {code} ===')

    info, qstatus = resolve_annual(code)
    if not info:
        log(f'RESULT code={code} status={qstatus}')
        print(f'RESULT_JSON {{"code":"{code}","status":"{qstatus}"}}')
        write_manifest(args.workdir, code, qstatus)
        # NOMATCH 官网确无 -> 退出码0 (这是正常业务结果, 不该让job红)
        # ERR_QUERY 查询异常 -> 退出码8 (非终态, 需重试)
        return 0 if qstatus == 'NOMATCH' else 8

    fn = make_filename(code, info)
    log(f'文件名: {fn}')

    pdf_path = os.path.join(args.workdir, fn)
    ok, size = download_pdf(info, pdf_path)
    if not ok:
        log(f'RESULT code={code} status=ERR_DL')
        print(f'RESULT_JSON {{"code":"{code}","status":"ERR_DL"}}')
        write_manifest(args.workdir, code, 'ERR_DL', fn)
        return 4
    log(f'PDF下载完成 {size/1e6:.2f}MB')

    t0 = time.time()
    md = pymupdf4llm.to_markdown(pdf_path, show_progress=False, use_ocr=False)
    conv_s = time.time() - t0
    if not md or not md.strip():
        log(f'RESULT code={code} status=ERR_CONV (MD为空)')
        print(f'RESULT_JSON {{"code":"{code}","status":"ERR_CONV"}}')
        write_manifest(args.workdir, code, 'ERR_CONV', fn)
        return 5
    md = clean_md(md)
    md_path = os.path.join(args.workdir, fn[:-4] + '.md')
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(md)
    log(f'GNN转换+清洗完成 {conv_s:.1f}s, MD {len(md)} 字符 -> {os.path.basename(md_path)}')

    up_status = 'REPO'
    if want_drive:
        if not (MD_FID and PDF_FID):
            log('未配置 MD_FID/PDF_FID, 跳过网盘上传 (产出仍沉淀仓库)')
            up_status = 'REPO'
        else:
            t1 = time.time()
            ok_md, _ = upload_to_quark(md_path, MD_FID, 'text/x-web-markdown')
            log(f'  MD上传 {"成功" if ok_md else "失败"}')
            ok_pdf, _ = upload_to_quark(pdf_path, PDF_FID, 'application/pdf')
            log(f'  PDF上传 {"成功" if ok_pdf else "失败"}')
            up_status = 'OK' if (ok_md and ok_pdf) else 'ERR_UP'
            log(f'上传耗时 {time.time()-t1:.1f}s')
            if not (ok_md and ok_pdf):
                log(f'RESULT code={code} status=ERR_UP md={"ok" if ok_md else "fail"} '
                    f'pdf={"ok" if ok_pdf else "fail"}')
                print(f'RESULT_JSON {{"code":"{code}","status":"ERR_UP"}}')
                write_manifest(args.workdir, code, 'ERR_UP', fn)
                return 7

    log(f'RESULT code={code} status=OK conv={conv_s:.1f}s total={time.time()-t_all:.1f}s sink={up_status}')
    print(f'RESULT_JSON {{"code":"{code}","status":"OK","file":"{fn}",'
          f'"conv_s":{conv_s:.1f},"md_chars":{len(md)}}}')
    write_manifest(args.workdir, code, 'OK', fn, f'conv={conv_s:.1f}s')
    return 0


if __name__ == '__main__':
    sys.exit(main())
