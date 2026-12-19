import unittest
from scripts.prepare_v1281_code_candidate import allowed

class Candidate(unittest.TestCase):
    def test_allowlist(self):
        for p in ('README.md','LICENSE','requirements.txt','.gitignore','scripts/a.py','tests/test_a.py','docs/guide.md'):
            self.assertTrue(allowed(p))
        for p in ('dataset/data.csv','dataset/derived.parquet','disparity.ipynb','results/a.py',
                  'docs/results.csv','docs/private.json','scripts/a.sqlite','scripts/../dataset/a.py',
                  '.git/config','/scripts/a.py','scripts/.hidden/a.py'):
            self.assertFalse(allowed(p))
