"""v0.4.0 editor/stand-alone integration boundary regression tests."""
import pathlib
import unittest
from backend.circuit import normalize, qasm2

ROOT = pathlib.Path(__file__).resolve().parents[1]

class V040SmokeTests(unittest.TestCase):
    def test_nav_and_ribbon(self):
        html = (ROOT/'frontend/index.html').read_text(encoding='utf-8')
        js = (ROOT/'frontend/app.js').read_text(encoding='utf-8')
        self.assertIn('id="gate-ribbon-palette"', html)
        self.assertIn('id="ribbon-scroll"', html)
        self.assertIn('data-section="controlled"', html)
        self.assertIn("function setPaletteSection(section)", js)
        self.assertIn('id="page-expert"', html)
        self.assertIn('id="swap-control-target"', html)
        self.assertIn('id="download-qasm"', html)
    def test_control_target_orders_are_exported(self):
        for control,target in [(0,2),(2,0),(1,0)]:
            c=normalize({'qubits':3,'columns':8,'gates':[{'type':'cx','row':control,'target':target,'col':0}]})
            self.assertIn(f'cx q[{control}],q[{target}];', qasm2(c))
    def test_same_wire_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize({'qubits':3,'gates':[{'type':'cy','row':1,'target':1,'col':0}]})
    def test_export_is_not_queued(self):
        js=(ROOT/'frontend/app.js').read_text()
        html=(ROOT/'frontend/index.html').read_text()
        self.assertIn('a.download=filename',js)
        self.assertIn('localQasmFilename()',js)
        self.assertIn('id="send-to-setup" class="button" disabled',html)
        self.assertIn('NOT CONNECTED',html)
    def test_version_consistency(self):
        from backend.circuit import VERSION
        self.assertEqual((ROOT/'VERSION').read_text().strip(),VERSION)
        self.assertIn(f'v{VERSION}',(ROOT/'frontend/index.html').read_text())

if __name__=='__main__':unittest.main()
