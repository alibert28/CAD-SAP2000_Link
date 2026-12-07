"""Regression checks: absence of an initial SDB is an expected workflow state."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from sw_sap_link.gui.status import evaluate

class InitialPresentationTests(unittest.TestCase):
    def test_empty_startup_has_no_errors(self):
        dashboard=evaluate('', '')
        self.assertEqual(dashboard.source.kind, 'unknown')
        self.assertEqual(dashboard.sdb.kind, 'unknown')
        self.assertEqual(dashboard.action, 'Seleccionar archivo CAD')

    def test_new_sldprt_and_proposed_sdb_is_not_error(self):
        with TemporaryDirectory() as d:
            source=Path(d)/'estructura.sldprt'; source.write_bytes(b'CAD')
            dashboard=evaluate(str(source), str(source.with_suffix('.sdb')))
            self.assertEqual(dashboard.sdb.kind, 'missing')
            self.assertEqual(dashboard.action, 'Crear SDB inicial')

    def test_missing_selected_cad_is_an_actual_problem(self):
        with TemporaryDirectory() as d:
            source=Path(d)/'missing.sldprt'
            dashboard=evaluate(str(source),'')
            self.assertEqual(dashboard.source.kind, 'error')

if __name__=='__main__': unittest.main()
