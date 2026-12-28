"""Public artifact and publisher independence; no network and no live credentials."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from build_portable import export


class PortableTest(unittest.TestCase):
    def test_exact_archive_and_static_routes(self):
        raw = (ROOT / 'data/editions.json').read_bytes()
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / 'site'
            export(ROOT / 'data/editions.json', out)
            self.assertEqual((out / 'data/editions.json').read_bytes(), raw)
            for path in ['index.html', 'sources/index.html', 'dispatches.html', 'reader-data/feed-index.json']:
                self.assertTrue((out / path).is_file(), path)
            for edition in json.loads(raw)['editions']:
                self.assertTrue((out / 'editions' / (edition['date'] + '.html')).is_file())
                if edition.get('source_links'):
                    self.assertTrue((out / 'sources' / (edition['date'] + '.html')).is_file())
            forbidden = {'.cache', '.git', '.openai', 'edition-shortlist.json'}
            self.assertFalse(any(forbidden.intersection(p.relative_to(out).parts) for p in out.rglob('*')))
            with self.assertRaisesRegex(ValueError, 'fresh output'):
                export(ROOT / 'data/editions.json', out)
