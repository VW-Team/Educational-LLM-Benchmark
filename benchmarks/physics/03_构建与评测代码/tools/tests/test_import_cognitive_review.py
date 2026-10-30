import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import import_cognitive_review as m
from annotation_locks import reject_locked_rows


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.items = self.root / 'items.jsonl'
        self.rows = [{'id': 'phy-0001', 'cognitive': m.TIERS[0], 'question': 'fixture'},
                     {'id': 'phy-0002', 'cognitive': m.TIERS[1], 'question': 'fixture'}]
        self.items.write_text('\n'.join(json.dumps(r) for r in self.rows) + '\n', encoding='utf-8')
        self.before = self.items.read_bytes()
        self.sha = m.digest(self.before)

    def review(self, reviewer='甲', votes=None, **meta):
        path = self.root / (reviewer + '.json')
        records = votes if votes is not None else [dict(item_id=r['id'], machine=r['cognitive'], human=r['cognitive'], reason='') for r in self.rows]
        path.write_bytes(m.encoded({'meta': dict(dict(reviewer=reviewer, source_sha256=self.sha, batch_id='fixture-batch', date='2026-10-14'), **meta), 'items': records}))
        return str(path)

    def args(self, reviews, **kwargs):
        defaults = dict(review=reviews, items=str(self.items), source_sha256=None, adjudication=None,
                        annotations=str(self.root / 'annotations'), report=None, kappa_only=False, apply=False, batch_id=None, review_date=None)
        defaults.update(kwargs)
        return argparse.Namespace(**defaults)

    def assert_reject(self, args):
        with self.assertRaises(ValueError):
            m.run(args)
        self.assertEqual(self.before, self.items.read_bytes())

    def test_default_does_not_apply(self):
        m.run(self.args([self.review()]))
        self.assertEqual(self.before, self.items.read_bytes())

    def test_two_reviews_never_default_to_first(self):
        a = self.review()
        b = self.review('乙', [dict(item_id='phy-0001', machine=m.TIERS[0], human=m.TIERS[1], reason='different')])
        out = m.run(self.args([a, b]))
        self.assertEqual(out['comparison']['n_common_valid'], 1)
        self.assertEqual(out['applicable_count'], 0)
        self.assertEqual(self.before, self.items.read_bytes())
        self.assert_reject(self.args([a, b], apply=True))

    def test_kappa_degenerate_is_undefined(self):
        self.assertEqual(m.cohen_kappa([(m.TIERS[0], m.TIERS[0])] * 3), (None, 3))
        self.assertEqual(m.cohen_kappa([('', '')]), (None, 0))

    def test_kappa_known_example(self):
        self.assertEqual(m.cohen_kappa([(m.TIERS[0], m.TIERS[0]), (m.TIERS[1], m.TIERS[1])]), (1.0, 2))

    def test_blank_is_not_agreement(self):
        a = self.review(votes=[dict(item_id='phy-0001', machine=m.TIERS[0], human='', reason='')])
        b = self.review('乙')
        out = m.run(self.args([a, b]))
        self.assertEqual(out['comparison']['n_common_valid'], 0)
        self.assertEqual(out['applicable_count'], 0)

    def test_duplicate(self):
        r = dict(item_id='phy-0001', human='', machine=m.TIERS[0])
        self.assert_reject(self.args([self.review(votes=[r, r])], apply=True))

    def test_unknown(self):
        self.assert_reject(self.args([self.review(votes=[dict(item_id='unknown', human='', machine=m.TIERS[0])])], apply=True))

    def test_invalid_label(self):
        self.assert_reject(self.args([self.review(votes=[dict(item_id='phy-0001', human='同意', machine=m.TIERS[0])])]))

    def test_reviewer_required(self):
        self.assert_reject(self.args([self.review('未署名')]))

    def test_same_reviewer_rejected(self):
        a = self.review()
        self.assert_reject(self.args([a, a]))

    def test_version_mismatch(self):
        a = self.review()
        self.assert_reject(self.args([a], source_sha256='0' * 64))

    def test_legacy_explicit_binding(self):
        a = self.review()
        obj = json.loads(Path(a).read_text(encoding='utf-8'))
        del obj['meta']['source_sha256']
        Path(a).write_bytes(m.encoded(obj))
        self.assert_reject(self.args([a]))
        self.assertEqual(m.run(self.args([a], source_sha256=self.sha))['valid_counts'], [2])

    def test_machine_mismatch(self):
        a = self.review(votes=[dict(item_id='phy-0001', machine=m.TIERS[2], human='')])
        self.assert_reject(self.args([a]))

    def test_change_requires_reason(self):
        a = self.review(votes=[dict(item_id='phy-0001', machine=m.TIERS[0], human=m.TIERS[1])])
        self.assert_reject(self.args([a]))

    def reason_policy(self, review, **overrides):
        policy = dict(schema_version=1, rule='allow_missing_change_reasons', source_sha256=self.sha,
                      review_sha256=m.digest(Path(review).read_bytes()), reviewer='甲', authorized_by='甲',
                      batch_id='fixture-batch', review_date='2026-10-14', authorization_text='允许缺失理由如实登记')
        policy.update(overrides)
        path = self.root / 'reason_policy.json'
        path.write_bytes(m.encoded(policy))
        return str(path)

    def test_reason_exception_preserves_blank_and_archives_policy(self):
        a = self.review(votes=[dict(item_id='phy-0001', machine=m.TIERS[0], human=m.TIERS[1], reason='')])
        original = Path(a).read_bytes()
        policy = self.reason_policy(a)
        result = m.run(self.args([a], apply=True, missing_reason_policy=policy))
        lock = json.loads(self.items.read_text(encoding='utf-8').splitlines()[0])['annotation_locks']['cognitive']
        self.assertEqual(lock['reason'], '')
        self.assertTrue(lock['reason_missing'])
        self.assertFalse(lock['adjudicated'])
        self.assertEqual(result['missing_change_reason_ids'], ['phy-0001'])
        self.assertEqual(Path(a).read_bytes(), original)
        archived = self.root / 'annotations/policies' / m.digest(Path(policy).read_bytes()) / 'original.json'
        self.assertEqual(archived.read_bytes(), Path(policy).read_bytes())

    def test_reason_exception_requires_exact_bindings(self):
        a = self.review(votes=[dict(item_id='phy-0001', machine=m.TIERS[0], human=m.TIERS[1], reason='')])
        for key, value in [('source_sha256', '0'*64), ('review_sha256', '0'*64), ('reviewer', '乙'),
                           ('batch_id', 'other'), ('review_date', '2026-10-15'), ('authorized_by', '乙'),
                           ('authorization_text', '')]:
            with self.subTest(key=key):
                policy = self.reason_policy(a, **{key: value})
                self.assert_reject(self.args([a], apply=True, missing_reason_policy=policy))

    def test_reason_exception_does_not_allow_two_review_shortcut(self):
        a = self.review()
        b = self.review('乙')
        self.assert_reject(self.args([a, b], apply=True, missing_reason_policy=self.reason_policy(a)))

    def test_reason_exception_preserves_machine_version_check(self):
        a = self.review(votes=[dict(item_id='phy-0001', machine=m.TIERS[2], human=m.TIERS[1], reason='')])
        self.assert_reject(self.args([a], apply=True, missing_reason_policy=self.reason_policy(a)))

    def test_apply_archives_and_locks(self):
        a = self.review()
        out = m.run(self.args([a], apply=True))
        tx = Path(out['transaction'])
        self.assertEqual((tx / 'before.jsonl').read_bytes(), self.before)
        self.assertEqual((tx / 'after.jsonl').read_bytes(), self.items.read_bytes())
        self.assertTrue((tx / 'COMMITTED.json').exists())
        archives = list((self.root / 'annotations/incoming').glob('*/original.json'))
        self.assertEqual(archives[0].read_bytes(), Path(a).read_bytes())
        row = json.loads(self.items.read_text(encoding="utf-8").splitlines()[0])
        self.assertTrue(row['annotation_locks']['cognitive']['human'])

    def test_locked_reapply_rejected(self):
        a = self.review()
        m.run(self.args([a], apply=True))
        self.before = self.items.read_bytes()
        self.sha = m.digest(self.before)
        a = self.review()
        self.assert_reject(self.args([a], apply=True))

    def test_adjudication_exact_conflicts(self):
        a = self.review()
        b = self.review('乙', [dict(item_id='phy-0001', machine=m.TIERS[0], human=m.TIERS[1], reason='different')])
        adj = self.review('丙', [dict(item_id='phy-0001', human=m.TIERS[2], reason='adjudication')])
        out = m.run(self.args([a, b], adjudication=adj, apply=True))
        self.assertEqual(out['comparison']['agreement'], 0)
        rows = [json.loads(l) for l in self.items.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows[0]['cognitive'], m.TIERS[2])
        self.assertEqual(rows[1], self.rows[1])
        self.assertEqual(len(list((self.root / 'annotations/adjudicated').glob('*/original.json'))), 1)

    def test_incomplete_adjudication_rejected(self):
        a = self.review()
        b = self.review('乙', [dict(item_id='phy-0001', machine=m.TIERS[0], human=m.TIERS[1], reason='different')])
        adj = self.review('丙', [dict(item_id='phy-0002', human=m.TIERS[2], reason='wrong id')])
        self.assert_reject(self.args([a, b], adjudication=adj, apply=True))

    def test_csv_identity_mixed_rejected(self):
        p = self.root / 'review.csv'
        p.write_text('item_id,机器判定,人工判定,复核人,日期\nphy-0001,基础记忆,,甲,2026-10-14\nphy-0002,应用推理,,乙,2026-10-14\n', encoding='utf-8-sig')
        self.assert_reject(self.args([str(p)], source_sha256=self.sha))

    def test_legacy_csv_supported(self):
        p = self.root / 'review.csv'
        p.write_text('item_id,机器判定,人工判定,复核人,日期\nphy-0001,基础记忆,基础记忆,甲,2026-10-14\nphy-0002,应用推理,,甲,2026-10-14\n', encoding='utf-8-sig')
        self.assertEqual(m.run(self.args([str(p)], source_sha256=self.sha))['valid_counts'], [1])

    def test_immutable_record_rejects_overwrite(self):
        p = self.root / 'receipt'
        m.immutable(p, b'original')
        m.immutable(p, b'original')
        with self.assertRaises(ValueError):
            m.immutable(p, b'changed')
        self.assertEqual(p.read_bytes(), b'original')

    def test_automatic_tags_refuse_locks(self):
        for field in ['cognitive', 'topic', 'knowledge_points', 'domain', 'grade']:
            with self.subTest(field=field), self.assertRaises(ValueError):
                reject_locked_rows([{'id': 'fixture', 'annotation_locks': {field: {'human': True}}}], [field])
        reject_locked_rows(self.rows, ['cognitive'])

    def test_apply_and_kappa_only_rejected(self):
        self.assert_reject(self.args([self.review()], apply=True, kappa_only=True))

    def test_concurrent_import_lock_refuses_write(self):
        lock = Path(str(self.items.resolve()) + '.annotation.lock')
        lock.write_text('other process', encoding='utf-8')
        self.assert_reject(self.args([self.review()], apply=True))
        self.assertTrue(lock.exists())

    def test_replace_failure_preserves_source_and_receipt(self):
        from unittest.mock import patch
        a = self.review()
        with patch.object(m, 'atomic_replace', side_effect=OSError('simulated disk error')):
            with self.assertRaises(OSError):
                m.run(self.args([a], apply=True))
        self.assertEqual(self.before, self.items.read_bytes())
        transactions = list((self.root / 'annotations/transactions').iterdir())
        self.assertEqual(len(transactions), 1)
        self.assertFalse((transactions[0] / 'COMMITTED.json').exists())
        self.assertEqual((transactions[0] / 'before.jsonl').read_bytes(), self.before)
        self.assertFalse(Path(str(self.items.resolve()) + '.annotation.lock').exists())

    def test_third_review_rejected(self):
        self.assert_reject(self.args([self.review('甲'), self.review('乙'), self.review('丙')]))

    def test_duplicate_dataset_id_rejected(self):
        self.items.write_bytes(self.before + self.before)
        self.before = self.items.read_bytes()
        self.assert_reject(self.args([self.review()]))

    def test_real_taggers_stop_before_writes(self):
        import subprocess
        for script, field in [('tag_cognitive.py', 'cognitive'), ('tag_topic.py', 'topic')]:
            with self.subTest(script=script):
                rows = [dict(self.rows[0], annotation_locks={field: {'human': True}})]
                self.items.write_bytes((''.join(json.dumps(r) + '\n' for r in rows)).encode('utf-8'))
                before = self.items.read_bytes()
                proc = subprocess.run([sys.executable, '-B', str(Path(m.__file__).parent / script),
                                       '--items', str(self.items)], capture_output=True)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(b'reject_locked_rows', proc.stderr)
                self.assertEqual(self.items.read_bytes(), before)

    def test_missing_metadata_reported_and_apply_blocked(self):
        p = self.review(batch_id='', date='')
        report = m.run(self.args([p]))
        self.assertEqual(report['metadata'][0]['missing_metadata'], ['batch_id', 'date'])
        self.assert_reject(self.args([p], apply=True))

    def test_cli_legacy_registration_preserves_original(self):
        p = self.review(batch_id='', date='')
        original = Path(p).read_bytes()
        result = m.run(self.args([p], apply=True, batch_id='registered-batch', review_date='2026-10-14'))
        self.assertEqual(result['metadata'][0]['registration_sources']['date'], 'cli_registration')
        self.assertEqual(original, Path(p).read_bytes())

    def test_wrong_calendar_date_rejected(self):
        for invalid in ['2026-02-30', '2026-13-01', '2026-1-1', 'yesterday']:
            with self.subTest(date=invalid):
                self.assert_reject(self.args([self.review(date=invalid)]))

    def test_registration_conflict_rejected(self):
        p = self.review()
        self.assert_reject(self.args([p], batch_id='another-batch'))
        self.assert_reject(self.args([p], review_date='2026-10-15'))

    def test_different_batches_rejected(self):
        self.assert_reject(self.args([self.review('甲'), self.review('乙', batch_id='other')]))

    def test_adjudication_missing_metadata_blocks_apply(self):
        a = self.review()
        b = self.review('乙', [dict(item_id='phy-0001', machine=m.TIERS[0], human=m.TIERS[1], reason='different')])
        adj = self.review('丙', [dict(item_id='phy-0001', human=m.TIERS[2], reason='adjudication')], date='')
        self.assert_reject(self.args([a, b], adjudication=adj, apply=True))

    def test_csv_empty_date_reported_not_implicitly_filled(self):
        p = self.root / 'emptydate.csv'
        p.write_text('item_id,机器判定,人工判定,复核人,日期\nphy-0001,基础记忆,基础记忆,甲,\n', encoding='utf-8-sig')
        args = self.args([str(p)], source_sha256=self.sha)
        report = m.run(args)
        self.assertEqual(report['metadata'][0]['missing_metadata'], ['batch_id', 'date'])
        args.apply = True
        self.assert_reject(args)


if __name__ == '__main__':
    unittest.main()
