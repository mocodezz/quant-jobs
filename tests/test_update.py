import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import update

SOURCE = {"firm": "Acme", "system": "greenhouse", "board": "acme"}


def job(n):
    return {"id": f"greenhouse:acme:{n}", "firm": "Acme", "title": f"Trader {n}", "url": "https://x"}


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.saved, self.status, self.tick = {}, {}, 0

    def check(self, *ids, fail=False):
        def fetcher(_):
            if fail:
                raise TimeoutError("down")
            return [job(n) for n in ids]
        self.tick += 1
        self.status = update.run([SOURCE], self.saved, self.status, f"t{self.tick}", fetcher)

    def closed(self, n):
        return self.saved[f"greenhouse:acme:{n}"]["closed"]

    def test_closes_after_two_misses_dated_to_the_first(self):
        self.check(1, 2)
        self.check(1)
        self.assertIsNone(self.closed(2))
        self.check(1)
        self.assertEqual(self.closed(2), "t2")
        self.assertIsNone(self.closed(1))

    def test_failed_checks_never_close(self):
        self.check(1)
        for _ in range(5):
            self.check(fail=True)
        self.assertIsNone(self.closed(1))
        self.assertFalse(self.status["firms"]["Acme"]["ok"])
        self.assertEqual(self.status["firms"]["Acme"]["checked"], "t1")

    def test_one_miss_then_back_resets(self):
        self.check(1, 2)
        self.check(1)
        self.check(1, 2)
        self.check(1)
        self.assertIsNone(self.closed(2))

    def test_reopens_and_keeps_first_seen(self):
        self.check(1, 2)
        self.check(1)
        self.check(1)
        self.check(1, 2)
        self.assertIsNone(self.closed(2))
        self.assertEqual(self.saved["greenhouse:acme:2"]["first_seen"], "t1")

    def test_sudden_empty_feed_is_a_failure(self):
        self.check(*range(6))
        self.check()
        self.check()
        self.assertIsNone(self.closed(0))


class Parsing(unittest.TestCase):
    def test_incomplete_greenhouse_feed_is_rejected(self):
        with self.assertRaises(ValueError):
            update.parse(SOURCE, {"jobs": [], "meta": {"total": 3}})

    def test_lookalike_letters(self):
        self.assertEqual("ꓟachine ꓡearning ꓣesearcher".translate(update.LOOKALIKES), "Machine Learning Researcher")

    def test_firm_labels_fill_in_vague_titles(self):
        for title, tags, level in [
            ("Quantitative Trader", "Summer Internship", "Internship"),
            ("Quantitative Trader", "Full-Time: New Grad", "Graduate"),
            ("Quantitative Trader", "Full-Time: Experienced", "Experienced"),
            ("QT Connect 2027 - US", "Early Engagement", "Events and sign-ups"),
            ("Campus Recruiter", "Campus", "Experienced"),
        ]:
            with self.subTest(title=title, tags=tags):
                self.assertEqual(update.level_of(title, tags), level)

    def test_labels(self):
        for title, area, level in [
            ("Campus Quantitative Trader (Intern)", "Trading", "Internship"),
            ("2027 Quantitative Researcher Graduate (DV Equities)", "Quant research", "Graduate"),
            ("C++ Quant Developer", "Engineering", "Experienced"),
            ("Algorithm Developer (Quant Research & Trading) – 2027 Grads", "Quant research", "Graduate"),
            ("Machine Learning Researcher", "Data and machine learning", "Experienced"),
            ("Campus Recruiter", "Other", "Experienced"),
            ("Talent Pool: Graduate Quantitative Trader", "Trading", "Events and sign-ups"),
            ("2027 PhD Summer Associate, Machine Learning Research", "Data and machine learning", "Internship"),
            ("Quantitative Trader/Researcher - 2027", "Trading", "Graduate"),
            ("Trading Sneak Peek Program: May 2027", "Trading", "Events and sign-ups"),
            ("Internal Auditor", "Other", "Experienced"),
        ]:
            with self.subTest(title):
                self.assertEqual((update.area_of(title), update.level_of(title)), (area, level))


if __name__ == "__main__":
    unittest.main()
