import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from research_workflow import prepare
from independent_cli import sha256


class RetainedDrawingTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.src=self.base/'drawing.dxf'
        self.src.write_bytes(b'identity fixture')
        self.digest=sha256(self.src)
        self.cache=self.base/'cache'
        self.cache.mkdir()
        (self.cache/(self.digest+'.dxf')).write_bytes(self.src.read_bytes())
        self.row=dict(file=self.src.name,source_sha256=self.digest,dxf_sha256=self.digest)

    def run_cache(self,rows):
        (self.cache/'conversion.json').write_text(json.dumps(rows))
        return prepare(self.src,self.cache,None,self.base/'out')

    def test_exact_file(self):
        self.assertEqual(self.run_cache([self.row])[2],[self.row])

    def test_changed_drawing(self):
        self.src.write_bytes(b'another revision')
        with self.assertRaisesRegex(ValueError,'整套输入'):
            self.run_cache([self.row])

    def test_changed_conversion(self):
        (self.cache/(self.digest+'.dxf')).write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'回执'):
            self.run_cache([self.row])

    def test_omitted_drawing(self):
        with self.assertRaisesRegex(ValueError,'整套输入'):
            self.run_cache([])
