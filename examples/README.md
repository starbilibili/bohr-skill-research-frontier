# 合成街道降热案例

从提交包根目录运行，使用 Python 3.9+ 标准库。

```sh
python3 -B examples/verify.py
```

脚本新建临时目录并打印位置，执行五步流程，保留 work 与 output 便于查看。
成功时打印 7/7 gates passed、Verified 与一行摘要（状态、纳入数、峰值对比、核验表与简报预算）。
加 --keep-out <目录> 可把验证过的全部交付产物复制到指定目录；失败时以非零码退出。

- minimal_case/ 提供合成任务、契约、九份多格式材料和一条内嵌记录，共十条可筛记录。
- minimal_case_replay.json 单独保存示范用的 payload 与 answer，分别写入工作目录的 analysis_payload.json 与 answer.md。
- sample_outputs/expected_result_example.json 只含预期输出和标注 Illustrative synthetic example only 的 _example_notice。验证时去掉标注，逐字段比较实际 result.json。
- sample_outputs/expected_report_excerpt.md 与 expected_brief_excerpt.md 是回放产物的真实节选橱窗，便于快速预览报告核验表与最终简报。

可检查 work/corpus_summary.md、work/verified_claims_snippet.md、output/report.md 及三张 CSV。
对照 S03 的错误标签和原文，复算 2017 年预印本峰值与 2020 年卷期峰值。
正式案例要依据当前原文重新筛选、判读和写作。示例数据与结论均为合成。
