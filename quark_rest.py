#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""夸克网盘开放API RESTful 客户端 (纯HTTP, 不依赖 node CLI)。

来源: 从 quark-drive.cjs bundle 中逆向出的官方开放API:
  端点  https://open-api-drive.quark.cn/open/v1/...
  认证  Authorization: Bearer <accessToken>
  签名  x-pan-client-id / x-pan-tm / x-pan-token
        token = sha256(f"{METHOD}&{path}&{tm}&{signKey}")
  公参  每个请求带 req_id=<uuid4>

凭证来源优先级:
  1. 环境变量 QUARK_ACCESS_TOKEN / QUARK_DEVICE_ID  (GitHub Actions 用 secrets)
  2. 本地 config.json                              (沙箱 CLI 的 workbuddy 配置)

已实测通过: file/list, user/info, file/upload_pre + OSS PUT + file/upload_finish,
           file/move, file/get_download_url。
"""
import hashlib, json, os, time, uuid
import requests

API_BASE = 'https://open-api-drive.quark.cn'
CLIENT_ID = 'third_party_agent'
SIGN_KEY = 'cf134812e2de4032bd1cb7c3727e84b3'

DEFAULT_CONFIG = '/workspace/quarkclouddrive_offical/skills/quarkclouddrive/workbuddy/config.json'


class QuarkRest:
    def __init__(self, config_path=None, access_token=None, device_id=None, timeout=60):
        env_token = os.environ.get('QUARK_ACCESS_TOKEN')
        if access_token or env_token:
            self.access_token = access_token or env_token
            self.device_id = device_id or os.environ.get('QUARK_DEVICE_ID', '')
        else:
            path = config_path or DEFAULT_CONFIG
            self.cfg = json.load(open(path, encoding='utf-8'))
            uid = self.cfg['currentUserId']
            self.access_token = self.cfg[uid]['accessToken']
            self.device_id = self.cfg.get('deviceId', '')
        self.timeout = timeout
        self.sess = requests.Session()

    # ---- 底层签名与请求 ----
    @staticmethod
    def _sign(method, path, tm):
        raw = f'{method.upper()}&{path}&{tm}&{SIGN_KEY}'
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()

    def call(self, method, path, body=None, timeout=None, query_extra=None):
        """统一的签名请求。返回解析后的 JSON dict。
        签名只覆盖 path(不含query); query_extra 里的参数附加到 url 上。"""
        tm = str(int(time.time() * 1000))
        headers = {
            'Authorization': f'Bearer {self.access_token}',
            'x-pan-client-id': CLIENT_ID,
            'x-pan-tm': tm,
            'x-pan-token': self._sign(method, path, tm),
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        }
        url = f'{API_BASE}{path}?req_id={uuid.uuid4()}'
        if query_extra:
            url += '&' + '&'.join(f'{k}={v}' for k, v in query_extra.items())
        r = self.sess.request(method, url, headers=headers, json=body,
                              timeout=timeout or self.timeout)
        try:
            return r.json()
        except Exception:
            return {'_http_status': r.status_code, '_raw': r.text[:500]}

    # ---- 文件操作 ----
    def list_files(self, parent_fid, size=100, cursor=None):
        """列出目录内容。parent_fid 用 CLI 那种 '~xxx|yyy' 形态可直接传。
        cursor 为 next_query_cursor 对象(含 version/token)。"""
        body = {'parent_fid': parent_fid, 'size': size}
        if cursor:
            body['query_cursor'] = cursor
        return self.call('POST', '/open/v1/file/list', body)

    def list_all(self, parent_fid, size=100, max_items=None):
        """翻页取全部。返回 list of file dict。"""
        out, cursor = [], None
        while True:
            r = self.list_files(parent_fid, size=size, cursor=cursor)
            if r.get('status') != 0:
                raise RuntimeError(f'file/list failed: {r}')
            data = r.get('data') or {}
            out.extend(data.get('file_list') or [])
            if data.get('last_page') or not data.get('next_query_cursor'):
                break
            cursor = data['next_query_cursor']
            if max_items and len(out) >= max_items:
                break
        return out

    def file_info(self, fid, fetch_full_path=False):
        """GET 方法。注意: 签名用不含query的path, query参数单独拼接到url上。"""
        path = '/open/v1/file/info'
        params = {'fid': fid}
        if fetch_full_path:
            params['fetch_full_path'] = '1'
        return self.call('GET', path, query_extra=params)

    def move(self, fid, target_fid):
        """移动单个文件。fid 可为 str 或 list(批量)。"""
        fids = [fid] if isinstance(fid, str) else list(fid)
        return self.call('POST', '/open/v1/file/move',
                         {'fid_list': fids, 'to_pdir_fid': target_fid,
                          'action_type': 2})

    def get_download_url(self, fid):
        return self.call('POST', '/open/v1/file/get_download_url', {'fid': fid})

    def user_info(self):
        return self.call('GET', '/open/v1/user/info')

    # ---- 上传 ----
    def upload(self, local_path, parent_fid, filename=None, fmt='text/plain', attempts=3):
        """完整上传: upload_pre -> PUT 到 OSS -> upload_finish。返回 finish 响应。
        并发上传时服务端可能限流返回 status=0 但 data 为空, 故做重试与字段校验。"""
        filename = filename or os.path.basename(local_path)
        data = open(local_path, 'rb').read()
        sha1 = hashlib.sha1(data).hexdigest()
        md5 = hashlib.md5(data).hexdigest()
        now = int(time.time() * 1000)
        body = {
            'file_name': filename, 'size': len(data), 'sha1': sha1, 'md5': md5,
            'pdir_fid': parent_fid, 'format_type': fmt,
            'l_created_at': now, 'l_updated_at': now, 'l_shot_at': now,
            'same_path_file_reuse': True, 'parallel_upload': True,
            'hash_update': False, 'device_id': self.device_id,
            'device_name': 'WorkBuddy',
        }
        last_err = None
        for attempt in range(attempts):
            pre = self.call('POST', '/open/v1/file/upload_pre', body)
            if pre.get('status') != 0:
                last_err = f'upload_pre status={pre.get("status")} {str(pre.get("error_info"))[:120]}'
                time.sleep(2 * (attempt + 1))
                continue
            d = pre.get('data') or {}
            if not d.get('task_id'):
                last_err = f'upload_pre 无 task_id: {str(d)[:160]}'
                time.sleep(2 * (attempt + 1))
                continue
            # 上传分片到 OSS
            try:
                for u in d.get('upload_urls') or []:
                    h = dict(d.get('common_headers') or {})
                    si = u.get('signature_info') or {}
                    if si.get('signature'):
                        h['Authorization'] = si['signature']
                    if si.get('auth_type') == 'header' and si.get('header'):
                        h.update(si['header'])
                    put = self.sess.put(u['upload_url'], data=data, headers=h,
                                        timeout=max(self.timeout, 300))
                    put.raise_for_status()
            except Exception as e:
                last_err = f'OSS PUT 失败: {type(e).__name__}: {str(e)[:120]}'
                time.sleep(2 * (attempt + 1))
                continue
            # 确认完成
            fin = self.call('POST', '/open/v1/file/upload_finish',
                            {'task_id': d['task_id']})
            if fin.get('status') == 0 and (fin.get('data') or {}).get('finish'):
                return fin
            last_err = f'upload_finish 未完成: {str(fin)[:160]}'
            time.sleep(2 * (attempt + 1))
        raise RuntimeError(f'上传失败(重试{attempts}次): {last_err}')


if __name__ == '__main__':
    q = QuarkRest()
    ui = q.user_info()
    print('user:', json.dumps(ui.get('data', {}), ensure_ascii=False)[:200])
    MD_FID = ('~1q0SoU48ER84vRUBkAXyiAkIKGJd4DPo6gb5ESlifhM0ct4IXMjoj3OeKY7eccpSExNAi8aMpr_'
              'LLpkkS6gaAoU|x6951XUlhZc')
    files = q.list_all(MD_FID)
    print(f'md目录文件数: {len(files)}')
    for f in files[:3]:
        print(' -', f['filename'], f['size'])
