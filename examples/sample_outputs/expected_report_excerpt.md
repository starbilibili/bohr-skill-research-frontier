<!-- Illustrative synthetic example only. Excerpted from the minimal_case replay report.md; not an official score. -->

## 复算与回链

输入 synthetic-street-shade-v1。已登记 9 个来源、10 条记录、纳入 9 条记录。

### 四口径峰值

| 口径 | 有年份 | 缺年 | 峰值年（含并列） | 峰值数 |
|---|---:|---:|---|---:|
| canonical | 9 | 0 | 2020 | 3 |
| preprint | 8 | 1 | 2017 | 3 |
| online_first | 8 | 1 | 2018, 2019, 2021 | 2 |
| print_issue | 9 | 0 | 2020 | 3 |

### 匹配子集时滞（后者减前者，年）

| 口径对 | 匹配数 | 匹配峰值年 | 跨年数 | 负时滞数 | 中位时滞 |
|---|---:|---|---:|---:|---:|
| preprint → print_issue | 8 | 2017 → 2020 | 8 | 0 | 2.5 |
| canonical → online_first | 8 | 2020 → 2018, 2019, 2021 | 8 | 8 | -1.0 |

### 元数据错标对照

| 记录 | 字段 | 标签值 | 原文值与锚点 |
|---|---|---|---|
| S03-R01 | canonical | 2015 | 2020 [S03:P07] |
| S03-R01 | category | laboratory assay | field comparison [S03:P04] |
| S03-R01 | domain | fisheries | urban microclimate [S03:P03] |

### 代表作四维评分

| ID | 阶段 | 记录 | 入选 | 长尾首创 | method | evidence | stage_fit | influence |
|---|---|---|---|---|---|---|---|---|
| R01 | methods | S01-R01 | 是 | 是 | 2 | 1 | 2 | 2 |
| R02 | validation | S06-R01 | 是 | 否 | 2 | 1 | 2 | 0 |

### 空白排除反例

| ID | 类型 | 审计 | 观察数 | 排除反例（判据与锚点） |
|---|---|---|---|---|
| G01 | recurring_question | verified_structure | 2 | 真实行人样本 [S09:P08] |
| G02 | method_failure | verified_structure | 2 | 独立外场验证 [S07:P02] |
| G03 | unresolved_conflict | verified_structure | 2 | 匹配湿度与风 [S04:P06] |
| G04 | coverage_boundary | verified_structure | 2 | 行人暴露尺度 [S08:P02] |

完整时间信号 LOO 表、阶段×主题矩阵与来源定位见回放生成的 report.md 全文。
