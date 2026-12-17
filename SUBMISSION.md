## 好任务

研究者人工筛查跨格式文献常以小时计，且容易犯四类误判。
错把检索前排当趋势；错把标签年当发表年；漏掉低引首创；把「没查到」当空白。
同一批材料里，预印本与正式见刊的峰值可能相隔数年。
术语变化会掩盖相同方法，同一名称也可能指向不同测量对象。
本作品回答一个可复核的问题：给定材料边界内，哪些变化经得起年份口径、概念定义与反例检查？
每个关键判断都能回到具体记录、原文位置和统计分母。

## 好作品

**60 秒开箱**（Python 3.9+ 标准库，零第三方依赖），从包根目录运行。

```sh
python3 -B examples/verify.py
python3 -B scripts/self_check.py
```

预期首屏：`7/7 gates passed`、`Verified`，以及 self_check 的四行检查与指纹。

```text
[3/4] end-to-end pipeline (default): ok
core_sha256: 206a6c3e9c5512b0f7af945936a3b7962f32a7e0460e0494361383e8c398eac6
self_check: all checks passed
```

公开仓推送后可运行 `python3 -B scripts/self_check.py --strict-github` 复核双 HTTP 200。
五步流水线见 [SKILL.md](SKILL.md)：每块命令自举 $S/$I/$W/$O，适配 64 次请求 / 900 秒 / 4096 路由上限。
第 1 步自动生成留空骨架与枚举提示；--scaffold-answer 出四节初稿；--json 诊断给精确修复对象。
审计失败退出码 2，保留完整 partial 产物与门禁原因，按提示从对应步骤重跑；
最终答复读 final_reply_brief.md（≤1100 字符 / 约 400 tokens，直出峰值、时滞、错标、代表作与空白）。

**生态贡献**：MIT 许可，四大组件可独立复用——[中间 schema](schemas/analysis_payload.schema.json)、
契约编译器、[Sxx:Pyy] 锚点规范与三张可编辑 CSV。最小复用片段：

```sh
python3 -B scripts/corpus_digest.py --input-dir /input --work-dir /app/work --output-dir /app/output --emit-skeleton
python3 -B scripts/trend_metrics.py --work-dir /app/work --json
```

## 好效果

**声明：以下结果均为包内合成示例与离线自检脚本验证，仅说明方法边界与工程行为，不代表官方测试集得分或排名。**

| 对比项 | 人工/朴素脚本基线 | 本技能 |
|---|---|---|
| 四口径峰值 | 只数单一年份字段，掩盖 2017 预印本峰 | canonical/preprint/online_first/print_issue 并行复算 |
| 出版时滞 | 直接比较全量峰值 | 匹配子集中位时滞与跨年比例，显式标注峰值偏移 |
| 术语判读 | 凭印象合并同义词 | drift 与 polysemy 分别要求原文引句与比较轴 |
| 代表作 | 按引用量或检索排序 | 四维评分加长尾首创保护（long_tail_first） |
| 研究空白 | 没查到就宣布空白 | 四型排除式空白，须独立工作与反例引句 |
| 失败行为 | 静默失败或空结果 | 退出码 2 保留完整 partial 与精确门禁原因 |

Before/After 反例（包内可复现）：
- Before：把 S03 标签年 2015 直接写进结论 → 第 1 步检出其与原文 2020 冲突，
  复核后按原文年份计入，错标不进入年度表；After：7/7 门禁通过。
- Before：篡改 annual_distribution.csv 或引用伪锚点 [S99:P99] → 审计退出码 2 拒签，
  result.json 保留完整 partial 与失败门禁；After：修复重跑后通过。

自检覆盖发包红线、文档契约、端到端五步与核心指纹：默认与 --stdlib-only 两种模式位一致。
不可读材料、未定年或证据不足时诚实降级 partial，并在 uncertainty 与简报中披露缺失项。
方法判据与边界见 [resources/method_rubric.md](resources/method_rubric.md)；复用与反馈入口见 [README](README.md)。
