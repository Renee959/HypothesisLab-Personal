import tempfile
import time
import unittest
from io import BytesIO
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.domain import Finding, Reference
from app.main import create_app
from app.review import ProviderError
from scenario_data import SAMPLE_PLAN, SAMPLE_REFERENCE


class ScenarioProvider:
    configured = True
    model = "test-provider"

    def __init__(self):
        self.fail_data = True
        self.context_seen = False
        self.version_seen = None

    def review(self, plan, dimension, context, model):
        if dimension == "data" and self.fail_data:
            self.fail_data = False
            raise ProviderError("测试：单视角超时")
        if dimension == "method":
            self.version_seen = plan["comparison"]
            self.context_seen = any("评测" in item["text"] for item in context)
            ref = Reference(source_id="plan:comparison", quote="对照组使用纯语义索引加单轮诊断。")
            refs = [ref]
            if context:
                item = context[0]
                refs.append(Reference(source_id="doc:"+item["id"], quote=item["text"][:18]))
            return [Finding(category="confounding", field="comparison", severity="high", judgment="confirmed",
                            title="索引和诊断轮次同时变化", rationale="无法隔离两个因素。",
                            recommendation="固定诊断轮数。", verification="核对两个组使用相同轮数。",
                            replacement="固定单轮，只改变索引。", evidence=refs)]
        if dimension == "repro":
            return [Finding(category="config", field="training", severity="medium", judgment="confirmed",
                            title="缺失的测试引文", rationale="这个用例模拟无效证据。",
                            recommendation="待核实方案字段。", verification="定位原始配置。",
                            evidence=[Reference(source_id="plan:training", quote="该引文不存在")])]
        return []


class ScenarioRAG:
    model = "test-retriever"

    def search(self, project_id, chunks, queries, limit=4):
        return {name: chunks[:limit] for name in queries}

    def remove(self, project_id, chunk_ids):
        pass


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.provider = ScenarioProvider()
        self.client = TestClient(create_app(Path(self.tmp.name) / "test.sqlite3", self.provider, ScenarioRAG()))
        self.client.__enter__()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.client.__exit__, None, None, None)
        self.assertEqual(self.client.get("/api/projects").json(), [])
        self.pid = self.client.post("/api/projects", json={"title": "方案审查测试"}).json()["id"]
        prefix = f"/api/projects/{self.pid}"
        project = self.client.get(prefix).json()
        self.assertEqual(project["versions"], [])
        self.assertEqual(project["documents"], [])
        self.initial = self.client.post(f"{prefix}/versions", json={"content": SAMPLE_PLAN}).json()
        document = self.client.post(f"{prefix}/documents",
                                    json={"name": "测试评测协议", "content": SAMPLE_REFERENCE})
        self.assertEqual(document.status_code, 201)

    def test_evidence_review_revokes_only_disputed_proposal(self):
        start = self.client.post(f"/api/versions/{self.initial['id']}/runs",json={"request_id":"rating-run-01"})
        rid = start.json()["id"]
        base = f"/api/runs/{rid}"
        run = self.finished(rid)
        valid = next(i for i in run["issues"] if i["field"]=="comparison")
        missing = next(i for i in run["issues"] if not i["evidence"])
        def url(issue):
            return f"{base}/issues/{issue['id']}/proposals/{issue['proposals'][0]['id']}/evidence"
        path = url(valid)
        self.assertEqual(self.client.put(url(missing),json={"verdict":"supports"}).status_code,422)
        self.assertEqual(self.client.put(path,json={"verdict":"invalid"}).status_code,422)
        self.assertEqual(self.client.put(path.replace(valid["id"], "unrelated"),json={"verdict":"supports"}).status_code,404)
        decision_path=f"{base}/issues/{valid['id']}/decision"
        edit=dict(action="edit",proposal_id=valid["proposals"][0]["id"],replacement="重新核查对照组",note="原始实验记录")
        self.assertEqual(self.client.put(decision_path,json=edit).status_code,200)
        for value in ["supports","contradicts","contradicts"]:
            res = self.client.put(path,json={"verdict":value}).json()
            self.assertEqual((res["reviewed"],res[value]),(1,1))
        self.assertEqual(self.client.get(base+"/trace").json()["evidence_reviews"]["supports"],0)
        self.assertIn("引文人工复核 与判断矛盾",self.client.get(base+"/report").text)
        decision=next(i for i in self.client.get(base).json()["issues"] if i["id"]==valid["id"])["decision"]
        self.assertEqual((decision["action"],decision["replacement"]),("evidence",""))
        self.assertEqual(self.client.put(decision_path,json=edit).status_code,422)
        self.assertEqual(self.client.put(path,json={"verdict":"reset"}).json()["reviewed"],0)

    def finished(self, rid):
        for _ in range(60):
            run = self.client.get(f"/api/runs/{rid}").json()
            if run["status"] not in {"queued","running"}:
                return run
            time.sleep(0.05)
        self.fail("审查任务未完成")

    def test_review_retry_grounding_and_versioned_feedback(self):
        source = self.initial
        assert self.client.get(f"/api/versions/{source['id']}/preflight").json()["ready"]
        request = {"request_id": "run-once-01"}
        start_url = f"/api/versions/{source['id']}/runs"
        rid = self.client.post(start_url, json=request).json()["id"]
        self.assertEqual(self.client.post(start_url, json=request).json()["id"], rid)
        first = self.finished(rid)
        self.assertEqual(first["status"],"partial")
        self.assertEqual(self.client.post(f"/api/runs/{rid}/retry/data").status_code,202)
        run = self.finished(rid)
        self.assertEqual(run["status"],"completed")
        self.assertTrue(self.provider.context_seen)
        self.assertEqual(self.provider.version_seen, SAMPLE_PLAN["comparison"])
        valid = next(row for row in run["issues"] if row["field"] == "comparison")
        invalid = next(row for row in run["issues"] if row["field"] == "training")
        self.assertEqual(len(valid["evidence"]), 2)
        self.assertEqual(invalid["judgment"],"insufficient")
        self.assertFalse(invalid["evidence"])
        action_url = f"/api/runs/{rid}/issues/{valid['id']}/decision"
        self.assertEqual(self.client.put(action_url, json={"action":"accept","proposal_id":valid["proposals"][0]["id"]}).status_code,200)
        selected = [valid["id"]]
        preview = self.client.post(f"/api/runs/{rid}/preview", json=selected).json()
        self.assertEqual(preview["changes"][0]["after"],"固定单轮，只改变索引。")
        self.client.put(action_url,json={"action":"edit","replacement":"两组各运行一轮，基线只使用纯语义索引。"})
        commit_url = f"/api/runs/{rid}/revisions"
        self.assertEqual(self.client.post(commit_url,json={"token":preview["token"],"selected":selected}).status_code,409)
        preview = self.client.post(f"/api/runs/{rid}/preview", json=selected).json()
        body = {"token":preview["token"],"selected":selected}
        revised = self.client.post(commit_url,json=body).json()
        self.assertEqual(self.client.post(commit_url,json=body).json()["id"], revised["id"])
        self.assertEqual(revised["parent_id"], source["id"])
        compare = self.client.get(f"/api/projects/{self.pid}/compare",params={"before":source["id"],"after":revised["id"]}).json()
        self.assertEqual(compare["changes"][0]["before"],SAMPLE_PLAN["comparison"])
        self.assertEqual(len(compare["changes"]),1)
        feedback = {"metric":"测试首答", "observed":"76%", "expected":"75%", "outcome":"supports",
                    "note":"固定诊断条件后记录", "issue_id":valid["id"]}
        self.assertEqual(self.client.post(f"/api/versions/{revised['id']}/feedback",json=feedback).status_code,201)
        report = self.client.get(f"/api/runs/{rid}/report").text
        self.assertIn("两组各运行一轮",report)
        self.assertIn("固定诊断条件后记录",report)
        self.assertIn(SAMPLE_PLAN["comparison"],report)

    def test_workbench_rejects_non_local_host_header(self):
        response = self.client.get("/api/projects", headers={"Host": "remote.example"})
        self.assertEqual(response.status_code, 400)

    def test_knowledge_import_and_search_are_project_scoped(self):
        new = self.client.post("/api/projects", json={"title": "资料库测试"}).json()["id"]
        prefix = f"/api/projects/{new}"
        self.assertEqual(self.client.post(prefix + "/search", json={"q": "对照"}).json()["results"], [])
        self.assertEqual(self.client.post(prefix + "/knowledge").json()["added"], 5)
        self.assertEqual(self.client.post(prefix + "/knowledge").json()["added"], 0)
        results = self.client.post(prefix + "/search", json={"q": "对照"}).json()["results"]
        self.assertTrue(any(result["url"].startswith("https://") for result in results))
        document_id = results[0]["document_id"]
        self.assertEqual(self.client.get(f"/api/projects/{self.pid}/documents/{document_id}").status_code, 404)
        self.assertEqual(self.client.delete(prefix + f"/documents/{document_id}").status_code, 204)
        self.assertNotIn(document_id, [r["document_id"] for r in self.client.post(
            prefix + "/search", json={"q": "对照"}).json()["results"]])

    def test_document_upload_and_project_isolation(self):
        other = self.client.post("/api/projects",json={"title":"独立实验"}).json()
        pid = other["id"]
        def upload(name, data):
            return self.client.put(f"/api/projects/{pid}/upload",params={"name":name},
                                   headers={"Content-Type":"application/octet-stream"},content=data)
        doc = Document()
        doc.add_paragraph("匹配两组训练的模型配置。")
        stream = BytesIO()
        doc.save(stream)
        imported = upload("评测.docx",stream.getvalue())
        self.assertEqual(imported.status_code,201,imported.text)
        did = imported.json()["id"]
        self.assertEqual(upload("评测.docx",stream.getvalue()).json()["id"],did)
        view = self.client.get(f"/api/projects/{pid}/documents/{did}").json()
        self.assertIn("模型配置",view["chunks"][0]["text"])
        self.assertEqual(self.client.get(f"/api/projects/{self.pid}/documents/{did}").status_code,404)
        self.assertEqual(upload("labels.csv","编号,标签\n1,遮挡".encode()).status_code,201)
        pdf = PdfWriter()
        page = pdf.add_blank_page(width=200,height=200)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }),
            }),
        })
        text = DecodedStreamObject()
        text.set_data(b"BT /F1 12 Tf 10 40 Td (Freeze the baseline protocol.) Tj ET")
        page[NameObject("/Contents")] = pdf._add_object(text)
        content=BytesIO()
        pdf.write(content)
        result = upload("protocol.pdf",content.getvalue())
        self.assertEqual(result.status_code,201,result.text)
        pdf_text = self.client.get(f"/api/projects/{pid}/documents/{result.json()['id']}").json()["chunks"][0]
        self.assertIn("Freeze the baseline protocol.",pdf_text["text"])
        self.assertIn("第 1 页",pdf_text["locator"])
        self.assertEqual(upload("scan.pdf",b"not a PDF").status_code,422)
        draft = self.client.post(f"/api/projects/{pid}/versions",json={"content":{"question":"未完成草案"}}).json()
        self.assertEqual(self.client.post(f"/api/versions/{draft['id']}/runs",json={"request_id":"blocked-01"}).status_code,422)
        self.assertEqual(self.client.get(f"/api/projects/{pid}/compare",params={"before":self.initial["id"],"after":draft["id"]}).status_code,404)


if __name__ == "__main__":
    unittest.main()
