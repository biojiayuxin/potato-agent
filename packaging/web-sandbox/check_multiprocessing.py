"""Run with python3 in a web terminal and in a job submitted from that terminal."""

import multiprocessing as mp
import os
import secrets
import unittest
from pathlib import Path


class WebMultiprocessingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if Path("/proc/self/attr/current").read_text().strip() != "potato-web-task (enforce)":
            raise RuntimeError("Run inside an enforced web task")

    def test_value(self):
        value = mp.Value("i", 41)
        with value.get_lock():
            value.value += 1
        self.assertEqual(value.value, 42)

    def test_lock(self):
        lock = mp.Lock()
        with lock:
            self.assertFalse(lock.acquire(block=False))
        self.assertTrue(lock.acquire(block=False))
        lock.release()

    def test_pool(self):
        with mp.Pool(2) as pool:
            result = pool.map_async(abs, [-2, 3])
            self.assertEqual(result.get(timeout=15), [2, 3])

    def test_unrelated_links_denied(self):
        shm = Path("/dev/shm")
        for source_prefix, link_prefix in (("sem.", "other-"), ("other-", "sem.mp-")):
            source = shm / (source_prefix + secrets.token_hex(3))
            link = shm / (link_prefix + secrets.token_hex(4))
            with self.subTest(source=source_prefix, link=link_prefix):
                source.touch(mode=0o600, exist_ok=False)
                self.addCleanup(source.unlink)
                with self.assertRaises(PermissionError):
                    os.link(source, link)
                    self.addCleanup(link.unlink)


if __name__ == "__main__":
    unittest.main(verbosity=2)
