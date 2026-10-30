import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import export_dataset as e


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'items.jsonl'
        self.tax = self.root / 'taxonomy.csv'
        self.tax.write_text('年级,领域,主题\n八年级,力学,速度\n', encoding='utf-8-sig')
        self.rows = [dict(id='phy-0001', question='中文题干，带逗号\n第二行', A='"选项"', B='乙', C='丙', D='丁', answer='A',
                          domain='力学', grade='八年级', topic='速度', figure_level='required', cognitive='人工标签',
                          annotation_locks={'cognitive': {'human': True, 'reviewers': ['真人']}}, knowledge_points=['速度']),
                     dict(id='phy-0002', question='未知标签题', answer='D', domain='', topic=None, grade='', figure_level=None)]
        self.write_source()
        self.dest = self.root / 'snapshot'

    def write_source(self):
        self.source.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in self.rows), encoding='utf-8')

    def read_csv(self, path):
        with path.open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.DictReader(stream))

    def test_chinese_roundtrip_all_fields_and_locks(self):
        before = self.source.read_bytes()
        report = e.export(self.source, self.tax, self.dest)
        rows = self.read_csv(self.dest / 'data/physics_mcq.csv')
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['question'], self.rows[0]['question'])
        self.assertEqual(rows[0]['cognitive'], '人工标签')
        self.assertEqual(json.loads(rows[0]['annotation_locks']), self.rows[0]['annotation_locks'])
        self.assertEqual(json.loads(rows[0]['knowledge_points']), ['速度'])
        self.assertEqual(list(rows[0])[:8], e.CORE)
        self.assertEqual(report['item_count'], 2)
        self.assertEqual(before, self.source.read_bytes())
        self.assertFalse((self.dest / '认知难度核对表.html').exists())

    def test_unknowns_counted_in_both_coverage_tables(self):
        e.export(self.source, self.tax, self.dest)
        for name in ['物理主题覆盖表.csv', '物理领域覆盖表.csv']:
            rows = self.read_csv(self.dest / 'docs' / name)
            self.assertEqual(sum(int(r['已采集']) for r in rows), 2)
            self.assertEqual(sum(int(r['图像等级未知']) for r in rows), 1)
            self.assertEqual(sum(int(r['无图']) for r in rows), 0)
        topics = self.read_csv(self.dest / 'docs/物理主题覆盖表.csv')
        self.assertTrue(any(r['主题'] == '未标主题' and r['已采集'] == '1' for r in topics))
        self.assertTrue(all(r['目标候选数'] == '' for r in topics))

    def test_duplicate_id_no_partial_output(self):
        self.rows[1]['id'] = self.rows[0]['id']
        self.write_source()
        with self.assertRaises(ValueError):
            e.export(self.source, self.tax, self.dest)
        self.assertFalse(self.dest.exists())

    def test_bad_id_no_partial_output(self):
        self.rows[1]['id'] = '../wrong'
        self.write_source()
        with self.assertRaises(ValueError):
            e.export(self.source, self.tax, self.dest)
        self.assertFalse(self.dest.exists())

    def test_existing_snapshot_not_overwritten(self):
        e.export(self.source, self.tax, self.dest)
        before = (self.dest / 'data/physics_mcq.csv').read_bytes()
        self.rows[1]['id'] = self.rows[0]['id']
        self.write_source()
        with self.assertRaises(ValueError):
            e.export(self.source, self.tax, self.dest)
        self.assertEqual(before, (self.dest / 'data/physics_mcq.csv').read_bytes())

    def test_filename_collision_refused(self):
        self.rows[0]['domain'], self.rows[1]['domain'] = 'a/b', 'a:b'
        self.write_source()
        with self.assertRaises(ValueError):
            e.export(self.source, self.tax, self.dest)
        self.assertFalse(self.dest.exists())

    def test_publish_failure_leaves_no_partial_snapshot(self):
        with patch.object(e.os, 'rename', side_effect=OSError('fixture rename failure')):
            with self.assertRaises(OSError):
                e.export(self.source, self.tax, self.dest)
        self.assertFalse(self.dest.exists())
        self.assertFalse(list(self.root.glob('.export-staging-*')))

    def test_domain_files_have_every_id_once(self):
        e.export(self.source, self.tax, self.dest)
        ids = [r['id'] for p in (self.dest / 'data/by_domain').glob('*.csv') for r in self.read_csv(p)]
        self.assertEqual(sorted(ids), sorted(r['id'] for r in self.rows))

    def test_manifest_matches_files(self):
        manifest = e.export(self.source, self.tax, self.dest)
        for name, expected in manifest['files'].items():
            self.assertEqual(e.sha((self.dest / name).read_bytes()), expected)


if __name__ == '__main__':
    unittest.main()
