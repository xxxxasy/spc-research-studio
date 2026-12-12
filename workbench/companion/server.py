#!/usr/bin/env python3
"""SPC local workbench and optional Zotero/Obsidian sync service, loopback only."""
import argparse
import copy
import json
import os
import threading
import time
import webbrowser
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse
from sync_core import atomic_json, digest, now, safe_folder, zotero_collections, zotero_items, merge_zotero, synchronize_notes

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT.parent / '.local-runtime'
DEFAULTS = {'enabled': False, 'scope': 'collection', 'collection': '', 'vault': '', 'folder': 'SPC科研工作台', 'interval': 300, 'zotero': True, 'obsidian': True}

class Store:
    def __init__(self, directory):
        self.directory = directory
        self.lock = threading.RLock()
        self.sync_lock = threading.Lock()
        self.workspace = self.load('workspace.json', None)
        self.config = {**DEFAULTS, **self.load('sync-config.json', {})}
        self.baseline = self.load('sync-baseline.json', {})
        self.status = self.load('sync-status.json', {'lastRun': None, 'lastSuccess': None, 'error': '', 'logs': [], 'conflicts': []})
        self.stopped = threading.Event()

    def load(self, name, fallback):
        path = self.directory / name
        return json.loads(path.read_text(encoding='utf8')) if path.exists() else fallback

    def etag(self):
        return digest(self.workspace) if self.workspace is not None else None

    def save(self, data, etag):
        with self.lock:
            if etag != self.etag():
                raise ValueError('其他窗口或同步任务已有更新，请先导出当前备份再刷新')
            if data.get('schema') != 1 or not all(isinstance(data.get(k), list) for k in ('experiments', 'results', 'papers', 'notes', 'history')):
                raise ValueError('研究档案结构无效')
            self.workspace = data
            atomic_json(self.directory / 'workspace.json', data)
            return self.etag()

    def settings(self, data):
        config = {k: data.get(k, v) for k, v in DEFAULTS.items()}
        if config['scope'] not in ('all', 'collection'):
            raise ValueError('请设置有效的 Zotero 同步范围')
        if not isinstance(config['interval'], int) or not 60 <= config['interval'] <= 3600:
            raise ValueError('自动同步间隔需为 60—3600 秒')
        for key in ('enabled', 'zotero', 'obsidian'):
            if type(config[key]) is not bool:
                raise ValueError('同步开关格式不正确')
        for key in ('vault', 'folder', 'collection'):
            if not isinstance(config[key], str):
                raise ValueError('同步目录或文献集格式不正确')
        if config['obsidian'] and config['vault']:
            safe_folder(config['vault'], config['folder'])
        if config['enabled']:
            if config['zotero'] and config['scope'] == 'collection' and not config['collection']:
                raise ValueError('启用前请先选择文献集')
            if config['obsidian'] and not config['vault']:
                raise ValueError('启用前请填写 Obsidian 知识库路径')
            if not config['zotero'] and not config['obsidian']:
                raise ValueError('至少启用一个同步来源')
        with self.lock:
            if self.baseline and (config['vault'] != self.config['vault'] or config['folder'] != self.config['folder']):
                raise ValueError('已经存在笔记映射，请先备份并使用新的助手数据目录，不可直接切换知识库')
            self.config = config
            atomic_json(self.directory / 'sync-config.json', config)
        return config

    def sync(self):
        if not self.sync_lock.acquire(blocking=False):
            return {'busy': True, 'message': '已有同步任务正在运行'}
        try:
            config = copy.deepcopy(self.config)
            if self.workspace is None:
                raise ValueError('请先打开工作台，创建或导入研究档案')
            start = now()
            # Remote read occurs before taking the file/state lock.
            fetched = zotero_items(config) if config['zotero'] else None
            with self.lock:
                work = copy.deepcopy(self.workspace)
                result = {'time': start, 'zotero': {}, 'obsidian': {}}
                if fetched:
                    result['zotero'] = merge_zotero(work, *fetched)
                if config['obsidian']:
                    if not config['vault']:
                        raise ValueError('请先设置 Obsidian 知识库目录')
                    result['obsidian'] = synchronize_notes(work, config, self.baseline, self.directory / 'conflicts')
                changed = digest(work) != self.etag()
                if changed:
                    atomic_json(self.directory / 'backups' / ('before-sync-' + str(time.time_ns()) + '.json'), self.workspace)
                    work['history'].insert(0, {'time': start, 'title': '同步 Zotero / Obsidian', 'detail': '新增文献 %s；笔记回读字段 %s' % (result['zotero'].get('added', 0), result['obsidian'].get('readback', 0))})
                    work['history'] = work['history'][:250]
                    self.workspace = work
                    atomic_json(self.directory / 'workspace.json', work)
                atomic_json(self.directory / 'sync-baseline.json', self.baseline)
                self.status.update({'lastRun': start, 'lastSuccess': now(), 'error': '', 'conflicts': result['obsidian'].get('conflicts', [])})
                summary = {'time': now(), 'ok': True, 'message': '新增 %s 篇，写入 %s 篇，回读 %s 字段，冲突 %s 项' % (result['zotero'].get('added', 0), result['obsidian'].get('written', 0), result['obsidian'].get('readback', 0), len(self.status['conflicts']))}
                self.status['logs'] = [summary] + self.status.get('logs', [])[:49]
                atomic_json(self.directory / 'sync-status.json', self.status)
                return result
        except Exception as error:
            with self.lock:
                self.status.update({'lastRun': now(), 'error': str(error)})
                self.status['logs'] = [{'time': now(), 'ok': False, 'message': str(error)}] + self.status.get('logs', [])[:49]
                atomic_json(self.directory / 'sync-status.json', self.status)
            raise
        finally:
            self.sync_lock.release()

    def loop(self):
        elapsed = 0
        while not self.stopped.wait(1):
            elapsed += 1
            if self.config['enabled'] and elapsed >= self.config['interval']:
                elapsed = 0
                try:
                    self.sync()
                except Exception:
                    pass


def make_handler(store, port):
    allowed_hosts = {'127.0.0.1:' + str(port), 'localhost:' + str(port)}
    allowed_origins = {'http://' + host for host in allowed_hosts}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def respond(self, data, status=200):
            body = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def host_ok(self):
            if self.headers.get('Host') not in allowed_hosts:
                self.respond({'error': '主机校验失败'}, 403)
                return False
            return True

        def do_GET(self):
            if not self.host_ok(): return
            route = urlparse(self.path).path
            try:
                if route == '/api/workspace':
                    with store.lock:
                        self.respond({'data': store.workspace, 'etag': store.etag()})
                elif route == '/api/sync/status':
                    with store.lock:
                        self.respond({'mode': 'local', 'config': store.config, 'status': store.status, 'busy': store.sync_lock.locked(), 'etag': store.etag()})
                elif route == '/api/sync/collections':
                    self.respond({'collections': zotero_collections()})
                elif route in ('/', '/simulation.js'):
                    file = ROOT / 'www' / ('index.html' if route == '/' else 'simulation.js')
                    body = file.read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8' if route == '/' else 'text/javascript; charset=utf-8')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('Content-Security-Policy', "frame-ancestors 'none'")
                    self.send_header('Cache-Control', 'no-cache')
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.respond({'error': '页面不存在'}, 404)
            except Exception as error:
                self.respond({'error': str(error)}, 400)

        def do_POST(self): self.mutate()
        def do_PUT(self): self.mutate()
        def mutate(self):
            if not self.host_ok(): return
            if self.headers.get('Origin') not in allowed_origins or not self.headers.get('Content-Type', '').startswith('application/json'):
                self.respond({'error': '仅接受同源 JSON 写入请求'}, 403)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 5000000:
                    self.respond({'error': '请求为空或超过 5MB'}, 413)
                    return
                payload = json.loads(self.rfile.read(length))
                route = urlparse(self.path).path
                if route == '/api/workspace' and self.command == 'PUT':
                    self.respond({'etag': store.save(payload['data'], payload.get('etag'))})
                elif route == '/api/sync/config' and self.command == 'POST':
                    self.respond({'config': store.settings(payload)})
                elif route == '/api/sync/run' and self.command == 'POST':
                    self.respond(store.sync())
                else:
                    self.respond({'error': '未知操作'}, 404)
            except Exception as error:
                code = 409 if '已有更新' in str(error) else 400
                self.respond({'error': str(error)}, code)
    return Handler


def main():
    parser = argparse.ArgumentParser(description='SPC 科研工作台本地同步助手')
    parser.add_argument('--port', type=int, default=5173)
    parser.add_argument('--data-dir', type=Path, default=RUNTIME)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    store = Store(args.data_dir)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(store, args.port))
    thread = threading.Thread(target=store.loop, daemon=True)
    thread.start()
    url = 'http://127.0.0.1:' + str(args.port)
    print('SPC 研习台已启动：' + url, flush=True)
    print('数据目录：' + str(args.data_dir), flush=True)
    print('自动同步默认关闭。请在页面的同步中心选择范围、目录并启用。关闭此终端将停止助手。', flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        store.stopped.set()
        server.server_close()

if __name__ == '__main__': main()
