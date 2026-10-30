"""Protocol failure coverage without remote requests or production data changes."""
import base64
import copy
import io
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval_common import image_paths, item_content_hash, parse_pred, response_status
from run_eval import build_messages
from image_preflight import inspect_images


class ImageProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        Image.new("RGB", (200, 100), "red").save(self.root / "a.png")
        Image.new("RGB", (60, 120), "blue").save(self.root / "b.png")
        self.item = {"id": "q1", "question": "题目", "A": "甲", "B": "乙", "C": "丙", "D": "丁",
                     "answer": "A", "split": "dev", "figure_level": "required", "figure_path": "a.png",
                     "images": [{"path": "a.png", "role": "figure"}, {"path": "b.png", "role": "figure"}]}

    def test_every_image_in_order_is_sent_and_report_matches_actual_request(self):
        messages, used = build_messages(self.item, "zero", [], True, 100, self.root)
        self.assertTrue(used)
        parts = messages[1]["content"][1:]
        self.assertEqual(len(parts), 2)
        report = inspect_images([self.item], self.root, 100)
        import hashlib
        for part, row in zip(parts, report["images"]):
            data = base64.b64decode(part["image_url"]["url"].split(",", 1)[1])
            self.assertEqual(hashlib.sha256(data).hexdigest(), row["sent_sha256"])
            self.assertEqual(list(Image.open(io.BytesIO(data)).size), row["sent_size"])
        self.assertEqual(report["images"][0]["sent_size"], [100, 50])

    def test_content_fingerprint_changes_for_order_role_and_second_image_bytes(self):
        before = item_content_hash(self.item, self.root)
        reversed_item = copy.deepcopy(self.item)
        reversed_item["images"].reverse()
        self.assertNotEqual(before, item_content_hash(reversed_item, self.root))
        roles = copy.deepcopy(self.item)
        roles["images"][1]["role"] = "options"
        self.assertNotEqual(before, item_content_hash(roles, self.root))
        Image.new("RGB", (60, 120), "black").save(self.root / "b.png")
        self.assertNotEqual(before, item_content_hash(self.item, self.root))

    def test_explicit_list_cannot_drop_legacy_image_or_use_invalid_schema(self):
        for images in ([], None, "a.png", [{"path": "b.png", "role": "figure"}],
                       [{"path": "a.png", "role": "unknown"}], self.item["images"] * 2):
            with self.subTest(images=images), self.assertRaises(ValueError):
                image_paths({**self.item, "images": images}, self.root)

    def test_missing_corrupt_or_escaped_second_image_rejected(self):
        for path in ("missing.png", "../outside.png", "broken.png"):
            (self.root / "broken.png").write_bytes(b"broken")
            item = copy.deepcopy(self.item)
            item["images"][1]["path"] = path
            with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                build_messages(item, "zero", [], True, 100, self.root)

    def test_legacy_images_retained_and_text_only_cannot_omit_images(self):
        item = {k: v for k, v in self.item.items() if k != "images"}
        item["options_image"] = "b.png"
        self.assertEqual([r[0] for r in image_paths(item, self.root)], ["figure", "options"])
        with self.assertRaises(ValueError):
            build_messages(item, "zero", [], False, 100, self.root)


class FiniteParserTests(unittest.TestCase):
    def test_exact_whitelist(self):
        for answer in "ABCD":
            for wrapper in ("{}", "{}。", "{}.", "({})", "（{}）", "答案：{}", "答案: {}。"):
                self.assertEqual(parse_pred(" \n" + wrapper.format(answer) + "\t", "zero"), answer)
        for invalid in ("a", "A B", "A/B", "A\nB", "答案：A，因为B错误", "(A)。", "[A]", "选A", "答案：\nA"):
            self.assertEqual(parse_pred(invalid, "zero"), "", invalid)
        self.assertEqual(parse_pred("分析中 A 不成立。\n答案：B", "cot"), "B")
        self.assertEqual(parse_pred("分析\n答案：B。", "cot"), "")

    def test_refusal_conservative_and_answer_truncation_precedence(self):
        for text in ("抱歉，我无法回答这道题。", "I cannot answer this question."):
            self.assertEqual(response_status(text, "stop", "zero"), ("refusal", ""))
        for text in ("题干写着‘我无法回答这道题’", "A或B，我无法回答", "根据题意无法确定"):
            self.assertEqual(response_status(text, "stop", "zero"), ("unparseable", ""))
        self.assertEqual(response_status("A", "stop", "zero", refusal="policy"), ("ok", "A"))
        self.assertEqual(response_status("", "stop", "zero", refusal="policy"), ("refusal", ""))
        self.assertEqual(response_status("", "length", "zero", refusal="policy"), ("truncated", ""))
        self.assertEqual(response_status("", None, "zero", False, "policy"), ("api_error", ""))


if __name__ == "__main__":
    unittest.main()
