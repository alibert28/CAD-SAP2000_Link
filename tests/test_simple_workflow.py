"""Regression tests for simplified single-button UX."""
from pathlib import Path
import unittest
from unittest.mock import patch
from sw_sap_link.gui.app import Window

class SingleActionTests(unittest.TestCase):
    def test_main_action_starts_read_only_compare(self):
        app=object.__new__(Window)
        app.busy=False
        with patch.object(app,'_compare') as compare:
            app._sync_start()
            compare.assert_called_once_with()

    def test_main_action_ignores_busy(self):
        app=object.__new__(Window)
        app.busy=True
        with patch.object(app,'_compare') as compare:
            app._sync_start()
            compare.assert_not_called()

    def test_primary_labels_are_short_and_stable(self):
        content=(Path(__file__).parents[1]/'src/sw_sap_link/gui/app.py').read_text(encoding='utf-8')
        self.assertIn("text='Sincronizar',command=self._sync_start",content)
        self.assertIn("text='Verificar',command=self._verify_start",content)
        self.assertIn("text='Crear vínculo',command=self._link",content)
        self.assertNotIn("text='Comparar geometría',command=self._compare",content)
        self.assertNotIn("text='Sincronizar cambios',command=self._sync_start",content)

    def test_hidden_solids_reads_without_activating_user_session(self):
        content=(Path(__file__).parents[1]/'src/sw_sap_link/SW/session.py').read_text(encoding='utf-8')
        self.assertIn("DispatchEx('SldWorks.Application')",content)
        self.assertIn('sw.Visible = False',content)
        self.assertIn('if owned and sw is not None:',content)

if __name__=='__main__': unittest.main()
