import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agent import Action, investigate, run_tool
from app.deepseek import CLOUD_MODEL, ProviderError
from app.main import create_app
from app.review import LocalReviewer, ground, supplement
from app.probe import screen, spans
from app.domain import Reference
import httpx
from app.rules import check_rules
from benchmarks.review import BASE, summarize

MODEL = "qwen2.5:1.5b"
PLAN = dict(BASE, split="先对全量数据标准化，再划分训练和测试数据。")


class AgentTests(unittest.TestCase):
    def test_observation_and_repeat(self):
        events=[]
        def choose(plan,dim,candidates,model,history):
            if history:
                self.assertEqual(history[0]["hits"][0]["source_id"],"plan:split")
            return Action(tool="check_design",argument="")
        history=investigate(PLAN,"data",[],MODEL,lambda e,**x:events.append((e,x)),choose)
        self.assertEqual(len(history),1)
        self.assertEqual(events[-1][1]["reason"],"repeated")
        self.assertEqual([e for e,_ in events].count("tool"),1)

    def test_scope_and_budget(self):
        for kw in (dict(tool="shell",argument="unknown"),
                   dict(tool="read_field",argument="dataset",project_id="other"),
                   dict(tool="search_evidence",argument="a"*81)):
            with self.assertRaises(ValidationError):
                Action(**kw)
        with self.assertRaises(ValueError):
            run_tool(Action(tool="read_field",argument="private"),PLAN,"data",[])
        actions=iter([Action(tool="read_field",argument="private"),
                      Action(tool="read_field",argument="comparison")])
        events=[]
        history=investigate(PLAN,"data",[],MODEL,lambda e,**kw:events.append((e,kw)),lambda *args:next(actions))
        self.assertEqual(len(history),2)
        self.assertIn("error",history[0])
        self.assertEqual(events[-1][1]["reason"],"budget")
        self.assertEqual(history[1]["hits"][0]["source_id"],"plan:comparison")
        with self.assertRaises(ValueError):
            investigate(PLAN,"data",[],CLOUD_MODEL,lambda *a:None)

    def test_snapshot_search(self):
        candidates=[dict(id=str(i),text="控制变量"+"x"*1000,name="资料",locator="节") for i in range(4)]
        hits=run_tool(Action(tool="search_evidence",argument="控制变量"),PLAN,"method",candidates)
        self.assertEqual(len(hits),2)
        self.assertLessEqual(len(hits[0]["text"]),420)
        self.assertEqual(run_tool(Action(tool="search_evidence",argument="控制变量"),PLAN,"method",[]),[])

    def test_planner_unavailable(self):
        def broken(*args):
            raise ProviderError("unavailable")
        events=[]
        results=investigate(PLAN,"data",[],MODEL,lambda e,**kw:events.append((e,kw)),broken)
        self.assertFalse(results)
        self.assertEqual(events[-1][1]["reason"],"fallback")

    def test_scoring_separates_failure(self):
        stats=summarize([dict(hit=True,expected=False,ms=12,trace=[]),
                         dict(error="failed",expected=True,ms=3,trace=[])])
        self.assertEqual((stats["fp"],stats["fn"],stats["failed"]),(1,0,1))

    def test_probe_uses_exact_span_and_no_fabricated_ids(self):
        self.assertEqual(spans("第一句。第二句。"), {"S1":"第一句。","S2":"第二句。"})
        for answer,span,kind in [("yes","S1","yes"),("yes","S5","invalid"),("no","none","no")]:
            reply=httpx.Response(200,request=httpx.Request("POST","http://localhost"),
                                 json={"message":{"content":'{"answer":"%s","span":"%s"}'%(answer,span)}})
            with patch("app.probe.httpx.post",return_value=reply):
                findings,verdict,count=screen(PLAN,"data",MODEL,legacy=True)
            self.assertEqual((verdict,count),(kind,1))
            if kind=="yes":
                self.assertEqual(findings[0].evidence[0].quote,PLAN["split"])
            else:
                self.assertFalse(findings)

    def test_probe_choice(self):
        for choice,expected in [("S1","yes"),("S50","invalid"),("unknown","unknown"),("no","no")]:
            reply=httpx.Response(200,request=httpx.Request("POST","http://localhost"),
                                 json={"message":{"content":'{"choice":"%s"}'%choice}})
            with patch("app.probe.httpx.post",return_value=reply):
                findings,status,_=screen(PLAN,"data",MODEL)
            self.assertEqual(status,expected)
            self.assertEqual(bool(findings),expected=="yes")

    def test_single_sentence_binding(self):
        for raw,expected in [('{"answer":"yes"}',True),('{"answer":"no"}',False)]:
            reply=httpx.Response(200,request=httpx.Request("POST","http://localhost"),
                                 json={"message":{"content":raw}})
            with patch("app.probe.httpx.post",return_value=reply):
                findings,status,_=screen(PLAN,"data",MODEL,single=True)
            self.assertEqual(bool(findings),expected)
            if expected:
                self.assertEqual(findings[0].evidence[0].quote,PLAN["split"])

    def test_guardrail_ownership(self):
        extra=supplement(PLAN,"data",[])
        self.assertEqual(extra[0]["model"],"规则补检")
        self.assertEqual(supplement(PLAN,"data",extra),[])
        rule=check_rules(PLAN,"data")[0]
        rule.replacement="修改待审核内容"
        rule.evidence=[Reference(source_id="plan:training",quote=PLAN["training"])]
        checked=ground(rule,PLAN,[],"data",MODEL)
        self.assertFalse(checked["replacement"])
        rule.judgment="confirmed"
        rule.evidence=rule.evidence*2
        checked=ground(rule,PLAN,[],"data",MODEL)
        self.assertEqual(checked["judgment"],"insufficient")
        self.assertEqual(len(checked["evidence"]),1)
        self.assertTrue(supplement(PLAN,"data",[checked]))

    def test_api_trace_retry_and_redaction(self):
        failed=set()
        def review(plan,dim,context,model,*,observations):
            if dim=="method" and not failed:
                failed.add(dim)
                raise ProviderError("单项失败")
            return check_rules(plan,dim)

        def wait(c,path):
            for _ in range(200):
                result=c.get(path).json()
                if result["status"] not in ("queued","running"):
                    return result
                time.sleep(.05)
            self.fail("timeout")

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(LocalReviewer,"ready",return_value=True), \
                patch("app.agent.choose",return_value=Action(tool="read_field",argument="split")), \
                patch.object(LocalReviewer,"review",side_effect=review):
            db=Path(tmp)/"test.sqlite3"
            with TestClient(create_app(db)) as c:
                pid=c.post("/api/projects",json={"title":"私有标题"}).json()["id"]
                vid=c.post(f"/api/projects/{pid}/versions",json={"content":PLAN}).json()["id"]
                url=f"/api/versions/{vid}/runs"
                body=dict(strategy="tools",request_id="tool-mode-01")
                self.assertEqual(c.post(url,json=body).status_code,422)
                self.assertEqual(c.post(url,json=dict(body,model=CLOUD_MODEL)).status_code,422)
                response=c.post(url,json=dict(body,model=MODEL))
                self.assertEqual(response.status_code,202)
                path="/api/runs/"+response.json()["id"]
                self.assertEqual(wait(c,path)["status"],"partial")
                self.assertEqual(c.post(path+"/retry/method").status_code,202)
                self.assertEqual(wait(c,path)["status"],"completed")
            with TestClient(create_app(db)) as c:
                response=c.get(path+"/trace")
                for private in ["私有标题",PLAN["split"],"argument","input_sources"]:
                    self.assertNotIn(private,response.text)
                events=response.json()["events"]
                self.assertEqual({e["attempt"] for e in events if e["dimension"]=="method"},{1,2})
                self.assertEqual(sum(e["event"]=="failed" for e in events),1)
                self.assertEqual(sum(e["event"]=="verify" for e in events),4)
                self.assertIn("本地工具取证",c.get(path+"/report").text)
