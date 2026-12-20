from datetime import timedelta

from agent_memory import chat, digest
from agent_memory.storage import lock, read, sha
from .base import Case, response


class DigestTests(Case):
    def add(self, text="假数据一", when=None):
        return chat.append(self.cfg, "alpha", "User", text, when=when or self.now)

    def run_day(self, final=False, generate=None):
        return digest.dayjob(self.cfg, generate or self.generate, self.day, final=final)

    def test_increment_final_and_idempotence(self):
        path = self.add()
        self.assertTrue(self.run_day())
        state, _ = digest.previous(self.cfg, self.day)
        self.assertEqual(state["files"][path.name], [path.stat().st_size, sha(path.read_bytes())])
        self.assertFalse(self.run_day())
        self.add("追加 😀")
        self.assertTrue(self.run_day())
        self.assertNotIn("假数据一", self.prompts[-1])
        self.assertIn("追加 😀", self.prompts[-1])
        self.add("尾声")
        self.assertTrue(self.run_day(final=True))
        self.assertEqual(self.prompts[-1].count("## 话题"), 3)
        self.assertIn("尾声", self.prompts[-1])
        self.assertNotIn("追加 😀", self.prompts[-1])
        self.assertFalse(self.run_day(final=True))
        self.assertFalse(self.run_day())
        state, body = digest.previous(self.cfg, self.day)
        self.assertTrue(state["final"])
        self.assertEqual(body, response())
        self.assertTrue((self.cfg.state / f"{self.day}-summary.md.prev").exists())

    def test_changed_prefix_forces_rebuild(self):
        path = self.add()
        self.run_day()
        path.write_text(read(path).replace("一", "二"))
        self.run_day()
        self.assertIn("假数据二", self.prompts[-1])
        self.assertEqual(digest.previous(self.cfg, self.day)[1], response())

    def test_legacy_metadata_and_added_segment(self):
        path = self.add()
        self.run_day()
        summary = path.parent / "summary.md"
        summary.write_text(read(summary).replace("agent-memory", "cc-digest"))
        self.assertFalse(self.run_day())
        chat.append(self.cfg, "alpha", "User", "另起", fresh=True, when=self.now)
        self.run_day(generate=lambda p: response("alpha-2.md 11:30"))
        self.assertEqual(digest.previous(self.cfg, self.day)[1].count("## 话题"), 2)

    def test_template_language_and_headings(self):
        self.add()
        self.cfg.language = "English"
        self.cfg.headings = ["Topics", "Facts", "Pending"]
        self.cfg.text["digest"] = "{language} / {headings} / {task}\n"

        def generate(prompt):
            self.assertIn("English / ## Topics / ## Facts / ## Pending", prompt)
            return "## Topics\nalpha-1.md 11:30\n## Facts\nexample\n## Pending\nnone"

        self.assertTrue(self.run_day(generate=generate))

    def test_mask_before_and_after(self):
        self.add("PRIVATE-123")
        self.run_day(generate=lambda p: self.generate(p) + " PRIVATE-456")
        self.assertNotIn("PRIVATE-123", self.prompts[-1])
        self.assertIn("[已遮盖]", self.prompts[-1])
        self.assertNotIn("PRIVATE-456", digest.previous(self.cfg, self.day)[1])

    def test_retry_preserves_progress(self):
        path = self.add()
        self.run_day()
        old = read(path.parent / "summary.md")
        self.add("重试内容")
        for bad in ("", "bad", response("no source"), response("alpha-1.md"),
                    response(extra="x"*10000), response(extra="<!-- agent-memory {} -->")):
            with self.assertRaises(ValueError):
                self.run_day(generate=lambda p: bad)
            self.assertEqual(read(path.parent / "summary.md"), old)
        with self.assertRaises(TimeoutError):
            self.run_day(generate=lambda p: (_ for _ in ()).throw(TimeoutError()))
        self.assertEqual(read(path.parent / "summary.md"), old)
        self.run_day()
        self.assertIn("重试内容", self.prompts[-1])

    def test_lock_and_concurrent_final(self):
        self.add()
        with lock(self.cfg.state / f"{self.day}.lock"):
            with self.assertRaises(BlockingIOError):
                self.run_day()

        def racing(prompt):
            self.add("并发新增")
            return response()

        self.assertFalse(self.run_day(True, racing))
        self.assertEqual(digest.previous(self.cfg, self.day), ({}, ""))
        self.run_day(True)
        self.assertIn("并发新增", self.prompts[-1])

    def test_tick_idle_force_and_cutoff(self):
        self.add()
        def tick(minutes, force=False):
            digest.tick(self.cfg, self.generate, now=self.now + timedelta(minutes=minutes),
                        force=force)
        tick(29)
        self.assertEqual(len(self.prompts), 0)
        tick(30)
        self.assertEqual(len(self.prompts), 1)
        self.add("后续", self.now + timedelta(minutes=31))
        tick(32, True)
        self.assertEqual(len(self.prompts), 2)
        tick(16*60 + 29)
        self.assertEqual(len(self.prompts), 2)
        tick(16*60 + 30)
        self.assertEqual(len(self.prompts), 3)
        self.assertTrue(digest.previous(self.cfg, self.day)[0]["final"])

    def test_week_gate_stale_and_immutable(self):
        self.add()
        next_week = self.day + 7 * digest.DAY
        weekly = self.cfg.logs / "weekly/2030-W02.md"
        def week(fn):
            return digest.weekjob(self.cfg, fn, self.day, next_week)

        def generate(prompt):
            self.assertNotIn("假数据一", prompt)
            self.assertIn("2030-01-07/summary.md", prompt)
            return response("2030-01-07/summary.md")

        with self.assertRaises(ValueError):
            digest.weekjob(self.cfg, generate, self.day, self.day)
        with self.assertRaises(ValueError):
            digest.weekjob(self.cfg, generate, self.day + digest.DAY, next_week)
        self.run_day()
        self.assertFalse(week(generate))
        self.run_day(True)
        self.add("晚到")
        self.assertFalse(week(generate))
        self.run_day(True)
        self.assertFalse(week(lambda p: (self.add("再晚到"), generate(p))[1]))
        self.run_day(True)
        self.assertTrue(week(generate))
        self.assertIn("2030-W02", read(weekly))
        self.assertFalse(week(self.fail))

    def test_monday_four_and_delayed_tick(self):
        self.add()
        mon = self.now.replace(hour=4, minute=0) + 7 * digest.DAY
        def generate(prompt):
            if "2030-W02" in prompt:
                return response("2030-01-07/summary.md")
            return response()
        digest.tick(self.cfg, generate, now=mon - timedelta(minutes=1))
        self.assertFalse((self.cfg.logs / "weekly").exists())
        digest.tick(self.cfg, generate, now=mon)
        self.assertTrue((self.cfg.logs / "weekly/2030-W02.md").exists())
