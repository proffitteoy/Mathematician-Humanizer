"""Check the single-skill delivery and the historical evidence it consumes."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest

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
