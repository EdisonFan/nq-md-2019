#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""下载一批 code 的 PDF, 打包成 zip 沉淀仓库, 不上传网盘。

复用 convert_one 的官网查询/下载函数, 保证与沙箱/转换线同构。
每个 zip 控制 < 100MB (GitHub 单文件上限), 约 40 个 PDF/包。

用法:
  python3 download_pdf_batch.py <batch_no> <out_zip> codes.txt
  # codes.txt 每行一个 code; out_zip 如 out_pdf/pdf_0001.zip
  # 产出: out_zip + result_<batch_no>.json (每个code的状态)
"""
import argparse, json, os, sys, time, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import convert_one as C


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('batch_no', type=int)
    ap.add_argument('out_zip')
    ap.add_argument('codes_file')
    args = ap.parse_args()

    # codes.txt 可能是每行一个, 也可能是空格分隔( Actions join )
    raw = open(args.codes_file, encoding='utf-8').read()
    codes = raw.split()
    workdir = f'work_pdf_{args.batch_no}'
    os.makedirs(workdir, exist_ok=True)
    os.makedirs(os.path.dirname(args.out_zip) or '.', exist_ok=True)

    results = []
    pdf_paths = []
    for code in codes:
        try:
            info, status = C.resolve_annual(code)
        except Exception as e:
            results.append({'code': code, 'status': 'ERR_QUERY', 'detail': type(e).__name__})
            continue
        if not info:
            results.append({'code': code, 'status': status})
            continue
        fn = C.make_filename(code, info)
        fp = os.path.join(workdir, fn)
        ok, size = C.download_pdf(info, fp)
        if ok:
            pdf_paths.append(fp)
            results.append({'code': code, 'status': 'OK', 'file': fn, 'size': size})
        else:
            results.append({'code': code, 'status': 'ERR_DL'})

    # 打包 (ZIP_STORED: PDF已压缩, 再压缩收益小且耗CPU; 用DEFLATED也无妨, 这里用STORED提速)
    with zipfile.ZipFile(args.out_zip, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for p in pdf_paths:
            z.write(p, os.path.basename(p))
    size_mb = os.path.getsize(args.out_zip) / 1e6
    C.log(f'批次 {args.batch_no}: PDF {len(pdf_paths)}/{len(codes)}, zip {size_mb:.1f}MB -> {args.out_zip}')

    with open(f'result_{args.batch_no}.json', 'w', encoding='utf-8') as f:
        json.dump({'batch': args.batch_no, 'results': results}, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
