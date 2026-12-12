import copy
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion'))
from sync_core import merge_zotero, synchronize_notes, safe_folder, section
from server import Store

class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.vault = self.root / 'vault'
        self.vault.mkdir()
        self.config = {'vault': str(self.vault), 'folder': 'SPC科研工作台'}
        self.work = {'schema': 1, 'papers': [{'id': 'p1', 'title': 'SPC 论文', 'method': '原始方法', 'status': '待读'}],
                     'notes': [{'id': 'n1', 'title': '论文草稿', 'expIds': [], 'sections': {'研究问题': '初始研究问题'}}],
                     'experiments': [], 'results': [], 'history': []}
        self.base = {}
    def tearDown(self):
        self.temp.cleanup()
    def sync(self):
        return synchronize_notes(self.work, self.config, self.base, self.root / 'conflicts')
    def file(self):
        return Path(self.base['paper:p1']['path'])
    def test_first_export_and_idempotence(self):
        result = self.sync()
        self.assertEqual(result['written'], 2)
        result = self.sync()
        self.assertEqual(result['written'], 0)
        self.assertEqual(result['readback'], 0)
    def test_obsidian_readback_and_free_notes(self):
        self.sync()
        p = self.file()
        p.write_text(p.read_text().replace(section('method', '原始方法'), section('method', 'Obsidian 新方法')) + '\n个人附加内容\n')
        result = self.sync()
        self.assertEqual(self.work['papers'][0]['method'], 'Obsidian 新方法')
        self.assertEqual(result['readback'], 1)
        self.work['papers'][0]['conclusion'] = '工作台结论'
        self.sync()
        self.assertIn('个人附加内容', p.read_text())
        self.assertIn('工作台结论', p.read_text())
    def test_conflict_preserves_both_sides(self):
        self.sync()
        p = self.file()
        self.work['papers'][0]['method'] = '工作台改动'
        p.write_text(p.read_text().replace(section('method', '原始方法'), section('method', 'Obsidian 改动')))
        result = self.sync()
        self.assertEqual(len(result['conflicts']), 1)
        self.assertEqual(self.work['papers'][0]['method'], '工作台改动')
        self.assertIn('Obsidian 改动', p.read_text())
        self.assertEqual(self.base['paper:p1']['fields']['method'], '原始方法')
        p.write_text(p.read_text().replace(section('method', 'Obsidian 改动'), section('method', '工作台改动')))
        self.assertEqual(self.sync()['conflicts'], [])
    def test_deleted_note_not_recreated(self):
        self.sync()
        p = self.file()
        p.unlink()
        self.assertTrue(self.sync()['conflicts'])
        self.assertFalse(p.exists())
    def test_path_traversal_and_symlink_rejected(self):
        for path in ('../outside', '/tmp/outside', '.obsidian/plugins'):
            with self.assertRaises(ValueError): safe_folder(str(self.vault), path)
        outside = self.root / 'outside'
        outside.mkdir()
        (self.vault / 'link').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError): safe_folder(str(self.vault), 'link')
    def test_zotero_metadata_preserves_reading(self):
        self.work['papers'][0]['doi'] = '10.1234/test'
        items = [{'key': 'ABCDEFGH', 'version': 2, 'data': {'itemType': 'journalArticle', 'title': '更新标题', 'DOI': '10.1234/test', 'date': '2026-01-01', 'creators': [], 'tags': []}}]
        merge_zotero(self.work, items, 'server-a')
        self.assertEqual(len(self.work['papers']), 1)
        self.assertEqual(self.work['papers'][0]['method'], '原始方法')
        self.assertEqual(self.work['papers'][0]['title'], '更新标题')
        merge_zotero(self.work, items, 'server-a')
        self.assertEqual(len(self.work['papers']), 1)
        merge_zotero(self.work, items, 'server-b')
        self.assertEqual(len(self.work['papers']), 2)
    def test_workspace_revision_conflict(self):
        store = Store(self.root / 'state')
        tag = store.save(self.work, None)
        with self.assertRaises(ValueError): store.save(self.work, None)
        copy_work = copy.deepcopy(self.work)
        copy_work['papers'][0]['title'] = '新标题'
        self.assertNotEqual(store.save(copy_work, tag), tag)
    def test_automatic_sync_requires_scope_and_vault(self):
        store = Store(self.root / 'state')
        with self.assertRaises(ValueError): store.settings({'enabled': True})
        config = store.settings({'enabled': True, 'scope': 'all', 'vault': str(self.vault)})
        self.assertTrue(config['enabled'])
    def test_reading_state_validation(self):
        self.sync()
        p = self.file()
        p.write_text(p.read_text().replace(section('status', '待读'), section('status', '不合法的状态')))
        self.assertEqual(len(self.sync()['conflicts']), 1)
        self.assertEqual(self.work['papers'][0]['status'], '待读')

if __name__ == '__main__': unittest.main()
