"""Deterministic checks for a personal installation without LLM weights."""
import re

from .domain import Finding, Reference

RULE_MODEL = "规则预审"
# Each match must refer to an exact span in the user's original plan.
RULES = {
    "method": ("comparison", "confounding",
               r"同时(?:更换|改变|调整|修改)[^。；\n]{0,28}(?:和|与|及|、)[^。；\n]+",
               "多项条件同时改变，需核对归因范围",
               "若要判断单个因素的贡献，增加单因素对照。",
               "检查两组配置差异和实验目标。"),
    "data": ("split", "split",
             r"先(?:在|对|用)?(?:全量|全部|完整)数据[^。；\n]{0,14}(?:标准化|归一化)[^。；\n]{0,10}(?:再|后).{0,6}(?:划分|切分)",
             "检查预处理是否使用了测试数据",
             "先划分数据，再仅用训练集拟合预处理参数。",
             "核对拟合时使用的样本编号。"),
    "metrics": ("metrics", "uncertainty",
                r"(?:只|仅)(?:报告|保留|记录|取)[^。；\n]{0,8}(?:最高|最佳|最好|最优)",
                "仅报告最优结果可能高估效果",
                "预先确定汇总方式，报告多次运行的分布。",
                "逐次核对全部运行记录。"),
    "repro": ("training", "repeatability",
              r"(?:不固定|不记录|未记录|未固定)随机种子",
              "随机种子未固定或未记录",
              "保留各次运行的种子与环境配置。",
              "用相同配置复跑并核对差异。"),
}


def check_rules(plan, dimension):
    field, category, pattern, title, advice, verify = RULES[dimension]
    text = plan.get(field, "")
    for match in re.finditer(pattern, text):
        prefix = text[:match.start()].rstrip()
        if re.search(r"(?:禁止|避免|不应|不要|不得|不能|不再|请勿|严禁|不可|并非|没有|并不)$", prefix):
            continue
        start = max(0, match.start()-60)
        return [Finding(
            category=category, field=field, title=title,
            severity="medium" if dimension == "repro" else "high",
            judgment="potential", rationale="命中预审规则，需结合方案原文核对影响。",
            recommendation=advice, verification=verify,
            evidence=[Reference(source_id="plan:"+field, quote=text[start:start+240])],
        )]
    return []
