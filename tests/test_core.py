from datetime import timedelta

from agent_memory import chat, knowledge, snapshot
from agent_memory.storage import atomic, read, sha
from .base import Case


class CoreTests(Case):
    def test_index_recursive_invalid_and_seed(self):
        path = self.cfg.knowledge / "nested/topic.md"
        atomic(path, "---\ndescription: 样例\nread_when: 测试时\nupdated: 2030-01-01\n---\n内容")
        knowledge.index(self.cfg)
        target = self.cfg.knowledge / "index.md"
        old = read(target)
        self.assertIn("nested/topic.md：样例｜测试时（2030-01-01）", old)
        for bad in ("oops", read(path).replace("测试时", ""), read(path).replace("01-01", "25-32")):
            path.write_text(bad)
            with self.assertRaises(ValueError):
                knowledge.index(self.cfg)
            self.assertEqual(read(target), old)
        self.cfg.rules.write_text("Custom")
        knowledge.initialize(self.cfg)
        self.assertEqual(read(self.cfg.rules), "Custom")

    def test_segment_boundaries_and_cross_day(self):
        def add(when, fresh=False):
            return chat.append(self.cfg, "channel_2", "User", "example", when=when, fresh=fresh)
        a = add(self.now)
        self.assertEqual(a, add(self.now))
        b = add(self.now, True)
        self.assertEqual(b.name, "channel_2-2.md")
        self.assertIn("新段", read(b))
        c = add(self.now + timedelta(days=1))
        self.assertIn(f"{self.day}/{b.name}", read(c))
        self.assertNotIn("继续", read(add(self.now + timedelta(days=2), True)))
        with self.assertRaises(ValueError):
            chat.append(self.cfg, "../bad", "User", "example")

    def test_window_checksum_and_mask(self):
        cfg = self.cfg
        daily = cfg.logs / str(self.day) / "summary.md"
        atomic(daily, "<!-- agent-memory {} -->\n开头 PRIVATE-123" + "日" * 5000 + "日尾")
        atomic(cfg.logs / str(self.day - timedelta(days=6)) / "summary.md", "短条目")
        atomic(cfg.logs / str(self.day - timedelta(days=7)) / "summary.md", "过期")
        for n in (0, 1, 8, 9):
            w = (self.day - timedelta(weeks=n)).strftime("%G-W%V")
            atomic(cfg.logs / "weekly" / f"{w}.md", f"周次{n}" + "周"*5000 + "周尾")
        cfg.budget["snapshot"] = 1200
        text = snapshot.snapshot(cfg, self.day)
        self.assertLessEqual(len(text), 1200)
        for expected in ("开头", "日尾", "短条目", "周次1", "周次8", "周尾", "已遮盖", "已截取"):
            self.assertIn(expected, text)
        for bad in ("PRIVATE", "agent-memory", "过期", "周次0", "周次9"):
            self.assertNotIn(bad, text)
        body, footer = text.rsplit("【", 1)
        self.assertEqual(footer, "共享记忆结束·" + sha(body.encode())[:10] + "】\n")
        self.assertGreater(text.count("日"), text.count("周") // 2)

    def test_budget_boundaries(self):
        cfg = self.cfg
        cfg.budget.update(days=2, weeks=0)
        for n in range(2):
            atomic(cfg.logs / str(self.day - timedelta(days=n)) / "summary.md", "测" * 1000)
        for limit in range(128, 700, 7):
            cfg.budget["snapshot"] = limit
            text = snapshot.snapshot(cfg, self.day)
            self.assertLessEqual(len(text), limit)
            self.assertIn(cfg.text["cut"], text)
            self.assertTrue(text.endswith("】\n"))

    def test_never_clip_rules(self):
        self.cfg.budget["snapshot"] = 128
        text = snapshot.snapshot(self.cfg)
        self.assertLessEqual(len(text), 128)
        self.assertTrue(text.startswith(read(self.cfg.rules).strip()))
        self.cfg.rules.write_text("长" * 129)
        with self.assertRaises(ValueError):
            snapshot.snapshot(self.cfg)

    def test_prompts_and_staging(self):
        cfg = self.cfg
        atomic(cfg.logs / str(cfg.now().date()) / "summary.md", "历史条目")
        snapshot.build(cfg)
        self.assertIn("历史条目", read(cfg.output / "recent.md"))
        for key, agent in cfg.agents.items():
            text = read(cfg.output / key / "prompt.md")
            self.assertIn(agent["name"], text)
            self.assertLess(text.index(read(cfg.rules).strip()), text.index(agent["name"]))
            self.assertNotIn("历史条目", text)
            self.assertEqual("recent.md" in text, key == "c")
        self.cfg.common.write_text("")
        with self.assertRaises(ValueError):
            snapshot.build(cfg)
