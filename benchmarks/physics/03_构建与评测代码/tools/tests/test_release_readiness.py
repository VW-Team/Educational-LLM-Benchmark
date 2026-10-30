import importlib.util
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('readiness', Path(__file__).resolve().parents[1]/'build_release_readiness.py')
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)


def row(i, source, question=None):
    return {'id': i, 'src_file': source, 'source_id': 'ONE_COLLECTION', 'question': question or i,
            'A': '甲', 'B': '乙', 'C': '丙', 'D': '丁', 'kind': '教辅', 'grade': '八年级',
            'domain': '声', 'figure_level': 'none', 'cognitive': '应用推理'}


class ReadinessTests(unittest.TestCase):
    def test_duplicate_ids_rejected(self):
        with self.assertRaises(ValueError): m.validate([row('a','x'),row('a','y')])

    def test_collection_id_does_not_merge_papers(self):
        rs = [row('a','一.docx','完全不同内容第一题'),row('b','二.docx','Another unrelated question')]
        _, groups, _, _, _ = m.build_groups(rs,{})
        self.assertNotEqual(groups['a'],groups['b'])

    def test_answer_and_question_versions_merged(self):
        self.assertEqual(m.paper_key('卷（原卷版）.docx'),m.paper_key('卷（解析版）(1).docx'))

    def test_ab_papers_remain_distinct(self):
        self.assertNotEqual(m.paper_key('第一章（A卷）.docx'),m.paper_key('第一章（B卷）.docx'))

    def test_renamed_identical_xml_merged(self):
        rs = [row('a','一.docx'),row('b','重命名.docx')]
        p, _, _, _, _ = m.build_groups(rs, {r['src_file']: {'document_xml_sha256':'abc'} for r in rs})
        self.assertEqual(p['a'],p['b'])

    def test_duplicate_edges_transitive(self):
        rs = [row('a','卷一.docx','相同的完整题目文字'),row('b','卷二.docx','相同的完整题目文字'),row('c','卷二.docx','不同题目')]
        _, g, _, _, near = m.build_groups(rs,{})
        self.assertEqual(len(set(g.values())),1)
        self.assertTrue(near)

    def test_numeric_normalization_keeps_sign_decimal(self):
        self.assertNotEqual(m.norm('1.5 V'),m.norm('15 V'))
        self.assertNotEqual(m.norm('-5 ℃'),m.norm('5 ℃'))

    def test_locator_ambiguous_is_not_unique(self):
        self.assertEqual(m.locate('相同题目',['相同题目','相同题目'])[0],'ambiguous')
        self.assertEqual(m.locate('完全不存在',['相同题目'])[0],'not_found')

    def test_source_suffix_resolution_does_not_guess_basename(self):
        paths = [Path('C:/root/A/卷.docx'),Path('C:/root/B/卷.docx')]
        self.assertEqual(len(m.resolve_source('卷.docx',paths)),2)
        self.assertEqual(m.resolve_source('A/卷.docx',paths),paths[:1])

    def test_split_deterministic_and_whole_groups(self):
        rs = [row(str(i),str(i)+'.docx') for i in range(12)]
        groups = [[str(i),str(i+1)] for i in range(0,12,2)]
        first = m.candidate_split(rs,groups,target=4)
        self.assertEqual(first,m.candidate_split(rs,groups,target=4))
        self.assertEqual(sum(v=='dev' for v in first.values()),4)
        for a,b in groups:self.assertEqual(first[a],first[b])

    def test_smoke_dev_only_unique(self):
        rs = [row(str(i),str(i)+'.docx') for i in range(20)]
        split = {r['id']: 'dev' if int(r['id'])<15 else 'test' for r in rs}
        rs[0]['options_image']='options.png'
        rs[1]['has_formula']=True
        picks=m.smoke(rs,split)
        ids=[r['item_id'] for r in picks]
        self.assertEqual(len(set(ids)),12)
        self.assertTrue(all(split[i]=='dev' for i in ids))
        self.assertIn('0',ids)
        self.assertIn('1',ids)


if __name__=='__main__': unittest.main()
