"""The test runner must not import candidate settings from the user's workspace."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import ROOT


class TestSettingsIsolation(unittest.TestCase):
    def test_bootstrap_ignores_poisoned_inherited_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            poisoned = Path(directory) / "user-config.json"
            poisoned.write_text("Not JSON: must never be opened by tests", encoding="utf-8")
            env = dict(os.environ, CAREER_AGENT_CONFIG=str(poisoned))
            script = """
import os
import sys
from pathlib import Path
forbidden = Path(os.environ['CAREER_AGENT_CONFIG']).resolve()
def deny_user_config(event, args):
    if event == 'open' and isinstance(args[0], (str, bytes)) and Path(os.fsdecode(args[0])).resolve() == forbidden:
        raise AssertionError('Test runner read user configuration')
sys.addaudithook(deny_user_config)
import tests
from career_agent import contacts
from career_agent import settings
assert settings.CONFIG_PATH != forbidden
assert settings.CANDIDATE['name'] == 'Candidate'
assert settings.CONFIG_PATH.is_file()
assert settings.CONFIG_PATH.parent not in (settings.ROOT, settings.ROOT.parent)
print('isolated')
"""
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "isolated")
            self.assertEqual(result.stderr, "")
