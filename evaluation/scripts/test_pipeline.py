"""Local checks for input isolation, image binding and strict scoring."""
import json
import tempfile
import unittest
from pathlib import Path
from common import BASE, build_request, eligible, load_rows, parse_answer


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load_rows(BASE / 'data/items.jsonl')

    def test_strict_scoring(self):
        single = {'question_type': 'single_choice', 'options': dict.fromkeys('ABCD')}
        multi = {'question_type': 'multiple_choice', 'options': dict.fromkeys('ABCD')}
        self.assertEqual(parse_answer(' c\n', single), 'C')
        self.assertIsNone(parse_answer('答案是C', single))
        self.assertIsNone(parse_answer('AC', single))
        self.assertEqual(parse_answer('CA', multi), 'AC')
        self.assertIsNone(parse_answer('AA', multi))
        self.assertIsNone(parse_answer('F', multi))

    def test_input_whitelist(self):
        row = dict(self.rows[0], answer='DO_NOT_SEND_GOLD', explanation='DO_NOT_SEND_SOLUTION',
                   cognitive_level='DO_NOT_SEND_LABEL', legacy_record={'secret': 'DO_NOT_SEND_LEGACY'})
        request = json.dumps(build_request(row, embed=False), ensure_ascii=False)
        self.assertNotIn('DO_NOT_SEND', request)

    def test_explanation_images_not_sent(self):
        row=next((r for r in self.rows if r.get('explanation_assets')),None)
        if row is None:self.skipTest('No explanation images in this dataset')
        request=json.dumps(build_request(row,embed=False),ensure_ascii=False)
        for asset in row['explanation_assets']:
            self.assertNotIn(asset['path'],request)
        self.assertNotIn('[[EXPL_IMG',request)

    def test_image_binding(self):
        for subject in ('physics', 'chemistry', 'biology'):
            row = next((r for r in self.rows if r['subject'] == subject and r['assets']),None)
            if row is None:
                self.assertTrue(all(not r['has_image'] for r in self.rows if r['subject']==subject))
                continue
            request = build_request(row, embed=True)
            images = [c for c in request['messages'][1]['content'] if c['type'] == 'image_url']
            self.assertGreaterEqual(len(images), len(row['assets']))
            self.assertTrue(all(c['image_url']['url'].startswith('data:image/') for c in images))
            self.assertNotIn('[[IMG', json.dumps(request))

    def test_missing_image_exclusion(self):
        missing = [r for r in self.rows if r['image_role']=='image_required' and not r['assets']]
        manifest=json.loads((BASE/'data/package_manifest.json').read_text(encoding='utf-8'))
        if 'known_required_image_missing_count' in manifest:
            self.assertEqual(len(missing),manifest['known_required_image_missing_count'])
        self.assertTrue(all(not eligible(r)[0] for r in missing))
        fixture=dict(self.rows[0],image_role='image_required',assets=[],risk_flags=[])
        self.assertEqual(eligible(fixture),(False,'required_image_missing'))
        for risk in ('image_match_number_only_unverified','empty_option_without_options_image','answer_reparse_unresolved'):
            self.assertFalse(eligible(dict(self.rows[0],risk_flags=[risk]))[0])


if __name__ == '__main__':
    unittest.main()
