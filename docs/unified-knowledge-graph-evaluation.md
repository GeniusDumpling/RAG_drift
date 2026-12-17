# 多图谱统一层融合评测与全量融合准入方案

本文是评测设计，尚未执行三来源基线实验。建议先用 DJI Air 2S 的视频、手册和论坛主题验证融合质量，确认误合并、漏合并、证据保留和下游检索收益，再分批扩大规模。

## 1. 现有验证与待验证问题

[统一图谱设计文档](unified-knowledge-graph.md) 记录了一个视频和两本手册共 13 个代表页的历史实验。当前工作区缺少对应的原始报告，以下数据未独立复现。

| 来源 | 有效实体 | 来源内去重后事实 | 证据 |
|---|---:|---:|---:|
| DJI Air 2S 视频 | 56 | 30 | 31 |
| DJI Air 2S 手册 | 33 | 102 | 103 |
| Parrot ANAFI Ai 手册 | 25 | 75 | 76 |
| 各来源合计 | 114 | 207 | 210 |
| 融合后 | 112 | 207 | 210 |

视频和手册共享 DJI Air 2S、DJI Fly 两个实体。手册内部已去重两条事实，跨来源事实数没有进一步减少。尚不清楚人工确认应当共享的实体和事实有多少，因此不能从节点减少量推断召回率。该实验也未覆盖论坛。

| 当前实现 | 待验证问题 |
|---|---|
| [统一写入](../backend/app/services/knowledge_graph/storage.py) 按实体 ID 复用节点 | 不同来源的别名、局部身份和机型作用域是否产生漏合并或误合并 |
| [事实身份](../backend/app/services/knowledge_graph/schema.py) 对证据之外的字段计算哈希 | 谓词、单位、条件及自然语言差异如何影响去重 |
| [论坛适配器](../backend/app/services/forum_graph/projection.py) 将摘要写入 details.summary | 语义相同的论坛事实是否因摘要不同而分离 |
| [统一查询](../backend/app/services/knowledge_graph/queries.py) 使用文本包含匹配并按事实 ID 分页 | 融合能否在相同检索预算下提升正确知识和证据的召回率 |

[已有测试](../backend/tests/test_knowledge_graph.py) 在方案编写时有 7 项通过、11 项跳过。跳过项依赖专用 Neo4j 测试实例。测试夹具会清空测试库，只能使用专用隔离实例。可复用 [verify_graph.py](../tools/knowledge-graph/verify_graph.py) 核对有效版本、HTTP 分页结果、图片和证据，并生成复核表。

## 2. 实验流程与样本选择

```mermaid
flowchart TD
    A[冻结三来源已审核抽取结果] --> B[独立候选生成与人工标注]
    A --> C[隔离实例运行当前融合层]
    B --> D[对照金标准评测]
    C --> D
    D --> E[实体、事实、冲突、证据和图结构检查]
    E --> F[下游检索对照实验]
    F --> G{达到准入标准且样本充分}
    G -->|是| H[扩大数据规模并重复评测]
    G -->|否| I[定位错误、补样或修复]
    I --> C
```

先确认三类来源的真实覆盖范围。以下数量为建议配额，缺少数据时记录缺口并选择覆盖充分的替代机型。

| 机型 | 视频 | 手册 | 论坛主题 | 主要目的 |
|---|---:|---:|---:|---|
| DJI Air 2S | 5 | 1 | 20 | 首轮三来源验证 |
| DJI Mini 3 Pro | 5 | 1 | 20 | 部件和功能 |
| DJI Mini 4 Pro | 5 | 1 | 20 | 相似机型隔离 |
| DJI Mavic 3 | 5 | 1 | 20 | 系列产品与具体型号 |
| Parrot ANAFI Ai | 5 | 1 | 20 | 跨品牌隔离 |
| 合计 | 25 | 5 | 100 | 多机型评测 |

1. 冻结已审核的原始抽取结果，记录来源 ID、原生构建 ID、输入哈希、代码版本、适配器版本、配置和抽样种子。保留原图谱，在独立实例中发布。
2. 在融合前为每条实体记录和事实记录分配独立引用，例如来源 ID、构建 ID、记录类型和序号的组合。保存原始记录到共享节点的映射，避免合并后丢失评测单位。
3. 分别覆盖视频与文档、视频与论坛、文档与论坛，以及三方共同出现的知识。单独报告来源内去重。
4. 首轮对小范围主题尽量穷举标注。扩大规模后结合名称、别名、上下文、型号、语义相似度生成候选，另从候选之外随机抽样检查遗漏。记录各层抽样概率，分层过采样时加权估计总体指标。
5. 标注者先看原始证据，隐藏系统合并结果。两人独立复核困难样本并裁决分歧。按来源或机型隔离开发集与留出验收集，冻结金标准版本。

### 标注场景

| 样本 | 预期处理 |
|---|---|
| DJI Fly 与 DJI FLY | 身份一致时合并 |
| Air 2S 与 DJI Air 2S、中英文部件名 | 上下文确认同一身份后合并 |
| Mini 3 与 Mini 3 Pro、不同机型同名电池 | 区分型号，部件须有共享身份依据 |
| 视频局部的“电池”与手册专用电池 | 证据不足时保留局部作用域 |
| 31 分钟与 31 min、5000 m 与 5 km | 指标、条件一致且换算等价时合并 |
| 标称续航、常温实测、低温实测 | 保留测量条件和不同事实 |
| 同版本同条件下支持与不支持某功能 | 分离并标记潜在冲突 |

示例参数仅用于构造用例。身份标注同时记录现实对象是否相同、当前证据是否允许自动合并，单列作用域限制导致的潜在漏合并。

## 3. 实体对齐评测

金标准使用 same、different、uncertain 三类标签。未确定样本单独报告数量和占比，不计入确定性得分。示例记录如下。

```json
{"pair_id":"E001","left":"video:v1/b1/entity/3","right":"document:d1/b2/entity/8","expected":"same","reason":"两处上下文均明确指向 DJI Air 2S"}
```

对于同一对输入记录，以最终是否指向同一 KGEntity 为预测结果。TP 为正确合并，FP 为错误合并，FN 为遗漏合并，TN 为正确分离。

- Precision = TP / (TP + FP)，衡量已合并记录对的正确比例。
- Recall = TP / (TP + FN)，衡量应合并记录对的覆盖比例。
- F1 = 2TP / (2TP + FP + FN)。分母为零时报告不可计算及原因。
- 示例中应合并 200 对，实际合并 160 对，其中 155 对正确，则 Precision 为 96.88%，Recall 为 77.50%，F1 为 86.11%。这些数字仅作演示。

对完整标注的实体簇计算 Pairwise F1 和 B³ Precision、Recall、F1。B³ 对每条记录求预测簇与金标准簇交集的大小，分别除以预测簇和金标准簇大小，再对记录取平均。另列最大错误实体簇、跨机型误合并数量及被错误连接的事实，检查传递性污染。

## 4. 事实融合与冲突评测

| 标签 | 预期行为 |
|---|---|
| equivalent | 同一断言，复用事实并保留所有证据 |
| complementary | 互补信息分别保留并关联 |
| conflicting | 矛盾断言分别保留，检查冲突标记 |
| different | 不同事实分离 |
| uncertain | 待复核，单独统计 |

以 equivalent 为应合并正例，按最终 KGFact ID 是否一致计算事实 Precision、Recall、F1。统计残余重复率 FN / (TP + FN)、错误合并占比 FP / (TP + FP)，以及有效事实中由至少两种来源支持的比例。

执行两轮对照。第一轮使用系统实体映射，第二轮固定人工确认的实体映射后重算事实身份。比较两轮差异，逐条归因到实体、谓词、单位、条件、断言或 details 字段。保留完整输入证据，避免通过删去关键条件提高去重率。

对人工确认的冲突对统计双方事实及证据均存在的比例。分别统计条件保留率、否定事实保留率，以及主动冲突识别的 Precision 和 Recall。若未实现冲突标记，报告能力缺失，不能把两条事实并存计为识别成功。

## 5. 证据、版本与图结构检查

从冻结输入独立生成证据清单，逐条比对来源、原文、页码或时间戳、帖子位置、图片哈希、审核信息和对应事实。按多重集合核对，检查证据丢失、重复及错挂。所有查询只统计未撤回来源的有效构建。

在隔离实例中依次验证重复发布、更新版本、撤回单一来源、恢复来源、模拟发布失败和重启。检查旧版本不可见、其他来源证据仍在、恢复后事实一致、写入失败后原生与共享有效指针均未改变。

统计实体和事实数、跨来源共享数、孤立实体比例、弱连通分量数、最大分量占比及跨来源路径数。连通性计算使用有效实体作为顶点、实体间事实作为边，排除来源、构建和证据管理节点。固定路径长度上限和方向规则。节点减少或连通性提高均不能单独证明融合正确。

### 跨来源共享实体

```cypher
MATCH (s:KGSource)-[:KG_HAS_BUILD]->(b:KGBuild)-[:KG_HAS_ENTITY]->(e:KGEntity)
WHERE s.active_build_id = b.id AND NOT s.withdrawn
WITH e, collect(DISTINCT s.source_type) AS types, collect(DISTINCT s.id) AS sources
WHERE size(types) > 1
RETURN e.id AS id, e.name AS entity, e.entity_type AS entity_type,
       e.scope AS scope, types, size(sources) AS source_count
ORDER BY source_count DESC
```

### 跨来源共享事实

```cypher
MATCH (s:KGSource)-[:KG_HAS_BUILD]->(b:KGBuild)
      -[:KG_HAS_EVIDENCE]->(ev:KGEvidence)-[:KG_SUPPORTS]->(f:KGFact)
WHERE s.active_build_id = b.id AND NOT s.withdrawn
WITH f, collect(DISTINCT s.source_type) AS types, count(DISTINCT ev) AS evidence_count
WHERE size(types) > 1
RETURN f.id AS fact_id, f.predicate AS predicate, types, evidence_count
ORDER BY evidence_count DESC
```

### 同名异 ID 候选

```cypher
MATCH (s:KGSource)-[:KG_HAS_BUILD]->(b:KGBuild)-[:KG_HAS_ENTITY]->(e:KGEntity)
WHERE s.active_build_id = b.id AND NOT s.withdrawn
WITH e.normalized_name AS name, collect(DISTINCT e.id) AS ids,
     collect(DISTINCT e.scope) AS scopes, collect(DISTINCT s.source_type) AS types
WHERE size(ids) > 1 AND size(types) > 1
RETURN name, ids, scopes, types, size(ids) AS duplicate_candidates
ORDER BY duplicate_candidates DESC
```

候选需人工复核作用域。此查询无法发现不同名称的同一对象。

## 6. 下游 RAG 对照实验

[现有问答检索入口](../backend/app/services/graph_retrieval.py) 调用视频图谱。先建立离线评测，避免把线上问答表现当作统一层结果。

| 组别 | 检索方式 | 目的 |
|---|---|---|
| A | 单一来源检索 | 建立单来源基线 |
| B | 三个来源独立检索后合并候选 | 量化扩大语料覆盖的收益 |
| C | 当前统一图谱 | 与 B 比较，量化融合增益 |
| D | 人工对齐实体和事实的图谱 | 估计可优化空间 |

B、C、D 使用相同输入快照、问题、候选总预算、排序策略、返回数量和上下文长度。用独立金标准知识点和原始证据引用判分，避免不同组的节点 ID 差异影响结果。生成答案时固定模型、提示词和参数。

建议准备 100～200 个问题，单来源参数占 20%，跨来源互补占 25%，故障诊断占 20%，多跳关联占 15%，相似机型区分占 10%，冲突判断占 10%。例如询问官方续航与用户实测的差异及适用条件。每题标注关键知识、必要证据、必需来源和禁止混入的型号或事实。

报告 Recall@5、Recall@10、Precision@K、MRR、nDCG@10、证据召回率、所需来源覆盖率、答案正确率、证据忠实度和 P95 延迟。按问题类型报告 C 减 B 的配对差值与置信区间。

## 7. 全量融合准入标准

以下为首版建议值。使用开发集校准并在留出集评测前冻结。不得根据留出集结果反复下调阈值。

| 指标 | 建议标准 |
|---|---:|
| 实体 Precision / Recall / F1 | ≥ 98% / 90% / 94% |
| 事实 Precision / Recall / F1 | ≥ 98% / 85% / 91% |
| 关键机型误合并、冲突事实误合并 | 各 0 起 |
| 原始证据保留率、可追溯率、内容一致率、有效事实证据覆盖率 | 各 100% |
| 悬空关系、无效版本泄漏、撤回来源残留可见证据 | 各 0 条 |
| 版本一致性、重复发布幂等性 | 各 100% |
| 跨来源问题 Recall@10，C 相对 B | 提高至少 5 个百分点 |
| 单来源问题 Recall@10，C 相对 B | 下降不超过 1 个百分点 |

分别报告整体和三组来源对的样本量、混淆矩阵及 95% 置信区间。独立随机抽样且零错误时，至少 149 个合并样本才能使准确率的单侧 95% 精确置信下限达到 98%。同一实体簇内的记录对存在相关性，需按实体簇或来源分组重采样，不能直接套用独立样本结论。

评测结论分为通过、未通过、证据不足。严重误合并、证据丢失或版本污染直接阻止扩量。样本不足或区间过宽时先补样。未通过时保存失败用例、修复并重跑回归测试。

## 8. 建议实现与交付物

以下目录及脚本为计划新增内容。

```text
backend/app/services/knowledge_graph/evaluation/
    dataset.py
    candidates.py
    gold.py
    entity_metrics.py
    fact_metrics.py
    conflict_metrics.py
    evidence_metrics.py
    graph_metrics.py
    retrieval_metrics.py
    report.py
tools/knowledge-graph/
    build_eval_dataset.py
    generate_review.py
    evaluate_fusion.py
    evaluate_retrieval.py
data/knowledge_graph_eval/
    snapshots/
    candidates/
    gold/
        entities.jsonl
        facts.jsonl
        conflicts.jsonl
        questions.jsonl
    reports/
        fusion_metrics.json
        fusion_review.html
        fusion_errors.jsonl
```

每次报告记录输入和金标准版本、融合前后统计、分来源指标、正确合并与误合并案例、漏合并、冲突、证据定位、版本回归结果、与前一版本的差异及准入结论。错误记录应能回到原始记录和共享节点。

## 9. 分批实施路线

| 阶段 | 范围 | 验证重点 |
|---|---|---|
| 1 | DJI Air 2S 三来源 | 形成首份基线，检查标注与评测流程 |
| 2 | 3～5 个机型 | 验证近似型号、跨品牌和作用域隔离 |
| 3 | 约 5%～10% 数据 | 验证质量稳定性和性能 |
| 4 | 约 30% 数据 | 验证增量发布、撤回、回滚和资源占用 |
| 5 | 全量独立实例 | 重跑验收，保留原图谱及回退路径 |

每阶段冻结输入并复核新增误差。首轮优先回答应合并多少、正确合并多少、遗漏多少、是否损失或错挂证据，以及统一检索相比独立检索是否有收益。根据错误分布决定是否引入别名映射、实体消歧、谓词规范化、单位换算或语义事实对齐。
