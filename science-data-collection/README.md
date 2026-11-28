# 初中理科题目数据集

本数据集包含物理、化学、生物各 1000 道，共 3000 道，采用本周所发新版 JSON 收集模板。

- `data/questions.jsonl` 为 UTF-8 编码，每行一道题，可按 `subject` 读取分科题目。
- `assets/` 存作答图，`explanation_assets/` 存解析图。多张作答图可从 `meta_data.img_urls` 读取。
- `raw_sources/` 存题目实际引用的原件。物理 PDF 和 DOCX 同在 `raw_sources/physics_originals/`。
- 图片和原件均使用相对于本目录的路径。PDF 页码从文件第 1 页开始计数。
- `manifest.json` 记录题量和交付文件的 SHA-256。
