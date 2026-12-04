"""自测入口：python -I tests/run_tests.py

隔离模式（-I）不读 PYTHONPATH、不自动加入脚本目录，
所以这里显式加入依赖目录（本机无 pip 时指向 /tmp/pylibs）和项目根。
Docker/CI 中 Flask 在标准 site-packages，KNIT_VENDOR_LIBS 可留空。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
vendor = os.environ.get("KNIT_VENDOR_LIBS", "/tmp/pylibs")
for path in (vendor, ROOT, os.path.join(ROOT, "tests")):
    if os.path.isdir(path) and path not in sys.path:
        sys.path.insert(0, path)

if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName("test_app")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
