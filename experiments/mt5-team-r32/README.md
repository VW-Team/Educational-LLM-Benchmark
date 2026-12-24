# 王春妍 2.3—2.4 参数高效改进与双消融

## 内容
- 汇报材料：报告正文、最新页序PPT、完整讲稿、个人精讲及答辩问答。全组材料仅作为汇报上下文，不代表全部由本人完成。
- rerun_v2.py：完整rank32 LoRA；reslora_adapter.py、run_reslora_v2.py：ResLoRA迁移对照。
- run_attention_ablation.py：移除FFN；run_ffn_ablation.py：移除注意力。
- resume_ffn_to20.py：从第二组epoch12恢复优化器、权重及随机状态，取消早停续训至20轮。
- 各results目录：配置、逐轮开发评测、最佳检查点索引和最终状态。
- upstream：实际使用的基础处理、分词、约束解码、评分代码与运行资源。

## 已完成结果
同一1000题开发集，按总体最佳检查点：基础26.50%；完整LoRA第19轮28.80%；ResLoRA第8轮26.90%；去FFN第19轮27.70%；去注意力第7轮27.20%。完整与两组消融均完成20轮。ResLoRA原运行13轮。仅随机种子42、开发集选轮，不是独立测试成绩。两组消融也减少参数量，不能声称排除参数预算影响。46条填空固定复用基线输出，未训练解析或推理过程。

## 运行
保持目录位于仓库根目录experiments/mt5-team-r32。脚本使用根目录mT5微调数据/train.json与dev.json，按指纹核验；若分支中数据目录不同，请先按已有数据说明准备，不要替换数据后混用旧指标。
依赖PyTorch、transformers、sentencepiece、protobuf和CUDA；原服务器torch2.6.0+cu124。脚本保留Linux /dev/shm路径，需Linux GPU环境。预训练权重通过固定Git提交和SHA256校验下载。本目录不包含大权重、SSH凭据、远程启动器、环境文件。续训必须另行取得对应epoch12检查点，不能直接对空目录执行。原训练脚本拒绝覆盖已有运行目录。
所有结果以config.json、dev-e*.json、best-overall.json及status.json为准。总体最佳与宏平均最佳可能不同轮，不能拼接。
