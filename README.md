# 研究前沿与趋势分析 Skill v1.1

将给定文献材料转为带年份敏感性、主题演化、代表性研究和有界空白的可复核综述。入口为 [SKILL.md](SKILL.md)，示例为 [examples/README.md](examples/README.md)。

## 安装和输入

Python 3.9+，文本工作流只使用标准库。把本目录完整安装到 /skills/weekly-skill，或从 SKILL.md 所在目录使用相对路径。按需读取 /input/case.json、/input/task.md 和材料树。输入只读，运行中间文件默认写入 /app/work，可交付产物默认写入 /app/output。所有命令支持 --work-dir。第 1、4、5 步支持 --output-dir，第 1 步支持 --input-dir。

| 输入类型 | 行为 |
|---|---|
| TXT、MD、HTML | 保留段落定位，HTML 忽略脚本和样式内容 |
| JSON、JSONL、CSV、TSV | 支持常见记录数组或记录行，保留定位与解析警告 |
| BIB、RIS、XML、YAML | 支持常见文献导出。复杂 BibTeX、混合 XML 及嵌套 YAML 可能需人工核对原件 |
| PDF | 依次尝试 PyMuPDF、pdftotext（UTF-8 阅读顺序）、pypdf/PyPDF2、mutool、有限 OCR。OCR 需 pdftoppm 与 tesseract，最多前三页并标记待核验。提取命令限时 30 秒，OCR 每条命令限时 20 秒 |
| 内嵌记录和材料清单 | 按路径、显式源 ID 或记录标识匹配，内嵌原文定位到 case.json。清单标签仅用于对照 |

PDF 阅读器按环境选装，例如在兼容的 Python 环境用 `python3 -m pip install pymupdf` 安装 PyMuPDF，或使用系统的 Poppler 工具。

编码优先 UTF-8，支持带 BOM 的 UTF-16/32 与 GB18030，低可信或损坏编码留有警告。PDF 部分空页会列出。超过 32 MB 的单份文件、无法读取的来源和不支持的扩展名会明确标记。检测到文件缺失、字段无法判断或脚本失败时保留阶段性结果。

人工核读 PDF 后，可用第 1 步的 --pdf-excerpts /app/work/pdf_excerpts.json 补录确实读到的页内原文。该文件是一个数组，每项含输入根下的 path、原文件 sha256（见首次 digest）及 pages 数组。pages 的每项含从 1 开始的 page 和原文 text。有效摘录定位到原 PDF，保留 partial 状态提示独立复核覆盖。若无已核读原文则登记 unreadable。

## CLI

以下命令使用默认官方目录。第 1 步之后，由 Agent 根据原始材料创建 analysis_payload.json。运行趋势与演化脚本后，按报告模板起草 answer.md。每次改动 payload 后重跑第 2 至第 5 步。第 2 至第 5 步可用 --payload 指定同一文件。

```sh
cd /skills/weekly-skill
python3 -B scripts/corpus_digest.py
python3 -B scripts/trend_metrics.py
python3 -B scripts/evolution_audit.py
python3 -B scripts/contract_compiler.py --answer-file /app/work/answer.md
python3 -B scripts/consistency_auditor.py
```

## 产物与限制

| 目录 | 产物 |
|---|---|
| 工作目录 | corpus_summary.md、corpus_digest.json、verified_claims_snippet.md、trend_metrics.json、evolution_audit.json、compiled_candidate.json、consistency_audit.json |
| 交付目录 | result.json、report.md、evidence_matrix.csv、annual_distribution.csv、annual_distribution.md、stage_topic_matrix.csv、final_reply_brief.md |

第一步清点后，用 `python3 -B scripts/inspect_corpus.py --conflicts` 读争议段落，也可按 --record、--source、--search 筛选。第 4 步可加 --append-missing-claims 在已有草稿末尾补入缺标记的核验行。

第一步写入 partial JSON。编译时保存完整待审内容，审计失败退出码 2，保留 partial 和具体门禁原因。门禁全部通过也可能发布可复核的 partial，例如材料不全。若有严格嵌套契约，用 contract_values 提供官方字段的有证据值。结果顶层与常用总览对象内的 included_n、source_count、record_count、dated_n_by_basis 和 missing_n_by_basis 按全案统计核对。子群应在单独结构中标注分母。支持常用 JSON Schema 类型、对象、数组、条件、组合与本地引用，纯文本契约和未支持的关键词列入 advisory_issues，需按原任务人工核对。阻断项、关键材料缺失与无法判定的年份需保留 partial。

有显式 required 时只补必填项。封闭契约下以正式字段交付，额外证据保留在报告与 CSV。待审或失败时优先披露 status、uncertainty、change_log，可能超出正式契约。自定义 evidence_matrix 须覆盖每个 record_id 一次，标准 CSV 独立复算。

[方法判据](resources/method_rubric.md)给出分母、窗口、证据分级与限制。[中间结构](schemas/analysis_payload.schema.json)说明字段格式。[报告模板](resources/report_template.md)提供可验证的 claim 格式。软件为 [MIT](LICENSE) 许可。
