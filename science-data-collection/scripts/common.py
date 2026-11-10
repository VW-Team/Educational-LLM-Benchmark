import base64
import json
import mimetypes
import re
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def load_rows(path):
    with Path(path).open(encoding='utf-8-sig') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def resolve_asset(asset):
    path = (BASE / asset['path']).resolve()
    path.relative_to(BASE)
    return path


def eligible(row):
    if 'content_review_blocked' in row.get('risk_flags', []) or row.get('content_review', {}).get('status') == 'quarantined':
        return False, 'content_review_blocked'
    for risk in ('image_match_number_only_unverified', 'empty_option_without_options_image', 'answer_reparse_unresolved'):
        if risk in row.get('risk_flags', []):
            return False, risk
    if 'required_image_missing' in row.get('risk_flags', []):
        return False, 'required_image_missing'
    if row.get('image_role') == 'image_required' and not row.get('assets'):
        return False, 'required_image_missing'
    for asset in row.get('assets', []):
        try:
            exists = resolve_asset(asset).is_file()
        except (ValueError, OSError):
            return False, 'invalid_asset_path'
        if not exists:
            return False, 'missing_asset'
    return True, None


def build_request(row, embed=True):
    """Construct model input from an explicit whitelist; no answers or labels."""
    content = []
    assets = row.get('assets', [])
    used = set()

    def put_image(a):
        path = resolve_asset(a)
        url = 'data:' + (mimetypes.guess_type(path.name)[0] or 'application/octet-stream') + ';base64,' + base64.b64encode(path.read_bytes()).decode() if embed else a['path']
        content.append({'type': 'image_url', 'image_url': {'url': url}})
        used.add(a['asset_id'])

    def put_text(value):
        for part in re.split(r'(\[\[IMG\d+\]\])', value or ''):
            matches = [a for a in assets if a.get('legacy_token') == part]
            if matches:
                put_image(matches[0])
            elif part:
                content.append({'type': 'text', 'text': part})

    put_text(row.get('shared_material', ''))
    put_text(row['stem'])
    for a in assets:
        if a.get('placement') == 'stem' and a['asset_id'] not in used:
            put_image(a)
    for label, text in row['options'].items():
        put_text(f'{label}. {text}')
    for a in assets:
        if a['asset_id'] not in used:
            put_text('选项组合图' if a.get('placement') == 'options_group' else '题目配图或原题裁图')
            put_image(a)
    instruction = '请只输出一个最终选项字母，不附解释。' if row['question_type'] == 'single_choice' else '请只输出所有正确选项字母，按字母顺序排列，不附解释。'
    put_text(instruction)
    return dict(item_id=row['item_id'], subject=row['subject'], question_type=row['question_type'],
                messages=[{'role': 'system', 'content': '你是初中理科解题助手。根据题干、选项与配图作答。'},
                          {'role': 'user', 'content': content}])


def parse_answer(text, row):
    # Full-string whitelist, never find an isolated letter inside explanations.
    value = str(text).strip().upper()
    if not re.fullmatch(r'[A-E]+', value) or len(value) != len(set(value)):
        return None
    if not set(value) <= set(row['options']):
        return None
    if row['question_type'] == 'single_choice' and len(value) != 1:
        return None
    return ''.join(sorted(value))
