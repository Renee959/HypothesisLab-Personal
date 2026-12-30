# Agent 审查与架构评测

[查看三轮结果与局限](../web-workbench/EVALUATION.md) · [评测中心](https://hypothesislab-ruimin.sprysouffle9.chatgpt.site/#evaluation) · [原始实验记录](../benchmarks/results/heldout-v2.json)

## 在线审查链路与批量评测的区别

[网页四视角实测](../web-workbench/EVALUATION.md)使用 20 份合成方案，包含检索片段、四次独立模型调用、引文校验与输出解析。下方 60 例研究中的架构对比只要求输出二元标签，两次实验的样本和分母不同。

- [v2](../benchmarks/results/worker-v2.json)、[v3](../benchmarks/results/worker-v3.json)、[v4](../benchmarks/results/worker-v4.json) 保留方案编号、输入摘要、视角、题名、引用、错误与用量。每版 80 个请求，共计 387,965 Token。只使用合成案例。
- 在仓库根目录运行 `python -m benchmarks.review_probe --compare` 可离线校验输入一致性、成功交集及分数。运行 `python -m benchmarks.review_probe --export` 按实测文件重新生成前端摘要。
- 如需付费复测，在独立副本里进入 web-workbench 执行 `node scripts/build.mjs`，在副本移走对应的 worker-v4.json 后回到仓库根目录运行 `python -m benchmarks.review_probe --paid v4`。请先核对网关、额度和测试模型。每次运行会提交 80 个合成请求。旧版可改用 v2 或 v3，避免覆盖历史记录。模型具有随机性，重新运行得到的结果可能不同。

## 复核一个结论

1. 在评测中心选择「跨任务评测集」，筛选「分歧」。对照 H47 和 H51 的数据划分原文，确认判定依赖哪些未写明的前提。
2. 切至「留出」并选择 H08。按轮核对联合判断、固定四视角和动态复审。JSON 的 config.masks 列出每份方案需要重跑的视角。未重跑的位来自同一轮的 parent.answers。
3. 评测只验证路由与二元判断。要检查引文裁决，在工作台打开有引文的风险，选择意见、记录裁决依据，再将该意见引文标为矛盾。原决定退回补证，修订预览不再采用这条改写。已生成的历史版本保留。

## 标签与复现

[原始任务](../benchmarks/scenarios.tsv)每行包含任务、问题、四个正常字段、四个单项替换字段和一组复合替换。study.dataset 在调用模型前按替换位置生成设计标签，用固定种子打乱并编号。任务按域划分，留出域为日志告警、文档翻译和图像压缩。盲审只提供编号、方案和判定规则，结果见 [blind-v2.json](../benchmarks/results/blind-v2.json)。同一模型参加架构对比，盲审结果不参与评分或路由。

给两名评审各发一份[无答案表](../benchmarks/blind-60.csv)，不要附带仓库、评测页面、其他标签或任务构造规则。要求逐行独立填写四列 risk_ 字段，1 代表明确风险，0 代表未发现明确风险。reason 记录引文和判断依据。方法看多变量混杂，数据看污染或泄漏，指标看目标与统计口径，复现看关键设置是否明确缺失。未提及的细节不判错。下列命令从仓库根目录运行，使用项目 Python 环境和 Node 22。比较工具校验方案、编号和完整性，输出分歧编号与双方标签。请另行记录第三方复核理由和签字日期，冻结新版本后再重新评测。当前尚无真人双标结果。

```powershell
python -m benchmarks.study
python -m benchmarks.repeat
python -m benchmarks.export_study --blank reviewer.csv
python -m benchmarks.export_study --compare reviewer-A.csv reviewer-B.csv
python -m benchmarks.export_study
python -m unittest discover -s tests -p test_study.py
```

默认命令只校验和导出，不消耗模型额度。三份 JSON 分别记录盲审、六例预跑和十五例主实验，累计 88 次请求，服务返回合计 105,664 Token。未记录密钥和私人方案。付费入口为 benchmarks.study 的 --blind-paid，以及 benchmarks.repeat 的 --pilot-paid 和 --run-paid。它们续跑已有记录。独立重跑请用新工作副本，将副本中对应的结果 JSON 移出 results 后再运行，保留原始记录用于对照。主实验每轮先准备父版本，再轮换三种策略。结构化输出解析失败时缺失标签单列，不计入 F1。

## 检索、裁决和记忆的边界

- Python 个人部署版用 BGE-M3 和 pgvector 在当前项目内召回，关键词检索共享中英文术语扩展。两路各取 3 倍候选，按倒数排名融合。重排分由归一化融合排名、向量相似度、正文覆盖率和标题覆盖率按 45%、30%、15%、10% 加权，去重后默认保留四段。该分数只用于排序。网页版使用 BM25 与领域概念向量，浏览器内计算，未连接个人电脑的向量数据库。两者采用特征重排，未加载交叉编码器。
- 证据按具体意见复核。支持或部分支持影响优先级，无关或矛盾触发人工复核并阻止对应采纳。保留理由、不同意见和引文，禁止用投票替代事实判断。出处匹配只验证引文存在，语义支撑仍需研究者判断。
- 网页从当前项目同一模型的祖先版本提取处理状态，最多追踪 20 代和 90 天，最多 12 条。关联字段、材料或授权变化会使旧提示失效。冲突、驳回、补证和暂缓触发相关视角复审。备注不传给模型。Python 版仅在启用本地工具记忆时冻结历史提示，每个视角最多三条，每条说明截取 200 字。记忆不充当引文，不自动覆盖用户选择。过期表示后续不再召回，历史记录仍保留用于审计。
