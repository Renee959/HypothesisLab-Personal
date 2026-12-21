"""Short, original Chinese research notes with links to primary sources."""

import hashlib

from .retrieval import chunk_text
from .store import add_document


REFERENCES = (
    (
        "实验对照与消融｜根据 Google Rules of ML 整理",
        "https://developers.google.com/machine-learning/guides/rules-of-ml",
        (
            ("基线与验证假设", "先定义能说明研究目标的主指标，并建立一套简单、可复跑的基线。对照组与实验组使用同一批样本、同一评价程序。写出两组唯一预期差异，以及什么观测会使研究假设不成立。"),
            ("单因素消融", "如果新方案同时更新检索、提示词和推理轮数，整套方案的对照只能估计总体差异。要判断某一因素的贡献，固定其余条件重新比较；必要时补充逐项消融。"),
        ),
    ),
    (
        "数据泄漏与预处理｜根据 scikit-learn 用户指南整理",
        "https://scikit-learn.org/stable/common_pitfalls.html",
        (
            ("先划分再拟合", "在拟合归一化、特征筛选或缺失值填充之前划分数据。预处理的参数只从训练集学习，应用到验证集和测试集；交叉验证时在每一折内独立拟合。"),
            ("独立评估", "测试集用于最终估计表现。调参和筛选方案应使用训练集和验证集。若多条记录来自同一个主体、地点或时段，应先确定哪些记录必须留在同一分区，并核对近重复样本。"),
        ),
    ),
    (
        "评测指标与误差｜根据 NeurIPS Paper Checklist 整理",
        "https://neurips.cc/public/guides/PaperChecklist",
        (
            ("主指标与分组表现", "先根据任务目标选主指标，保留各类或关键分组的样本量和表现。准确率可能掩盖少数类失误，分类评测可以同时汇报各类召回率，并说明平均方式和评测单位。"),
            ("统计比较与重复", "报告分数差异和适合实验设计的不确定性估计。写清误差来源是抽样、随机种子或数据切分。两组处理同一批样本时，应保留逐样本结果并考虑配对比较。"),
        ),
    ),
    (
        "运行记录与实验复现｜根据 NeurIPS Paper Checklist 整理",
        "https://neurips.cc/public/guides/PaperChecklist",
        (
            ("复现记录", "保存数据版本、划分方式、模型与代码版本、超参数及其选择过程、运行命令和随机种子。描述使用的计算资源和各实验预计的重复次数，让他人能够重跑关键对照。"),
            ("失败处理与成本", "在运行前写清超时、空输出和中断的计分或排除原则，并记录实际执行情况。保留运行时长、计算资源和成本口径，便于复查结果和规划补充实验。"),
        ),
    ),
    (
        "泄漏检查与结论范围｜根据 Kapoor 与 Narayanan 整理",
        "https://arxiv.org/abs/2207.07048",
        (
            ("拆分单位与结论", "拆分单位需要匹配希望推广到的对象。例如目标是预测未见过的地点时，仅随机切分同一地点的记录可能高估表现。比较各分区的时间范围、实体标识及近重复特征，并记录判定规则。"),
        ),
    ),
)


def import_references(db, project_id):
    added = []
    for name, url, sections in REFERENCES:
        digest = hashlib.sha256(repr((url, sections)).encode()).hexdigest()
        existing = db.execute("SELECT id FROM documents WHERE project_id=? AND name=? AND digest=?",
                              (project_id, name, digest)).fetchone()
        if not existing:
            added.append(add_document(db, project_id, name, "text", url, digest, chunk_text(sections)))
    return added
