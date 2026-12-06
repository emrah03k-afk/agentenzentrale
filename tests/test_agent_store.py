"""Offline tests for the example roles and role editor."""

import os
import shutil
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]


class AgentStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        profile = tempfile.TemporaryDirectory()
        cls.addClassCleanup(profile.cleanup)
        environment = patch.dict(os.environ, {"HOME": profile.name}, clear=True)
        environment.start()
        cls.addClassCleanup(environment.stop)
        with patch.object(sys, "path", [str(PROJECT / "src"), *sys.path]):
            from backend import AgentStore
        cls.store_class = AgentStore

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.store = self.store_class(root / "agents", root / "backups")
        shutil.copytree(PROJECT / "examples" / "agents", self.store.root)

    def test_examples_load_with_read_only_access(self):
        roles, errors = self.store.list()
        self.assertEqual(errors, [])
        self.assertEqual({role["id"] for role in roles}, {"projektplanung", "textpruefung"})
        self.assertTrue(all(role["readOnly"] for role in roles))

    def test_edit_preserves_settings_and_backs_up_original(self):
        role = self.store.get("textpruefung")
        path = self.store.root / "textpruefung.toml"
        previous = path.read_bytes()
        rules = 'Nenne zwei unklare Stellen.\nBegründe jede Änderung mit einem Zitat.'
        self.store.update({
            "agentId": role["id"],
            "version": role["version"],
            "description": role["description"],
            "instructions": rules,
        })
        self.assertEqual(
            tomllib.loads(path.read_text(encoding="utf-8")),
            {**tomllib.loads(previous.decode("utf-8")), "developer_instructions": rules},
        )
        backup = self.store.backup_root / role["id"] / (role["version"] + ".toml")
        self.assertEqual(backup.read_bytes(), previous)

    def test_edit_conflict_preserves_external_change(self):
        role = self.store.get("projektplanung")
        path = self.store.root / "projektplanung.toml"
        changed = path.read_bytes() + b"\n# Separate edit\n"
        path.write_bytes(changed)
        with self.assertRaises(ValueError):
            self.store.update({
                "agentId": role["id"],
                "version": role["version"],
                "description": role["description"],
                "instructions": "Ordne die Schritte nach ihrer Dauer.",
            })
        self.assertEqual(path.read_bytes(), changed)
