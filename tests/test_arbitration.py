import unittest
from app.review import group_findings


class ArbitrationTest(unittest.TestCase):
    def test_shared_quote_and_human_override(self):
        base = dict(field="metrics", title="只报告最高分", category="other", judgment="potential",
                    dimension="repro", severity="high", evidence=[dict(source_id="plan:metrics", quote="只报告最高")])
        metric = dict(base, dimension="metrics", title="选择性报告", category="metric", severity="medium")
        other = dict(metric, title="未说明置信区间", category="uncertainty")
        issues = group_findings("r", [base, metric, other], {})
        self.assertEqual(len(issues), 2)
        group = next(x for x in issues if x["conflict"])
        self.assertEqual(group["dimension"], "metrics")
        choice = group["proposals"][1]["id"]
        resolved = group_findings("r", [metric, base], {
            group["id"]:dict(action="edit", proposal_id=choice, note="已查原始数据")})
        self.assertEqual(resolved[0]["dimension"], "repro")
        self.assertEqual(len(resolved[0]["proposals"]), 2)
