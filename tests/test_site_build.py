import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
import unicodedata
import unittest
from unittest.mock import patch


@unittest.skipUnless(shutil.which("git"), "Pinned source export requires Git")
class PinnedSiteSourceTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("humanizer_site_build", root / "site/build.py")
        self.build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.build)

    def test_export_reads_fixed_git_bytes_despite_worktree_line_ending_conversion(self):
        build = self.build
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True)
            path = folder / "license.txt"
            original = b"MIT License\nCopyright notice.\n"
            path.write_bytes(original)
            subprocess.run(["git", "-c", "core.autocrlf=false", "add", "license.txt"], cwd=folder, check=True, capture_output=True)
            tree = subprocess.run(["git", "write-tree"], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()
            path.write_bytes(original.replace(b"\n", b"\r\n"))
            with patch.object(build, "ROOT", folder):
                exported = build.committed_bytes(tree, "license.txt")
            self.assertEqual(exported, original)
            self.assertNotEqual(exported, path.read_bytes())

    @unittest.skipUnless(unicodedata.unidata_version == "15.0.0", "Site build requires Unicode 15.0.0")
    def test_export_rejects_changed_frozen_evidence_before_writing(self):
        committed_bytes = self.build.committed_bytes

        def changed(commit, path):
            raw = committed_bytes(commit, path)
            return raw + b" " if path == "research/results.json" else raw

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "export"
            with patch.object(self.build, "committed_bytes", side_effect=changed), \
                 patch("sys.argv", ["site/build.py", "--output", str(target)]), \
                 self.assertRaisesRegex(ValueError, "Frozen research input changed"):
                self.build.main()
            self.assertFalse(target.exists())
