---
name: research-trend-evidence
description: 面向给定科研任务与文献材料，执行年度趋势、主题演化、阶段代表作和有证据边界的研究空白分析，生成可复算的证据矩阵、报告与契约结果。
---

# 研究前沿与趋势分析

适用于有材料或明确检索范围的综述、系统筛选、趋势分析与选题评估。
仅提取单篇字段时按原任务处理。封闭语料不能证明全球首创、因果或检索完整性。
正式运行以实际案例、任务和原文为准。合成示例只用于验证安装。
预算为 64 次模型请求、900 秒、每次最多 16384 tokens。先保存有依据的结果，再补齐细节。
使用 Python 3.9+ 和标准库。可选 PDF 工具及安装说明见 [README](README.md)。
从 /skills/weekly-skill 或当前 SKILL.md 所在目录运行命令。输入只读。
工作文件写到 /app/work，交付文件写到 /app/output。每个案例使用独立目录。

## 1. 核对任务、清点材料、逐条筛选

读 /input/case.json、/input/task.md 及原始材料。明确对象、时间、比较单位、结局和约束。
找出原始 output_contract，核对字段、必填项、类型、枚举、文件与预览要求。
分开记录实际执行的检索、对给定语料的筛查、拟议检索及尚未完成的验证。

```sh
cd /skills/weekly-skill
python3 -B scripts/corpus_digest.py
cat /app/work/corpus_summary.md
python3 -B scripts/inspect_corpus.py --conflicts
```

第 1 步先写 partial 的 result.json，保留 case_id。摘要按记录列出年份、原文入口和问题。
corpus_digest.json 保留全量 anchors、records、sources、contract 和 metadata_vs_text_conflicts。
锚点如 [S01:P02]，定位由 path、locator、origin 给出。一个来源可含多条记录。
按需组合以下过滤条件。替换成实际记录、来源和检索词，使用 --offset 与 --limit 分页。

```sh
python3 -B scripts/inspect_corpus.py --record S01-R01
python3 -B scripts/inspect_corpus.py --source S01 --search "Published online" --limit 5
```

核读原文和参考文献边界。核对 DOI、题名、作者、对象和版本，防止把文内引文当成本篇。
标签与原文冲突时列出两者、原文位置、判定依据和影响。清单标签不能单独证明事实。
按 [中间结构](schemas/analysis_payload.schema.json) 写 /app/work/analysis_payload.json。
先填 status、research_question、scope、screening、uncertainty。status 取 partial 或 complete。
scope 填 where、when、limits 及数组 queries、inclusion、exclusion，给真实执行范围和检索式。
逐条填 record_id、decision、reason、anchors。重复项指向已纳入的 duplicate_of，解释版本关系。
evidence_extractions 按记录写 fields，各字段给 value、anchor、quote，缺项写入 limitations。
保留对象、方法、尺度、单位、样本、结果方向及比较限制。不可比的效应分开报告。

### 关键字段速查

| 字段 | 可用值 |
|---|---|
| screening[].decision | include、exclude、duplicate、unreadable、uncertain |
| trend_claims[].type | annual_count、peak_shift、temporal_signal |
| evolution_claims[].type | drift、polysemy、continuity、emergence、decline、merge、split |
| gaps[].status | supported、candidate、undetermined |

## 2. 复算年份与时滞

```sh
python3 -B scripts/trend_metrics.py
```

核查 trend_metrics.json 的 screening_issues、year_issues、record_years 和各口径分母。
basis 取 canonical、preprint、online_first、print_issue。先用任务指定的原文日期。
主口径缺省用明确出版年，其次依次取卷期、在线、预印本。未知年份单列。
需要裁决时在 year_resolutions 填 record_id、basis、year、anchor、含年份的 quote、reason。
覆盖截断用 incomplete_years 和 incomplete_years_reason 标明。变化窗口跳过不完整年份。
比较各口径有日期记录的峰值集合，再查匹配子集峰值、跨年比例、中位时滞和负时滞。
主口径有效 N<20 看相邻两年窗与删一敏感性，N≥20 看三年移动均值差与描述性 z 值。
单年尖峰和候选拐点分开讨论。解释覆盖变化、右截尾与窗口不足，详见 [判据](resources/method_rubric.md)。
有日期时至少写一条 trend_claims。每条给唯一 id、claim、anchors 和 type。
annual_count 填 basis、year、count。peak_shift 填 from_basis、to_basis、from_years、to_years，引用两侧峰值。
temporal_signal 填 year、direction、classification，逐项匹配 temporal_signals.signals。

## 3. 审查主题演化、代表作和研究空白

stages 给 id、label、start_year、end_year、reason，窗口不重叠且覆盖有年份的纳入记录。
topics 给 id、label、definition。topic_assignments 给 record_id、topic_id、anchors、reason。
按阶段纳入数算份额，多标签合计可超过 100%。未定年归 undated，无法归类按记录写 topic_omissions。
每项演化给 id、type、claim、mechanism、boundary、comparison_axis 和至少两条 observations。
每条观察给 anchor、quote、term、concept、context。跨阶段观察按时间排，核对定义与测量口径。
drift 要求异词同义，polysemy 要求同词异义且上下文不同。查 [术语规则](resources/terminology_drift_patterns.json)。
比较轴选 operational_definition、method、object、outcome、scale 或 mechanism。
出现、衰退、合并、分裂填 from_topics 与 to_topics，并逐项核对前后阶段的来源和份额。

representatives 按阶段比较候选，写 id、claim、record_id、stage_id、selected、selection_reason。
dimensions 含 method、evidence、stage_fit、influence。各给 score 整数 0–2、reason、anchors。
正分须有证据，影响力 2 分须有独立复用证据。未选写 nonselection_reason。
长尾首创用 long_tail_first 和 priority_evidence，填 scope、anchor、quote，方法须为 2 分。
无法选出代表作时按阶段写 representative_omissions。披露未覆盖的工作类型。

gaps 每项给 id、type、status、claim、scope、uncertainty、search、observations、exclusion_checks。
search 写 where、when、limits、queries、checked_record_ids、exclusion_rules。
观察填 anchor、quote、finding、role。排除检查填 anchor、quote、criterion、reason。
supported 要查遍纳入记录，给至少两项独立工作和有引句的排除检查。按下表核对角色。

| gaps[].type | observations[].role | 复查重点 |
|---|---|---|
| recurring_question | open_question | 重复提出的问题有无直接回答 |
| method_failure | failure 与 constraint | 方法失效的对象、场景和尺度 |
| unresolved_conflict | supports 与 contradicts | 匹配单位、端点及对照条件 |
| coverage_boundary | covered 与 out_of_scope | 实测边界和相近替代场景 |

失效和冲突须填 comparison_axis。证据不足时降为候选或未定，写清裁决还需什么。
整类无可靠结果时写 evolution_limitation、representative_limitation 或 gap_limitation。

```sh
python3 -B scripts/evolution_audit.py
```

按 evolution_audit.json 的 issues 修正条目。核对阶段主题矩阵、长尾优先权与反例。
verified_claims_snippet.md 提供通过结构核对的行。仍需独立判断证据是否支持语义与因果方向。

## 4. 编写报告并映射原契约

参照 [模板](resources/report_template.md) 写 /app/work/answer.md，保留以下四个二级标题。
「研究范围与筛选」「材料事实」「合理推断」「无法确定」。
在正文解释峰值、演化依据、代表作选择、冲突、排除证据及外推限制。关键事实回链原文。
情景提案列对照、资源、评价标准和失败条件。明确哪些实验或检索尚未执行。
每项趋势、演化、入选代表作和空白各占一行，含原句、全部对应锚点及如 <!-- claim:T01 --> 的标记。
id 全局唯一，只用英文字母、数字、下划线、短横线。可复制片段或用下列命令补缺行。
按原契约在 contract_values 提供特殊结构。自定义 evidence_matrix 每条记录保留唯一 record_id。
逐项复核 text_spec 与 advisory_issues。正式结果优先满足原契约，保持真实状态和案例标识。

```sh
python3 -B scripts/contract_compiler.py --append-missing-claims
```

编译时已交付完整待审 partial。补行会写回 answer.md，已有标记需人工核对。省略选项可保持原稿。
检查 report.md 中的四口径峰值、匹配时滞、阶段主题份额及来源定位。
如任务要求可编辑 Office、幻灯片或图示，同时保存真实渲染的 PDF 或 PNG 预览。

## 5. 审计并交付

```sh
python3 -B scripts/consistency_auditor.py
```

七项依次检查契约与身份、筛选与定位、年份复算、报告引证、演化与空白、产物一致性、状态与限制。
退出 0 即发布，证据不足仍可为 partial。退出 2 保留部分成果及失败原因，读 consistency_audit.json。
改原文摘录从第 1 步重跑，改 payload 从第 2 步重跑，只改答案从第 4 步重跑。
核读 /app/output/result.json、report.md、final_reply_brief.md 及三张 CSV 后，引用实际路径和未决项。

| 异常 | 处置 |
|---|---|
| 无材料或零纳入 | 给范围、排除理由、零分母和 partial，勿补造年度信号 |
| PDF 或编码失败 | 复核原件和页码。已核读摘录按 README 的 --pdf-excerpts 补录，有限 OCR 需披露 |
| 附件无文本或空页 | 检查是否影响结论，关键证据缺失主动标 partial |
| 年份歧义、同名异义、证据相反 | 保留竞争解释、证据位置和需补查条件 |
| 超量、权限不足、时间将尽 | 分批保存，明确未读范围、失败步骤、原因和影响 |
