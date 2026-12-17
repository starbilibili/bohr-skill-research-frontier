# 研究前沿与趋势分析 Skill v2.0

将给定文献材料转为带年份敏感性、主题演化、代表性研究和有界空白的可复核综述。入口为 [SKILL.md](SKILL.md)，示例为 [examples/README.md](examples/README.md)。

## 3 步换成你自己的文献输入

1. 把你的材料树、task.md 与含 output_contract 的 case.json 放进输入目录（只读）。
2. 运行 `python3 -B scripts/corpus_digest.py --input-dir <输入> --work-dir <工作> --output-dir <输出> --emit-skeleton`，
   把生成的 analysis_payload_skeleton.json 复制为 analysis_payload.json，按 _skeleton_guide 用原文证据逐项填全空字段。
3. 依次运行 trend_metrics.py --json、evolution_audit.py --json、contract_compiler.py --scaffold-answer --append-missing-claims、
   consistency_auditor.py --json；退出 0 后读 final_reply_brief.md。60 秒验证安装用 `python3 -B examples/verify.py` 与
   `python3 -B scripts/self_check.py`（公开仓复核加 --strict-github）。

## 安装和输入

Python 3.9+，文本工作流只使用标准库。把本目录完整安装到 /skills/weekly-skill，或用 SKILL.md 的 $S 变量从任意目录绝对引用。按需读取 /input/case.json、/input/task.md 和材料树。输入只读，运行中间文件默认写入 /app/work，可交付产物默认写入 /app/output。所有命令支持 --work-dir。第 1、4、5 步支持 --output-dir，第 1 步支持 --input-dir 与 --emit-skeleton。

| 输入类型 | 行为 |
|---|---|
| TXT、MD、HTML | 保留段落定位，HTML 忽略脚本和样式内容 |
| JSON、JSONL、CSV、TSV | 支持常见记录数组或记录行，保留定位与解析警告 |
| BIB、RIS、XML、YAML | 支持常见文献导出。复杂 BibTeX、混合 XML 及嵌套 YAML 可能需人工核对原件 |
| PDF | 依次尝试 PyMuPDF、pdftotext（UTF-8 阅读顺序）、pypdf/PyPDF2、mutool、有限 OCR。OCR 需 pdftoppm 与 tesseract，最多前三页并标记待核验。提取命令限时 30 秒，OCR 每条命令限时 20 秒 |
| 内嵌记录和材料清单 | 按路径、显式源 ID 或记录标识匹配，内嵌原文定位到 case.json。清单标签仅用于对照 |

PDF 阅读器按环境选装，例如在兼容的 Python 环境用 `python3 -m pip install pymupdf` 安装 PyMuPDF，或使用系统的 Poppler 工具。空密码 /Encrypt 的 PDF 会自动尝试解锁。设置 TREND_STDLIB_ONLY=1 可禁用全部第三方与外部读取器（self_check.py --stdlib-only 即此模式）。

编码优先 UTF-8，支持带 BOM 的 UTF-16/32 与 GB18030，低可信或损坏编码留有警告。PDF 部分空页会列出。超过 32 MB 的单份文件、无法读取的来源和不支持的扩展名会明确标记。检测到文件缺失、字段无法判断或脚本失败时保留阶段性结果。

人工核读 PDF 后，可用第 1 步的 --pdf-excerpts /app/work/pdf_excerpts.json 补录确实读到的页内原文。该文件是一个数组，每项含输入根下的 path、原文件 sha256（见首次 digest）及 pages 数组。pages 的每项含从 1 开始的 page 和原文 text。有效摘录定位到原 PDF，保留 partial 状态提示独立复核覆盖。若无已核读原文则登记 unreadable。

## CLI

以下命令使用默认官方目录，每块自举路径变量，不依赖跨回合工作目录。第 1 步之后，由 Agent 基于骨架编辑 analysis_payload.json。运行趋势与演化脚本后，按报告模板起草 answer.md（或用 --scaffold-answer 生成初稿）。每次改动 payload 后重跑第 2 至第 5 步。第 2 至第 5 步可用 --payload 指定同一文件；第 2、3、5 步支持 --json 结构化诊断。

```sh
S="${SKILL_DIR:-/skills/weekly-skill}"; [ -d "$S/scripts" ] || S="$(pwd)"
I="${INPUT_DIR:-/input}"; W="${WORK_DIR:-/app/work}"; O="${OUTPUT_DIR:-/app/output}"
python3 -B "$S/scripts/corpus_digest.py" --input-dir "$I" --work-dir "$W" --output-dir "$O" --emit-skeleton
python3 -B "$S/scripts/trend_metrics.py" --work-dir "$W" --json
python3 -B "$S/scripts/evolution_audit.py" --work-dir "$W" --json
python3 -B "$S/scripts/contract_compiler.py" --work-dir "$W" --output-dir "$O" --answer-file "$W/answer.md" --scaffold-answer --append-missing-claims
python3 -B "$S/scripts/consistency_auditor.py" --work-dir "$W" --output-dir "$O" --json
```

## 产物与限制

| 目录 | 产物 |
|---|---|
| 工作目录 | corpus_summary.md、corpus_digest.json、analysis_payload_skeleton.json、verified_claims_snippet.md、trend_metrics.json、evolution_audit.json、compiled_candidate.json、consistency_audit.json、partial_diagnostics.json（封闭契约降级时） |
| 交付目录 | result.json、report.md、evidence_matrix.csv、annual_distribution.csv、annual_distribution.md、stage_topic_matrix.csv、final_reply_brief.md |

第一步清点后，用 `python3 -B scripts/inspect_corpus.py --summary --max-chars 3500` 分页读摘要，用 --conflicts 读争议段落，也可按 --record、--source、--search 筛选；stdout 恒不超过 --max-chars。第 4 步可加 --append-missing-claims 在已有草稿末尾补入缺标记的核验行。

第一步写入 partial JSON 并生成分字段留空的安全骨架。编译时保存完整待审内容，审计失败退出码 2，保留 partial 和具体门禁原因。门禁全部通过也可能发布可复核的 partial，例如材料不全。若有严格嵌套契约，用 contract_values 提供官方字段的有证据值；additionalProperties 为 false 时降级结果只写契约允许键，全量诊断另存 partial_diagnostics.json。结果顶层与常用总览对象内的 included_n、source_count、record_count、dated_n_by_basis 和 missing_n_by_basis 按全案统计核对。子群应在单独结构中标注分母。支持常用 JSON Schema 类型、对象、数组、条件、组合与本地引用（外层 $defs 随包装契约透传），纯文本契约和未支持的关键词列入 advisory_issues，需按原任务人工核对。阻断项、关键材料缺失与无法判定的年份需保留 partial。残留 TODO/TBD/placeholder/待填 文本一律拦截，不会签发 complete。

有显式 required 时只补必填项。封闭契约下以正式字段交付，额外证据保留在报告与 CSV。待审或失败时优先披露 status、uncertainty、change_log，可能超出正式契约。自定义 evidence_matrix 须覆盖每个 record_id 一次，标准 CSV 独立复算。

[方法判据](resources/method_rubric.md)给出分母、窗口、证据分级与限制。[中间结构](schemas/analysis_payload.schema.json)说明字段格式。[报告模板](resources/report_template.md)提供可验证的 claim 格式。公开仓库见 GITHUB_URL.txt。软件为 [MIT](LICENSE) 许可。
