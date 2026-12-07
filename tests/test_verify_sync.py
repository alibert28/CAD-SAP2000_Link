"""Verification is read-only and is responsible for populating model views."""
import unittest
from unittest.mock import patch
from pathlib import Path
from sw_sap_link.gui.app import Window

class VerificationWorkflowTests(unittest.TestCase):
    def test_verify_is_separate_from_sync(self):
        instance=object.__new__(Window)
        instance.busy=False
        with patch.object(instance,'_compare') as compare:
            instance._verify_start()
            self.assertEqual(instance._comparison_action,'verify')
            compare.assert_called_once_with()
            instance._sync_start()
            self.assertEqual(instance._comparison_action,'sync')
            self.assertEqual(compare.call_count,2)

    def test_no_action_when_busy(self):
        instance=object.__new__(Window)
        instance.busy=True
        with patch.object(instance,'_compare') as compare:
            instance._verify_start()
            instance._sync_start()
            compare.assert_not_called()

    def test_verify_populates_structure_and_preserves_user_filter(self):
        source=(Path(__file__).resolve().parents[1]/'src/sw_sap_link/gui/app.py').read_text(encoding='utf-8')
        self.assertIn("if action=='verify':",source)
        self.assertIn('self._save_structure(automatic=True)',source)
        compare_handler=source.split("elif kind=='compare':",1)[1].split("elif kind=='apply':",1)[0]
        self.assertNotIn('self.only_changes.set(False)',compare_handler)
        self.assertNotIn('self.show_all.set(True)',compare_handler)
        self.assertIn("if action=='sync':",source)
        self.assertIn('self.root.after(50,self._apply)',source)

    def test_selection_does_not_read_model(self):
        source=(Path(__file__).resolve().parents[1]/'src/sw_sap_link/gui/app.py').read_text(encoding='utf-8')
        start=source.index('    def _browse_sw(self):')
        end=source.index('    def _browse_sdb(self):')
        self.assertNotIn('_compare(',source[start:end])
        self.assertNotIn('_save_structure(',source[start:end])

if __name__=='__main__': unittest.main()
