"""Pruebas de ciclo de vida OAPI privadas sin Windows ni SAP2000 real."""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from sw_sap_link.SAP2000 import session


class PrivateSapSessionTests(unittest.TestCase):
    def prepare(self, result=0, start_error=None):
        sap = MagicMock()
        sap.ApplicationStart.return_value = result
        if start_error:
            sap.ApplicationStart.side_effect = start_error
        sap.ApplicationExit.return_value = 0
        helper = MagicMock()
        helper.CreateObjectProgID.return_value = sap
        client = MagicMock()
        client.CreateObject.return_value = helper
        modules = {'comtypes': SimpleNamespace(client=client),
                   'comtypes.client': client}
        return sap, helper, client, modules

    def test_hidden_start_and_owned_cleanup(self):
        sap, helper, client, modules = self.prepare()
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, modules):
            with session.private_session() as connected:
                self.assertIs(connected, sap)
                sap.ApplicationExit.assert_not_called()
        sap.ApplicationStart.assert_called_once_with(6, False, '')
        sap.ApplicationExit.assert_called_once_with(False)
        helper.CreateObjectProgID.assert_called_once_with('CSI.SAP2000.API.SapObject')

    def test_close_when_operation_raises(self):
        sap, _, _, modules = self.prepare()
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, modules):
            with self.assertRaisesRegex(ValueError, 'simulado'):
                with session.private_session():
                    raise ValueError('simulado')
        sap.ApplicationExit.assert_called_once_with(False)

    def test_no_visible_fallback_when_signature_incompatible(self):
        sap, _, _, modules = self.prepare(start_error=TypeError('signature'))
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, modules):
            with self.assertRaises(session.HiddenStartupUnavailable):
                session.start_private()
        sap.ApplicationStart.assert_called_once_with(6, False, '')
        sap.ApplicationExit.assert_called_once_with(False)

    def test_failed_start_cleans_created_reference(self):
        sap, _, _, modules = self.prepare(result=5)
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, modules):
            with self.assertRaisesRegex(RuntimeError, 'código 5'):
                session.start_private()
        sap.ApplicationExit.assert_called_once_with(False)

    def test_cleanup_error_logged_and_not_masking_operation_error(self):
        sap, _, _, modules = self.prepare()
        sap.ApplicationExit.side_effect = RuntimeError('bloqueado')
        logs=[]
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, modules):
            with self.assertRaisesRegex(ValueError, 'operación'):
                with session.private_session(log=logs.append):
                    raise ValueError('operación')
        self.assertIn('bloqueado', logs[0])

    def test_non_windows_does_not_attempt_com(self):
        with patch.object(sys, 'platform', 'linux'):
            with self.assertRaisesRegex(RuntimeError, 'Windows'):
                session.start_private()


if __name__ == '__main__':
    unittest.main()
