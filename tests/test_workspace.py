import json
import os
import tempfile
import unittest

from python_anything import workspace
from tests.helpers import write


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        write(os.path.join(self.repo, "mod.py"), "def f(x):\n    return x\n")

    def tearDown(self):
        self.tmp.cleanup()

    def _create(self, name="f"):
        return workspace.create_workspace(
            self.repo, name, {"kind": "python", "file": "mod.py", "callable": "f"}, "f", target=2.0
        )

    def test_create_and_reload(self):
        ws = self._create()
        self.assertEqual(ws["name"], "f")
        self.assertEqual(ws["_repo"], os.path.abspath(self.repo))
        self.assertTrue(os.path.isfile(os.path.join(ws["_dir"], "port.json")))
        loaded = workspace.load_ws(ws["_dir"])
        self.assertEqual(loaded["target_slowdown"], 2.0)
        self.assertEqual(loaded["original"]["file"], "mod.py")
        self.assertEqual(workspace.port_source_path(loaded), os.path.join(loaded["_dir"], "port.py"))

    def test_sanitize_name(self):
        self.assertEqual(workspace.sanitize_name("My Func! / x"), "My-Func-x")
        self.assertEqual(workspace.sanitize_name(""), "port")

    def test_resolve_variants(self):
        ws = self._create("only")
        self.assertEqual(workspace.resolve_ws(self.repo)["name"], "only")
        self.assertEqual(workspace.resolve_ws(self.repo, "only")["name"], "only")
        self.assertEqual(workspace.resolve_ws(ws["_dir"])["name"], "only")
        self.assertEqual(workspace.resolve_ws(os.path.join(ws["_dir"], "port.json"))["name"], "only")

    def test_resolve_multiple_requires_name(self):
        self._create("one")
        self._create("two")
        with self.assertRaises(workspace.WorkspaceError) as ctx:
            workspace.resolve_ws(self.repo)
        self.assertIn("one", str(ctx.exception))
        self.assertEqual(workspace.resolve_ws(self.repo, "two")["name"], "two")
        self.assertEqual(len(workspace.list_workspaces(self.repo)), 2)

    def test_resolve_missing_errors(self):
        with self.assertRaises(workspace.WorkspaceError):
            workspace.resolve_ws(self.repo)
        with self.assertRaises(workspace.WorkspaceError):
            workspace.resolve_ws(os.path.join(self.tmp.name, "nope"))
        with self.assertRaises(workspace.WorkspaceError):
            workspace.resolve_ws(self.repo, "ghost")
        with self.assertRaises(workspace.WorkspaceError):
            workspace.resolve_ws(os.path.join(self.repo, "mod.py"))

    def test_audit_log_appends(self):
        ws = self._create()
        workspace.append_log(ws, "record", cases=3)
        workspace.append_log(ws, "gate", verdict="passed")
        path = os.path.join(ws["_dir"], "audit.jsonl")
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual([r["action"] for r in rows], ["create", "record", "gate"])
        self.assertEqual(rows[1]["cases"], 3)
        self.assertIn("at", rows[0])

    def test_resolve_ws_rejects_corrupt_config(self):
        ws = self._create()
        write(os.path.join(ws["_dir"], "port.json"), '{"name": "x"}')
        with self.assertRaises(workspace.WorkspaceError):
            workspace.load_ws(ws["_dir"])
