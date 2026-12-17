# DJI Air 2S 实体对齐 V1 离线评测

V1 在冻结的 Publication 上生成独立 ID 映射，默认发布和检索路径保持不变。输入为 4 个视频和 1 本手册。统一层投影得到 392 条记录，376 个不同 ID，映射后为 374 个。两次评测使用相同的输入哈希和金标准。86 对中 3 对不确定，计分 83 对。

| 版本 | TP | FP | FN | TN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 基线 | 5 | 0 | 44 | 34 | 100% | 10.20% | 18.52% |
| V1 | 7 | 0 | 42 | 34 | 100% | 14.29% | 25.00% |

## 规则与实际变化

手册型号必须与视频标题首段、视频和手册中已有的全局产品身份一致。遇到其他带数字的全局产品或标题中的型号冲突信号时放弃继承。已知套装后缀不视为另一个机型，套装本身保持独立。该启发式仍可能漏掉未明确命名的多机型场景。

- E002 视频局部 DJI Air 2S 与全局名称一致，映射到已有全局产品。
- E006 局部 aircraft 与 E002 共用原文称呼，且在肯定的 contains 关系中充当主体，映射到同一产品。这两个新增命中来自同一个视频和同一目标身份。
- 带明确型号前缀的局部部件，仅在手册产品作用域内按完整名称和类型唯一匹配。左右、标记、设备归属等限定词保留。本轮无新增部件命中。

剩余 42 对漏合并包括 38 对视频局部与产品限定、2 对全局与产品限定、2 对均为全局。作用域组合仅描述现象。下一轮应独立测试跨语言名称、同义词和类型兼容性。规则开发使用了该样本，当前得分仅作开发集对照，需用其他机型留出集验证。未达到全量融合准入条件。

## 复现

在项目根目录运行，要求本地存在冻结数据和 gold/entities.jsonl。

```bash
PYTHONPATH=backend .venv/bin/python tools/knowledge-graph/evaluate_entities.py data/knowledge_graph_eval/air2s
PYTHONPATH=backend .venv/bin/python tools/knowledge-graph/evaluate_entities.py data/knowledge_graph_eval/air2s --v1
```

结果位于数据目录的 reports 子目录。entity-v1.json 的 mapping 按原始引用保留原 ID、目标 ID 和规则，pairs 保留原始实体及映射后的预测。未运行 LLM、修改数据库或重写事实。
