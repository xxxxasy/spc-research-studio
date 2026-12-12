"""Scoped, non-destructive Zotero and Markdown synchronization. No third-party dependencies."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

FIELDS = {'method': '研究方法', 'conclusion': '研究结论', 'theory': '理论推导', 'experiment': '实验设计', 'dataset': '实证数据集', 'status': '阅读状态'}
NOTE_FIELDS = ['研究问题', '理论推导', '实验设置', '结果分析', '讨论', '结论', '局限性', '可复用表达']

def now():
    return datetime.now(timezone.utc).isoformat()

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

def atomic_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf8')
    os.replace(tmp, path)

def get_json(url):
    request = Request(url, headers={'Zotero-API-Version': '3'})
    try:
        with urlopen(request, timeout=15) as res:
            if int(res.headers.get('Content-Length', '0')) > 20000000:
                raise ValueError('Zotero 返回数据过大，请缩小文献集')
            data = res.read(20000001)
            if len(data) > 20000000:
                raise ValueError('Zotero 返回数据过大，请缩小文献集')
            return json.loads(data), dict(res.headers)
    except HTTPError as error:
        if error.code == 403:
            raise ValueError('请在 Zotero 设置 → 高级中开启「允许此计算机上的其他应用程序与 Zotero 通信」') from error
        raise ValueError('Zotero 接口返回 HTTP ' + str(error.code)) from error
    except URLError as error:
        raise ValueError('无法访问 Zotero，请打开桌面应用并检查本地 API 开关') from error

def zotero_collections():
    rows, _ = get_json('http://127.0.0.1:23119/api/users/0/collections?format=json')
    return [{'key': r['key'], 'name': r.get('data', {}).get('name', r['key'])} for r in rows]

def zotero_items(config):
    if config.get('scope') == 'collection':
        key = config.get('collection', '')
        if not re.fullmatch(r'[A-Z0-9]{8}', key):
            raise ValueError('请先选择要同步的 Zotero 文献集')
        route = 'collections/' + key + '/items/top'
    elif config.get('scope') == 'all':
        route = 'items/top'
    else:
        raise ValueError('请先设置同步范围')
    rows, headers = get_json('http://127.0.0.1:23119/api/users/0/' + route + '?format=json')
    server_id = next((v for k, v in headers.items() if k.lower() == 'zotero-server-id'), 'legacy-local')
    return rows, server_id

def merge_zotero(workspace, items, server_id):
    added, updated = 0, 0
    for item in items:
        data = item.get('data', {})
        if data.get('itemType') in ('attachment', 'note', 'annotation') or data.get('deleted'):
            continue
        key = item.get('key') or data.get('key')
        if not key or not data.get('title'):
            continue
        external_id = server_id + ':' + key
        paper = next((p for p in workspace['papers'] if p.get('zoteroId') == external_id), None)
        if paper is None:
            # Match pre-existing file imports conservatively by DOI, then exact title.
            doi = data.get('DOI', '').strip().lower()
            paper = next((p for p in workspace['papers'] if not p.get('zoteroId') and
                          ((doi and p.get('doi', '').strip().lower() == doi) or p.get('title') == data['title'])), None)
        if paper is None:
            paper = {'id': 'zotero-' + hashlib.sha256(external_id.encode()).hexdigest()[:20], 'status': '待读',
                     'obsidian': '待同步', **{f: '' for f in FIELDS if f != 'status'}}
            workspace['papers'].append(paper)
            added += 1
        old = copy.deepcopy(paper)
        paper.update({'zoteroId': external_id, 'zoteroKey': key, 'zoteroVersion': item.get('version', data.get('version', 0)),
                      'title': data['title'], 'author': '; '.join(c.get('name') or ' '.join(filter(None, [c.get('firstName'), c.get('lastName')])) for c in data.get('creators', [])),
                      'year': (re.search(r'\d{4}', data.get('date', '')) or [''])[0], 'doi': data.get('DOI') or data.get('url', ''),
                      'tags': '、'.join(t['tag'] for t in data.get('tags', []) if t.get('tag')), 'zotero': '自动同步',
                      'zoteroLink': 'zotero://select/library/items/' + key})
        if old != paper:
            updated += 1
    return {'added': added, 'updated': updated, 'total': len(workspace['papers'])}

def safe_folder(vault, relative='SPC科研工作台'):
    root = Path(vault).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError('请填写已存在的 Obsidian 知识库绝对路径')
    relative_path = Path(relative)
    if relative_path.is_absolute() or not relative or '..' in relative_path.parts or any(p.startswith('.') for p in relative_path.parts):
        raise ValueError('笔记子目录必须是知识库内的普通相对目录')
    root = root.resolve()
    target = root / relative_path
    if not target.resolve().is_relative_to(root):
        raise ValueError('笔记目录不能通过符号链接指向知识库外部')
    return target

def section(key, value):
    return '<!-- SPC:' + key + ':START -->\n' + str(value).strip() + '\n<!-- SPC:' + key + ':END -->'

def pattern(key):
    return re.compile(r'<!-- SPC:' + re.escape(key) + r':START -->\n([\s\S]*?)\n<!-- SPC:' + re.escape(key) + r':END -->')

def content_fields(record, kind):
    if kind == 'paper':
        return {k: str(record.get(k, '')) for k in FIELDS}
    return {'s' + str(i): str(record.get('sections', {}).get(name, '')) for i, name in enumerate(NOTE_FIELDS)}

def assign_field(record, kind, key, value):
    if kind == 'paper':
        if key == 'status' and value not in ('待读', '阅读中', '已阅读'):
            raise ValueError('阅读状态只能为：待读、阅读中、已阅读')
        record[key] = value
    else:
        record.setdefault('sections', {})[NOTE_FIELDS[int(key[1:])]] = value

def metadata(record, kind):
    if kind == 'paper':
        return '\n'.join(['# ' + record['title'], '', '作者：' + record.get('author', ''), '年份：' + str(record.get('year', '')),
                          'DOI：' + record.get('doi', ''), 'Zotero：' + record.get('zoteroLink', ''), '条目 ID：' + record['id']])
    return '\n'.join(['# ' + record['title'], '', '关联实验：' + '、'.join(record.get('expIds', [])), '笔记 ID：' + record['id']])

def record_path(folder, record, kind):
    key = hashlib.sha256(record['id'].encode()).hexdigest()[:16]
    title = re.sub(r'[^\w\u4e00-\u9fff .-]', '_', record.get('title', '记录'))[:65].strip() or '记录'
    return folder / ('文献阅读' if kind == 'paper' else '论文写作') / (key + '_' + title + '.md')

def synchronize_notes(workspace, config, baseline, conflict_store):
    folder = safe_folder(config['vault'], config.get('folder', 'SPC科研工作台'))
    folder.mkdir(parents=True, exist_ok=True)
    conflicts = []
    written = readback = 0
    for kind, records in [('paper', workspace['papers']), ('note', workspace['notes'])]:
        for record in records:
            identity = kind + ':' + record['id']
            prior = baseline.get(identity, {})
            file = Path(prior['path']) if prior.get('path') else record_path(folder, record, kind)
            if not file.resolve().is_relative_to(folder.resolve()) or file.is_symlink():
                raise ValueError('已关联的笔记不在当前同步目录内；请重新建立同步映射')
            file.parent.mkdir(parents=True, exist_ok=True)
            values = content_fields(record, kind)
            original = file.read_text(encoding='utf8') if file.exists() else None
            if original is None:
                labels = FIELDS if kind == 'paper' else {'s' + str(i): label for i, label in enumerate(NOTE_FIELDS)}
                text = section('meta', metadata(record, kind)) + '\n\n> 元数据由 Zotero / 工作台维护；下列标记之间的正文可直接编辑。保留 SPC 标记即可双向同步。\n\n'
                text += '\n\n'.join('## ' + labels[k] + '\n\n' + section(k, v) for k, v in values.items())
                text += '\n\n## 自由笔记\n\n此区域不会被同步程序改写。\n'
                if prior:
                    # Deleted files remain deleted; never silently resurrect them.
                    conflicts.append({'id': identity, 'field': 'file', 'path': str(file), 'reason': '笔记已移动或删除，请确认目录和映射；未重新创建'})
                    continue
                file.write_text(text, encoding='utf8')
                baseline[identity] = {'path': str(file), 'fields': values}
                written += 1
                if kind == 'paper': record['obsidian'] = '自动同步'
                continue
            text = original
            synced = dict(prior.get('fields', {}))
            record_conflict = False
            for key, local in values.items():
                found = pattern(key).findall(text)
                if len(found) != 1:
                    conflicts.append({'id': identity, 'field': key, 'path': str(file), 'reason': '同步标记缺失或重复；未修改该字段'})
                    record_conflict = True
                    continue
                remote = found[0].strip()
                local = local.strip()
                base = prior.get('fields', {}).get(key)
                if base is None and remote != local or base is not None and local != base and remote != base and local != remote:
                    conflicts.append({'id': identity, 'field': key, 'path': str(file), 'reason': '工作台与 Obsidian 均有修改', 'workspace': local, 'obsidian': remote, 'base': base})
                    record_conflict = True
                    continue
                if remote != local and remote != base:
                    try:
                        assign_field(record, kind, key, remote)
                        readback += 1
                    except ValueError as error:
                        conflicts.append({'id': identity, 'field': key, 'path': str(file), 'reason': str(error)})
                        record_conflict = True
                        continue
                    synced[key] = remote
                else:
                    text = pattern(key).sub(lambda _: section(key, local), text, count=1)
                    synced[key] = local
            if len(pattern('meta').findall(text)) == 1:
                text = pattern('meta').sub(lambda _: section('meta', metadata(record, kind)), text, count=1)
            if text != original:
                # Re-read before writing to avoid overwriting an edit during this sync pass.
                if file.read_text(encoding='utf8') != original:
                    conflicts.append({'id': identity, 'field': 'file', 'path': str(file), 'reason': '写入前文件再次变化，已跳过'})
                    continue
                backup_dir = conflict_store.parent / 'note-backups'
                backup_dir.mkdir(parents=True, exist_ok=True)
                backup = backup_dir / (digest({'id': identity, 'content': original}) + '.md')
                if not backup.exists():
                    backup.write_text(original, encoding='utf8')
                temp = file.with_suffix('.spc-tmp')
                temp.write_text(text, encoding='utf8')
                os.replace(temp, file)
                written += 1
            baseline[identity] = {'path': str(file), 'fields': synced}
            if kind == 'paper': record['obsidian'] = '存在冲突' if record_conflict else '自动同步'
    if conflicts:
        conflict_store.mkdir(parents=True, exist_ok=True)
        atomic_json(conflict_store / ('conflicts-' + digest(conflicts)[:12] + '.json'), {'time': now(), 'conflicts': conflicts})
    return {'written': written, 'readback': readback, 'conflicts': conflicts}
