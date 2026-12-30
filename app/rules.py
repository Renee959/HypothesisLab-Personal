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
              r"(?:不固定|不记录|未记录|未固定)(?:随机)?种子",
              "随机种子未固定或未记录",
              "保留各次运行的种子与环境配置。",
              "用相同配置复跑并核对差异。"),
}


EXTRA = [
    ('data', ['split', 'controls', 'training'], 'split', '(?:测试集|测试数据|测试样本)(?:上|中|的|来|用于|参与|进行|反复|直接|宏\\s*F1|得分|表现|结果|准确率|\\s){0,6}(?:调参|调优|优化阈值|(?:选择|挑选|筛选)(?:最优|最佳|模型|阈值|参数|超参|C\\b|\\s*C\\b|学习率)|确定阈值|拟合(?:标准化|归一化|预处理))', '测试数据可能参与选参或拟合', '用训练集拟合预处理器，在验证集选参，锁定测试集。', '核对拟合、选参及最终评估的样本编号。'),
    ('method', ['comparison'], 'confounding', '同时(?:更换|改变|调整|修改)[^。；\\n]{0,28}(?:和|与|及|、)[^。；\\n]{1,45}|(?:新增|额外加入|增加|添加)[^。；\\n]{1,22}(?:同时|且|还将)[^。；\\n]{0,14}(?:扩增|模型|训练轮数|学习率|优化器)', '多项条件同时改变，需核对归因范围', '若要判断单个因素的贡献，增加单因素对照。', '检查两组配置差异和实验目标。'),
    ('metrics', ['metrics'], 'metric', '(?:仅用|只用|仅以|只以|唯一(?:的)?评价(?:量|指标)(?:是|为))[^。；\\n]{0,12}(?:耗时|时延|延迟|内存占用|吞吐量|算力|运行时间)', '资源指标无法单独验证预测质量', '增加直接对应研究目标的质量指标，资源消耗单独汇报。', '对照研究假设与实际计分字段。'),
    ('repro', ['training'], 'config', '(?:环境|依赖|配置|参数|版本|种子)[^。；\\n，]{0,12}(?:未留档|无记录|未保存|未记录|丢失|无法还原)|(?:删除|未保存|不保留|未保留)(?:全部|所有|运行|训练|环境|模型|实验|的){0,4}(?:配置|参数|依赖|版本|种子)', '运行配置缺乏可追溯记录', '归档完整配置、依赖版本与随机状态。', '在独立环境中复核运行记录。'),
    ('method', ['comparison'], 'baseline', '(?:基线|对照组?)[^。；\\n]{1,52}(?:实验组|处理组)[^。；\\n]{1,52}', '基线模型与输入特征同时改变', '固定模型和训练条件，单独比较特征变化。', '核对两组模型类型与输入字段。')
]

def active_claim(text, match):
    prefix=re.split(r"[。；！？\n，,]",text[:match.start()])[-1].strip()
    tail=re.split(r"[。；！？\n，,]",text[match.end():])[0]
    if re.search(r"(?:禁止|避免|不应|不要|不得|不能|不再|请勿|严禁|不可|并非|没有|并不|排除|过滤掉|剔除|不采用|不允许|杜绝|防止|从未|不使用|拒绝)(?:了|将|所有|任何|出现|的做法|在|用|对|使用|把|将会|直接|再|“|「|\s)*$",prefix):
        return False
    if re.match(r"(?:的)?(?:运行|样本|做法|情况)?(?:均|已|全部|均已|一律)?(?:排除|禁止|剔除|作废|不纳入|不允许)",tail):
        return False
    return not (re.search(r"过去|旧版|原方案|此前|早期|曾经",prefix)
                and re.search(r"现在|现已|此次|当前|改为|本次",text[match.start():]))


def model_swap(text):
    pair=re.split("实验组|处理组",text)
    names=[re.findall("逻辑回归|随机森林|线性回归|决策树|支持向量机|神经网络|XGBoost|SVM|BERT|ResNet",p,re.I) for p in pair]
    return (len(names)==2 and all(len(n)==1 for n in names) and names[0][0].lower()!=names[1][0].lower()
            and re.search("增加|新增|加入|额外|、|特征",pair[1]))


def check_rules(plan, dimension):
    field,*rest=RULES[dimension]
    checks=[] if dimension=="method" else [([field],*rest)]
    checks.extend(x[1:] for x in EXTRA if x[0]==dimension)
    results=[]
    for fields,category,pattern,title,advice,verify in checks:
        if category=="metric":
            if not re.search("分类|预测质量|准确率|召回率|宏平均|F1|精度|误差"," ".join(plan.get(k,"") for k in ("question","hypothesis","metrics")),re.I):
                continue
            if re.search("(?:降低|缩短|减少|优化|比较|改善).{0,10}(?:耗时|时延|延迟|内存|算力|运行时间)",plan.get("question","")):
                continue
        if category=="baseline" and not model_swap(plan.get("comparison","")):
            continue
        if dimension=="method" and re.search("仅比较整体|不归因|不作单因素|不分析单项",plan.get("comparison","")):
            continue
        for field in fields:
            text=plan.get(field,"")
            match=next((m for m in re.finditer(pattern,text) if active_claim(text,m)),None)
            if not match:
                continue
            start=max(0,match.start()-60)
            results.append(Finding(
                category=category, field=field, title=title,
                severity="medium" if dimension=="repro" else "high",
                judgment="potential", rationale="命中预审规则，需结合方案原文核对影响。",
                recommendation=advice, verification=verify,
                evidence=[Reference(source_id="plan:"+field, quote=text[start:start+240])],
            ))
    return results
