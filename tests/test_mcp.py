import asyncio
import json
import os
from pathlib import Path
import socket
import sys
import unittest

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.client.streamable_http import streamablehttp_client
    import uvicorn
    SDK_AVAILABLE = True
except ImportError:
    SDK_AVAILABLE = False

from math_reader.document import parse_document
from style_compiler import __version__
from style_compiler.contracts import text_hash
from test_math_reader import PAPER, annotations
from test_exposition import DRAFT, review, rewrite_review


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(SDK_AVAILABLE, "Install optional MCP dependencies for protocol integration")
class McpTests(unittest.IsolatedAsyncioTestCase):
    async def check_task_inputs(self, session):
        schema = next(t.inputSchema for t in (await session.list_tools()).tools if t.name == "prepare_explanation_task")
        attempt_schema = schema["properties"]["attempt"]
        self.assertEqual(set(attempt_schema["required"]), {"question", "response"})
        self.assertFalse(attempt_schema["additionalProperties"])
        for field in ("question", "response", "hint"):
            self.assertEqual(attempt_schema["properties"][field], {"type": "string", "minLength": 1, "maxLength": 30000})
        needs = [{"kind": "verification", "reason": "核对当前对象"}]
        learner = [{"concept": "矩阵", "status": "encountered", "evidence": "本次见过定义", "observed_at": "2026-12-09"}]
        attempt = {"question": "独立试一个矩阵", "response": "[[1,0]]\r\n😀", "hint": "null"}
        result = await session.call_tool("prepare_explanation_task", {"request": "继续", "attempt": attempt})
        self.assertFalse(result.isError, result.content)
        value = json.loads(result.content[0].text)
        self.assertEqual(value["stage"], "practice")
        self.assertEqual(value["attempt"], attempt)
        for request in ('[[1,0],[0,1]]', '{"matrix":[[1,0],[0,1]]}', "null", "[null]", '"null"'):
            with self.subTest(request=request):
                result = await session.call_tool("prepare_explanation_task", {
                    "request": request, "needs": needs, "learner_state": learner})
                self.assertFalse(result.isError, result.content)
                value = json.loads(result.content[0].text)
                self.assertEqual(value["request"], request)
                self.assertEqual(value["stage"], "verify")
                self.assertEqual(value["learner_state"], learner)
                self.assertEqual(value["routing"]["needs"], needs)

        result = await session.call_tool("analyze_paper", {"text": "矩阵满足 A²=A。", "format": "text"})
        self.assertFalse(result.isError, result.content)
        document_id = json.loads(result.content[0].text)["document_id"]
        for arguments in ({}, {"request": None}, {"request": "null"}):
            with self.subTest(arguments=arguments):
                result = await session.call_tool("prepare_explanation_task", {"document_id": document_id, **arguments})
                self.assertFalse(result.isError, result.content)
                self.assertEqual(json.loads(result.content[0].text)["request"], arguments.get("request"))

        for arguments in ({}, {"request": None}, {"request": [[1, 0], [0, 1]]},
                          {"request": "核对矩阵", "needs": json.dumps(needs)},
                          {"request": "练习", "attempt": json.dumps(attempt)},
                          {"request": "核对矩阵", "learner_state": json.dumps(learner)}):
            with self.subTest(invalid_arguments=arguments):
                result = await session.call_tool("prepare_explanation_task", arguments)
                self.assertTrue(result.isError, result.content)

    async def test_streamable_http_handshake_and_real_measurement(self):
        from math_exposition.mcp import build_server
        app = build_server(ROOT).streamable_http_app()
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="on"))
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            for _ in range(100):
                if server.started or serving.done():
                    break
                await asyncio.sleep(0.02)
            self.assertTrue(server.started)
            async with streamablehttp_client(f"http://127.0.0.1:{port}/mcp") as (read, write, _):
                async with ClientSession(read, write) as session:
                    self.assertEqual((await session.initialize()).serverInfo.version, __version__)
                    await self.check_task_inputs(session)
                    result = await session.call_tool("prepare_mathematical_rewrite", {"text": "若条件成立，则结论成立。"})
                    self.assertFalse(result.isError)
                    data = json.loads(next(c.text for c in result.content if c.type == "text"))
                    self.assertEqual(data["statistics"]["status"], "measured")
                    bad = await session.call_tool("prepare_mathematical_rewrite", {"text": "正文。", "output_format": "json"})
                    self.assertTrue(bad.isError)
        finally:
            server.should_exit = True
            await serving
            listener.close()

    async def test_stdio_handshake_long_upload_graph_and_audit(self):
        params = StdioServerParameters(command=sys.executable,
                                      args=["-m", "math_exposition.mcp", "--resources", str(ROOT)],
                                      env={"PYTHONPATH": os.pathsep.join((str(ROOT / "src"), os.environ.get("PYTHONPATH", "")))})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                self.assertEqual((await session.initialize()).serverInfo.version, __version__)
                await self.check_task_inputs(session)
                listing = await session.list_tools()
                self.assertEqual(len(listing.tools), 10)
                rewrite_schema = next(t.inputSchema for t in listing.tools if t.name == "prepare_mathematical_rewrite")
                self.assertEqual(rewrite_schema["properties"]["task"]["enum"], ["polish", "explain", "proof_audit", "research"])
                self.assertFalse(rewrite_schema["additionalProperties"])
                for mode in ("json", "text"):
                    bad = await session.call_tool("prepare_mathematical_rewrite", {"text": "正文。", "output_format": mode})
                    self.assertTrue(bad.isError)

                async def call(name, **kwargs):
                    result = await session.call_tool(name, kwargs)
                    self.assertFalse(result.isError, result.content)
                    return json.loads(next(c.text for c in result.content if c.type == "text"))

                task_schema = next(t.inputSchema for t in listing.tools if t.name == "prepare_explanation_task")
                self.assertNotIn("document_id", task_schema.get("required", []))
                self.assertFalse(task_schema["additionalProperties"])
                request = "从可算例子理解商空间，再重建推导"
                planned = await call("prepare_explanation_task", request=request)
                self.assertEqual(planned["stage"], "plan")
                learner = [{"concept": "商空间", "status": "encountered", "evidence": "本次见过定义", "observed_at": "2026-12-09"}]
                local = await call("prepare_explanation_task", request=request, learner_state=learner,
                                   needs=[{"kind": "background", "reason": "先算清两个代表元的关系"}])
                self.assertEqual(local["stage"], "example")
                self.assertEqual(local["learner_state"], learner)
                self.assertIsNone(local["document_id"])
                for arguments in ({"request": request, "unexpected": True}, {"request": request, "stage": "exposition"},
                                  {"request": request, "learner_state": [{**learner[0], "observed_at": "2026-02-30"}]}):
                    bad = await session.call_tool("prepare_explanation_task", arguments)
                    self.assertTrue(bad.isError)

                rewrite = await call("prepare_mathematical_rewrite", text="条件不能删除[1]。")
                self.assertEqual(rewrite["task_policy"]["research"], "off")
                checked = await call("audit_rewrite", original=rewrite["text"], candidate=rewrite["text"], task_policy=rewrite["task_policy"])
                self.assertEqual(checked["next_action"], "needs_review")
                checked = await call("audit_rewrite", original=rewrite["text"], candidate=rewrite["text"], task_policy=rewrite["task_policy"],
                                     review=rewrite_review(rewrite["text"], rewrite["text"], rewrite["task_policy"]))
                self.assertEqual(checked["next_action"], "accept")
                patch = {"base_sha256": text_hash(rewrite["text"]), "edits": [
                    {"start": 0, "end": 2, "quote": "条件", "replacement": "假设", "reason": "Synthetic local edit"}]}
                patched = await call("audit_rewrite", original=rewrite["text"], candidate=rewrite["text"],
                                     task_policy=rewrite["task_policy"], edits=patch)
                self.assertEqual(patched["patched_candidate"], "假设不能删除[1]。")
                self.assertEqual(patched["statistics"]["text_sha256"], patched["candidate_sha256"])
                self.assertEqual(patched["next_action"], "needs_review")

                text = PAPER + "\n" + "😀 full context " * 2500
                first = await call("upload_paper_chunk", text=text[:10000], index=0, total=3)
                upload_id = first["upload_id"]
                self.assertFalse(first["complete"])
                # Out-of-order transport is allowed; concatenation remains by declared index.
                await call("upload_paper_chunk", text=text[20000:], index=2, total=3, upload_id=upload_id)
                final = await call("upload_paper_chunk", text=text[10000:20000], index=1, total=3, upload_id=upload_id)
                self.assertTrue(final["complete"])
                self.assertEqual(final["characters"], len(text))
                identity = final["document_id"]
                part1 = await call("read_paper_source", document_id=identity, max_chars=20000)
                part2 = await call("read_paper_source", document_id=identity, start=part1["next_start"], max_chars=20000)
                self.assertEqual(part1["quote"] + part2["quote"], text)
                doc = parse_document(text)
                data = annotations(doc)
                graph = await call("query_proof_dependencies", document_id=identity, annotations=data)
                self.assertEqual(graph["prerequisite_order"], ["n1", "n2", "n4", "n6"])
                self.assertFalse(graph["findings"])
                incomplete = annotations(doc)
                target = incomplete["main_theorems"][0]
                incomplete["arguments"][target] = None
                local = await call("prepare_explanation_task", stage="teach", document_id=identity,
                                   annotations=incomplete, request="先解释局部例子，保留尚未核查的结论")
                self.assertTrue(local["reconstruction"]["findings"])
                self.assertIn("not final manuscript", local["output_scope"])
                missing = await call("audit_mathematical_exposition", document_id=identity, annotations=incomplete,
                                     baseline=DRAFT, candidate=DRAFT)
                self.assertFalse(missing["editorial_revision_allowed"])
                self.assertEqual(missing["mathematics"]["coverage"]["reviewed_arguments"], 0)
                self.assertIn({"id": "missing_argument_record", "node": target}, missing["mathematics"]["graph_findings"])
                task = await call("prepare_explanation_task", stage="motivation", document_id=identity, annotations=data)
                self.assertEqual(task["prompt_version"], __version__)
                audited = await call("audit_mathematical_exposition", document_id=identity, annotations=data,
                                     baseline=DRAFT, candidate=DRAFT, review=review(doc))
                self.assertTrue(audited["editorial_revision_allowed"])
                editorial = await call("prepare_explanation_task", stage="editorial", document_id=identity,
                                       annotations=data, baseline=DRAFT, candidate=DRAFT, audit=audited)
                self.assertEqual(editorial["measured_feedback"]["text_sha256"], audited["candidate_sha256"])
                self.assertIn("writing_guide", editorial)
                bad = await session.call_tool("read_paper_source", {"document_id": identity, "start": -1})
                self.assertTrue(bad.isError)
                sample = await session.call_tool("get_reference", {"name": "example"})
                self.assertFalse(sample.isError)
                for file in ("rewrite.md", "rewrite.original.txt", "rewrite.final.txt"):
                    self.assertIn((ROOT / "examples" / file).read_text(encoding="utf-8"), sample.content[0].text)
                bad = await session.call_tool("get_reference", {"name": "../README.md"})
                self.assertTrue(bad.isError)
