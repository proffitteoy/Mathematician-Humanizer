"""Check the single-skill delivery and the historical evidence it consumes."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import tomllib
import unittest

from examples.evaluate_understanding import CASES, collect, demo, prepare
from math_exposition.prompts import PROMPTS, PROMPT_VERSION, READER_GUIDANCE
from style_compiler import __version__
from style_compiler.profiles import compile_profiles
from math_reader.document import read_document
from math_reader.graph import reconstruct

ROOT = Path(__file__).resolve().parents[1]


class DeliveryTests(unittest.TestCase):
    def test_exactly_one_skill(self):
        # Ignored build exports may contain a pinned copy of the single source skill.
        skills = [p for p in ROOT.rglob("SKILL.md") if not p.is_relative_to(ROOT / "artifacts")]
        self.assertEqual(skills, [ROOT / "SKILL.md"])
        self.assertFalse(skills[0].is_symlink())
        self.assertFalse((ROOT / "skills").exists())

    def test_committed_cards_match_rebuild(self):
        with tempfile.TemporaryDirectory() as folder:
            rebuilt = compile_profiles(ROOT / "research", Path(folder))
            self.assertFalse((Path(folder) / "build.json").exists())
        for name, digest in rebuilt["outputs"].items():
            self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest)

    def test_minimal_install_has_every_skill_reference_without_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            installed = Path(folder) / "mathematician-humanizer"
            installed.mkdir()
            shutil.copyfile(ROOT / "SKILL.md", installed / "SKILL.md")
            for name in ("references", "agents"):
                shutil.copytree(ROOT / name, installed / name)
            for path in installed.rglob("*.md"):
                self.assert_local_links(path)
            self.assertFalse((installed / "src").exists())
            self.assertFalse((installed / "research").exists())
            self.assertTrue((installed / "references/upstream-LICENSE.txt").exists())

    def test_skill_identity_and_version_match_maintenance_files(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertRegex(skill, r"\A---\nname: mathematician-humanizer\ndescription: \|")
        version = re.search(r'(?m)^  version: "(\d+\.\d+\.\d+)"$', skill).group(1)
        self.assertEqual(version, __version__)
        self.assertEqual(version, PROMPT_VERSION)
        self.assertEqual(version, tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"])
        self.assertIn("## " + version, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertIn("$mathematician-humanizer", (ROOT / "agents/openai.yaml").read_text(encoding="utf-8"))

    def assert_local_links(self, path):
        for match in re.finditer(r"\[[^\]]*\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            target = match.group(1)
            if target.startswith(("https://", "http://", "#")):
                continue
            with self.subTest(file=path, target=target):
                self.assertTrue((path.parent / target.split("#")[0]).exists())

    def test_research_contains_only_bound_results_and_measurement_contracts(self):
        manifest = json.loads((ROOT / "research/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual({path.name for path in (ROOT / "research").iterdir()},
                         {"manifest.json", "results.json", "chinese-parser.json", "english-contract.json"})
        for name, entry in manifest["inputs"].items():
            with self.subTest(input=name):
                self.assertEqual(hashlib.sha256((ROOT / "research" / name).read_bytes()).hexdigest(), entry["sha256"])

    def test_markdown_local_links_exist(self):
        paths = [*ROOT.glob("README*.md"), ROOT / "SKILL.md", *(ROOT / "docs").glob("*.md"),
                 *(ROOT / "references").rglob("*.md"),
                 *(ROOT / "examples").rglob("*.md")]
        for path in paths:
            self.assert_local_links(path)

    def test_demo_uses_both_existing_passages_without_revealing_filenames(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "demo"
            self.assertEqual(demo(output)["delivered"], 2)
            key = json.loads((output / "private-key.json").read_text(encoding="utf-8"))
            self.assertEqual(set(key), {"argument.exposition.txt", "rewrite.final.txt"})
            for source, record in key.items():
                sheet = (output / "read" / (record["sample"] + ".md")).read_text(encoding="utf-8")
                self.assertIn((ROOT / "examples" / source).read_text(encoding="utf-8"), sheet)
                self.assertNotIn(source, sheet)
                self.assertNotIn(record["probe"], sheet)

    def test_reading_trial_preserves_reply_and_separates_failure_from_absence(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "trial"
            jobs = {name: {"context": "题", "probe": "变式"} for name in ("ok", "failed", "absent", "blank")}
            reply = "第一行\r\n第二行\n\n第三行\r\n"
            result = collect(output, jobs, [{"id": "ok", "text": reply}, {"id": "failed", "error": "missing"},
                                            {"id": "blank", "text": "\u200b\ufeff"}])
            records = json.loads((output / "private-key.json").read_text(encoding="utf-8"))
            page = output / "read" / (records["ok"]["sample"] + ".md")
            self.assertEqual(page.read_bytes().split(b"---", 1)[1], b"\n\n" + reply.encode() + b"\n")
            self.assertEqual(records["ok"]["text_sha256"], hashlib.sha256(reply.encode()).hexdigest())
            self.assertEqual((result["delivered"], result["failed"], result["missing"]), (1, 2, 1))
            self.assertEqual(records["ok"]["status"], "delivered")
            self.assertEqual(records["failed"]["status"], "failed")
            self.assertEqual(records["failed"]["error"], "missing")
            self.assertEqual(records["absent"]["status"], "missing")
            self.assertNotIn("error", records["absent"])
            self.assertEqual(records["blank"]["status"], "failed")
            self.assertNotIn("sample", records["blank"])

    def test_reading_trial_separates_recall_from_transfer_and_tracks_failures(self):
        with tempfile.TemporaryDirectory() as folder:
            plan, output = Path(folder) / "trial", Path(folder) / "readers"
            self.assertEqual(prepare(plan, 1)["jobs"], len(CASES) * 4)
            records = json.loads((plan / "plan.json").read_text(encoding="utf-8"))
            prompts = (plan / "prompts.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(records), len(prompts))
            for line in prompts:
                item = json.loads(line)
                record = records[item["id"]]
                self.assertNotIn(record["probe"], item["prompt"])
                self.assertEqual(record["prompt_sha256"], hashlib.sha256(item["prompt"].encode()).hexdigest())
                if record["case"] in {"completion", "assumption"} and record["condition"] in {"routed", "skill_routed"}:
                    stage = "teach" if record["case"] == "completion" else "derive"
                    self.assertIn(READER_GUIDANCE[stage], item["prompt"])
                    self.assertIn(READER_GUIDANCE[stage], PROMPTS[stage])
                    self.assertNotIn(PROMPTS[stage], item["prompt"])
            first, second = list(records)[:2]
            responses = [{"id": first, "text": "仅供流程演练"}, {"id": second, "error": "timeout"}]
            result = collect(output, records, responses)
            self.assertEqual((result["delivered"], result["failed"], result["missing"]), (1, 1, len(records) - 2))
            key = json.loads((output / "private-key.json").read_text(encoding="utf-8"))
            self.assertEqual(key[second]["error"], "timeout")
            name = key[first]["sample"] + ".md"
            read, recall, apply = [(output / step / name).read_text(encoding="utf-8")
                                   for step in ("read", "recall", "apply")]
            self.assertIn("仅供流程演练", read)
            self.assertNotIn("仅供流程演练", recall + apply)
            self.assertNotIn(first, read + recall + apply)
            self.assertNotIn(records[first]["probe"], read + recall)
            self.assertIn(records[first]["probe"], apply)
            with self.assertRaises(FileExistsError):
                prepare(plan, 1)
            for invalid in ([{"id": "unknown", "text": "x"}], [{"id": first, "text": "x"}] * 2,
                            [{"id": first, "text": "x", "error": "timeout"}]):
                with self.assertRaises(ValueError):
                    collect(output, records, invalid)

    def test_argument_example_is_replayable_and_source_bound(self):
        doc = read_document(ROOT / "examples/argument.tex")
        annotations = json.loads((ROOT / "examples/argument.annotations.json").read_text(encoding="utf-8"))
        graph = reconstruct(doc, annotations)
        self.assertFalse(graph["findings"])
        self.assertEqual(graph["prerequisite_order"], ["n1", "n2", "n4", "n6"])
        self.assertEqual(graph["mathematical_validity"], "not_certified")

    def test_rewrite_receipt_matches_current_original_candidate_and_layout(self):
        from style_compiler.editorial import lint
        original = (ROOT / "examples/rewrite.original.txt").read_bytes()
        candidate = (ROOT / "examples/rewrite.final.txt").read_bytes()
        receipt = json.loads((ROOT / "examples/rewrite.check.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt, lint(original, candidate))
        self.assertEqual(receipt["presentation"]["display_math_blocks"], 0)
        self.assertFalse(receipt["presentation"]["review_required"])
