import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from agent_memory import knowledge
from agent_memory.config import Config

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/multi-agent-cc-connect.toml"


def response(source="alpha-1.md 11:30", extra=""):
    return f"## 话题\n{source}\n## 新事实\n试验 {extra}\n## 待办变化\n无"


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="fake data ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "config.toml"
        self.file.write_bytes(EXAMPLE.read_bytes())
        self.cfg = Config(self.file)
        self.now = datetime(2030, 1, 7, 11, 30, tzinfo=self.cfg.zone)
        self.day = self.now.date()
        knowledge.initialize(self.cfg)
        knowledge.index(self.cfg)
        self.prompts = []

    def generate(self, prompt):
        self.prompts.append(prompt)
        return response()
