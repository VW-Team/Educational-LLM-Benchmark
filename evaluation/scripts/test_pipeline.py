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

    def test_image_binding(self):
        for subject in ('physics', 'chemistry', 'biology'):
            row = next(r for r in self.rows if r['subject'] == subject and r['assets'])
            request = build_request(row, embed=True)
            images = [c for c in request['messages'][1]['content'] if c['type'] == 'image_url']
            self.assertGreaterEqual(len(images), len(row['assets']))
            self.assertTrue(all(c['image_url']['url'].startswith('data:image/') for c in images))
            self.assertNotIn('[[IMG', json.dumps(request))

    def test_missing_image_exclusion(self):
        excluded = [r for r in self.rows if not eligible(r)[0]]
        self.assertEqual(len(excluded), 54)


if __name__ == '__main__':
    unittest.main()
