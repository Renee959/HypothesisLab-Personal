from typing import Literal

from pydantic import StrictBool, BaseModel, ConfigDict, Field, model_validator


FIELDS = {
    "question": "研究问题", "hypothesis": "研究假设", "task_type": "任务类型",
    "dataset": "数据来源", "split": "数据划分", "comparison": "基线与实验组",
    "controls": "控制条件", "metrics": "评价指标", "training": "运行设置",
    "constraints": "资源约束",
}
REQUIRED = ("question", "hypothesis", "task_type", "dataset", "comparison", "metrics")
DIMENSIONS = {
    "method": ("方法与归因", "检查可检验性、基线、消融、控制变量和归因混杂。"),
    "data": ("数据划分", "检查样本、分区、标签、交叉重复风险及代表性。"),
    "metrics": ("评价指标", "检查主要指标、各类表现、统计比较口径及目标一致性。"),
    "repro": ("可复现性", "检查运行配置、版本、随机性、异常计分和资源约束。"),
}
CATEGORIES = (
    "hypothesis", "confounding", "baseline", "ablation", "split", "overlap",
    "coverage", "label", "metric", "uncertainty", "comparison", "config",
    "repeatability", "failure_policy", "budget", "other",
)
STATIC_CHECKS = (
    ("method", "controls", "confounding", "控制条件待补充", "列出两组保持相同的训练或评测条件。"),
    ("data", "split", "split", "数据划分待补充", "写明各分区和重复或同源样本核查方式。"),
    ("repro", "training", "config", "运行设置待补充", "记录版本、重复次数和失败处理口径。"),
)

class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class ProjectIn(Input):
    title: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=1000)
    objective: str = Field(default="", max_length=2000)


class Plan(Input):
    question: str = Field(default="", max_length=2000)
    hypothesis: str = Field(default="", max_length=2000)
    task_type: str = Field(default="", max_length=120)
    dataset: str = Field(default="", max_length=2000)
    split: str = Field(default="", max_length=2000)
    comparison: str = Field(default="", max_length=3000)
    controls: str = Field(default="", max_length=2000)
    metrics: str = Field(default="", max_length=2000)
    training: str = Field(default="", max_length=2000)
    constraints: str = Field(default="", max_length=2000)


class SearchIn(Input):
    q: str = Field(min_length=2, max_length=1500)


class PlanIn(Input):
    content: Plan
    parent_id: str | None = None


class ReviewIn(Input):
    strategy: Literal["direct", "tools", "mcp", "probe"] = "direct"
    use_memory: StrictBool = False
    request_id: str = Field(min_length=8, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    cloud_consent: StrictBool = False
    include_excerpts: StrictBool = False


class RetryIn(Input):
    cloud_consent: StrictBool = False


DecisionAction = Literal["accept", "edit", "reject", "evidence", "defer", "resolve", "reset"]


RATING_LABELS = {"supports": "支持判断", "partial": "部分支持", "unrelated": "不支持判断", "contradicts": "与判断矛盾"}


class EvidenceRating(Input):
    verdict: Literal["supports", "partial", "unrelated", "contradicts", "reset"]


class DecisionIn(Input):
    action: DecisionAction
    note: str = Field(default="", max_length=1500)
    replacement: str = Field(default="", max_length=2000)
    proposal_id: str | None = None

    @model_validator(mode="after")
    def check_action(self):
        if self.action in {"reject", "evidence", "defer", "resolve"} and not self.note:
            raise ValueError("请填写处理说明")
        if self.action == "edit" and not self.replacement:
            raise ValueError("请填写修改后的字段内容")
        return self


class RevisionIn(Input):
    token: str = Field(min_length=64, max_length=64)
    selected: list[str] = Field(min_length=1, max_length=40)


class DocumentIn(Input):
    name: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=180000)
    url: str = Field(default="", max_length=1000, pattern=r"^(https?://\S+)?$")


class FeedbackIn(Input):
    experiment_id: str | None = Field(default=None, max_length=64)
    metric: str = Field(min_length=1, max_length=100)
    observed: str = Field(min_length=1, max_length=250)
    expected: str = Field(default="", max_length=250)
    outcome: Literal["supports", "contradicts", "inconclusive"]
    note: str = Field(min_length=1, max_length=2000)
    issue_id: str | None = None


class Reference(BaseModel):
    source_id: str
    quote: str = Field(min_length=1, max_length=240)


class Finding(BaseModel):
    category: Literal[*CATEGORIES]
    field: Literal[*FIELDS]
    severity: Literal["critical", "high", "medium", "low"]
    judgment: Literal["confirmed", "potential", "insufficient"]
    title: str = Field(min_length=4, max_length=120)
    rationale: str = Field(min_length=4, max_length=600)
    recommendation: str = Field(min_length=4, max_length=600)
    verification: str = Field(min_length=4, max_length=450)
    replacement: str = Field(default="", max_length=1000)
    evidence: list[Reference] = Field(default_factory=list, max_length=3)


def missing(value):
    return not value.strip() or value.strip().lower() in {"未知", "待补充", "unknown", "n/a"}


def preflight(content):
    blocked = [field for field in REQUIRED if missing(content.get(field, ""))]
    warnings = [field for _, field, *_ in STATIC_CHECKS if missing(content.get(field, ""))]
    return {"blocked": blocked, "warnings": warnings, "ready": not blocked}
