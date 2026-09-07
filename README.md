# Educational LLM Benchmark 文档提交说明

本仓库的 `project-management/documents` 分支用于本组课程项目的文献调研、汇报材料和阶段性记录。所有成员请在该分支提交自己的文档，负责人负责汇总、检查和整合。

## 本周任务

本周先完成四篇 Benchmark 论文的基础调研：

- MMLU：通用多学科 Benchmark 的基本范式
- C-EVAL：中文综合能力评测
- E-EVAL：中文 K-12 教育评测
- EduBench：学生端和教师端教育场景评测

每位成员需要提交：

1. 一份阅读卡，建议 500 至 800 字；
2. 1 至 2 页汇报 PPT 初稿或等价的页面文字稿；
3. 一条明确的局限或对本组项目的启发。

## 推荐目录

请按以下目录保存材料，避免多人编辑同一个文件：

```text
docs/
  <姓名>/
    <论文简称>-阅读卡.md
    <论文简称>-PPT要点.md
slides/
  <姓名>-PPT初稿.pptx
```

示例：`docs/张三/MMLU-阅读卡.md`。

不要上传论文 PDF、重复的数据集副本或无来源的截图。PPT 中使用的图表请在页面备注或文末注明论文名称、作者和年份。

## 阅读卡模板

每篇论文请回答以下问题：

1. 论文为什么提出这个 Benchmark？
2. 它具体测量模型的什么能力？
3. 一条数据包含哪些输入、答案、标注或上下文？
4. 数据来自哪里，如何保证正确性？
5. 使用什么指标和评测流程？
6. 论文得到的关键发现是什么？
7. 它还遗漏了什么？对本组项目有什么启发？

## 提交流程

首次提交前，请同步并切换到本分支：

```bash
git pull origin project-management/documents
git switch project-management/documents
```

完成自己的材料后：

```bash
git add docs/<姓名>/ slides/<姓名>-PPT初稿.pptx
git commit -m "docs: 添加 <姓名> 的文献调研材料"
git push origin project-management/documents
```

每次提交前先执行 `git pull origin project-management/documents`。如发生冲突，不要直接覆盖他人的文件；保留冲突信息并联系负责人处理。

## 本周汇报产出

最终汇报建议控制在 10 页左右：

1. 标题、调研范围与问题
2. Benchmark 的构成
3. MMLU
4. C-EVAL
5. E-EVAL
6. EduBench 的教育场景
7. EduBench 的教学能力视角
8. 四个 Benchmark 横向对比
9. 现有工作的共同缺口
10. 候选项目方向

本周的关键结论不是模型排名，而是明确：已有 Benchmark 测了什么、尚未测什么，以及本组可以补充的教育能力评测。
