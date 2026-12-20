import unittest

from python_anything import selftest


class SelftestTests(unittest.TestCase):
    def test_selftest_passes(self):
        result = selftest.run_selftest(fuzz_count=6, min_time=0.05, trials=3)
        details = "\n".join("%s: %s" % (c["name"], c["detail"]) for c in result["checks"])
        self.assertTrue(result["ok"], details)
        self.assertEqual(len(result["checks"]), 6)
        text = selftest.render_selftest(result)
        self.assertIn("selftest passed", text)
