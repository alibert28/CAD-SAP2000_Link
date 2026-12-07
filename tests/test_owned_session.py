"""Contract tests for private SAP2000 sessions; mock COM, never contact Windows."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sw_sap_link.SAP2000 import sap_vivo as live
from sw_sap_link.SAP2000 import adapter


class FakeFile:
    def __init__(self):
        self.opened=[]
    def OpenFile(self, path):
        self.opened.append(path)
        return 0


class FakeSap:
    def __init__(self):
        self.SapModel=SimpleNamespace(File=FakeFile())
        self.exits=[]
    def ApplicationExit(self, save):
        self.exits.append(save)
        return 0


class OwnedSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sdb=Path(self.tmp.name)/'model.sdb'
        self.sdb.write_bytes(b'mock only')
        self.sap=FakeSap()
        self.patches=[patch.object(live.s,'start_sap',return_value=self.sap),
                      patch.object(live,'verify_active')]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_private_session_picks_correct_sdb_and_exits(self):
        with live.selected_sdb_session(self.sdb):
            self.assertIs(live.connect_sap(),self.sap)
        self.assertEqual(self.sap.SapModel.File.opened,[str(self.sdb.resolve())])
        self.assertEqual(self.sap.exits,[False])
        self.assertIsNone(live._own_session.get())

    def test_private_session_exits_on_error(self):
        with self.assertRaisesRegex(RuntimeError,'simulated'):
            with live.selected_sdb_session(self.sdb):
                raise RuntimeError('simulated')
        self.assertEqual(self.sap.exits,[False])
        self.assertIsNone(live._own_session.get())

    def test_private_session_exits_when_openfile_fails(self):
        self.sap.SapModel.File.OpenFile=lambda _: 18
        with self.assertRaisesRegex(RuntimeError,'File.OpenFile'):
            with live.selected_sdb_session(self.sdb):
                pass
        self.assertEqual(self.sap.exits,[False])

    def test_private_session_rejects_nested_and_wrong_file(self):
        with live.selected_sdb_session(self.sdb):
            with self.assertRaises(live.SyncBlocked):
                with live.selected_sdb_session(self.sdb):pass
        with self.assertRaises(live.SyncBlocked):
            with live.selected_sdb_session(self.sdb.with_suffix('.txt')):pass
        self.assertEqual(self.sap.exits,[False])

    def test_compare_uses_private_session(self):
        source=Path(self.tmp.name)/'source.sldprt';source.write_bytes(b'cad')
        with patch.object(live,'connect_sap',side_effect=live.SyncBlocked('No se pudo obtener un SapModel válido')), patch.object(adapter.v7,'validate_settings'), patch.object(adapter,'_compare_in_session',return_value={'ok':True}) as run:
            result=adapter.compare_open(source,self.sdb,('X','Y','Z'),True,0.01,None,lambda _:None)
        self.assertTrue(result['ok'])
        run.assert_called_once()
        self.assertEqual(self.sap.exits,[False])

    def test_apply_rejects_invalid_preview_without_starting_sap(self):
        with patch.object(live.s,'start_sap',side_effect=AssertionError('must not start')):
            with self.assertRaises(live.SyncBlocked):
                adapter.apply_open({'can_apply':False},Path('model.sldprt'),self.sdb,
                                   ('X','Y','Z'),True,0.01,None,lambda _:None)

    def test_apply_uses_private_session(self):
        source=Path(self.tmp.name)/'source.sldprt';source.write_bytes(b'cad')
        with patch.object(live,'connect_sap',side_effect=live.SyncBlocked('No se pudo obtener un SapModel válido')), patch.object(adapter.protect,'check_preflight'),patch.object(adapter,'_apply_in_session',return_value={'status':'ok'}) as run:
            outcome=adapter.apply_open({'can_apply':True,'session_mode':'privado'},source,self.sdb,
                ('X','Y','Z'),True,0.01,None,lambda _:None)
        self.assertEqual(outcome['status'],'ok')
        self.assertTrue(run.called)
        self.assertEqual(self.sap.exits,[False])


class OpenUserSessionTests(unittest.TestCase):
    setUp = OwnedSessionTests.setUp
    """The connected user's running SAP2000 must never be closed."""

    def test_open_sap_is_reused_without_start_or_exit(self):
        with patch.object(live, 'connect_sap', return_value=self.sap), \
             patch.object(live.s, 'start_sap', side_effect=AssertionError('no private process')):
            with live.session_for_sdb(self.sdb) as mode:
                self.assertEqual(mode, 'abierto')
                self.assertIs(live.connect_sap(), self.sap)
        self.assertEqual(self.sap.exits, [])
        self.assertEqual(self.sap.SapModel.File.opened, [])

    def test_wrong_active_model_is_read_privately_without_touching_user(self):
        user_sap=FakeSap()
        with patch.object(live, 'connect_sap', return_value=user_sap), \
             patch.object(live, 'verify_active', side_effect=lambda model, target:
                          (_ for _ in ()).throw(live.SyncBlocked('modelo diferente'))
                          if model is user_sap.SapModel else target):
            with live.session_for_sdb(self.sdb) as mode:
                self.assertEqual(mode, 'privado')
                self.assertIs(live._own_session.get(),self.sap)
        self.assertEqual(user_sap.exits, [])
        self.assertEqual(user_sap.SapModel.File.opened, [])
        self.assertEqual(self.sap.SapModel.File.opened,[str(self.sdb.resolve())])
        self.assertEqual(self.sap.exits, [False])

    def test_compare_different_active_sdb_uses_selected_private_sdb(self):
        user_sap=FakeSap()
        source=Path(self.tmp.name)/'source.sldprt'; source.write_bytes(b'cad')
        def verify(model, target):
            if model is user_sap.SapModel:
                raise live.SyncBlocked('Modelo activo diferente')
            return target
        with patch.object(live, 'connect_sap', return_value=user_sap), \
             patch.object(live, 'verify_active', side_effect=verify), \
             patch.object(adapter.v7, 'validate_settings'), \
             patch.object(adapter, '_compare_in_session',return_value={'can_apply':False}):
            preview=adapter.compare_open(source,self.sdb,('X','Y','Z'),True,0.01,None,lambda _:None)
        self.assertEqual(preview['session_mode'],'privado')
        self.assertEqual(self.sap.SapModel.File.opened,[str(self.sdb.resolve())])
        self.assertEqual(user_sap.SapModel.File.opened,[])
        self.assertEqual(user_sap.exits,[])
        self.assertEqual(self.sap.exits,[False])

    def test_privately_verified_model_remains_private_on_apply(self):
        user_sap=FakeSap()
        source=Path(self.tmp.name)/'source.sldprt'; source.write_bytes(b'cad')
        with patch.object(live, 'connect_sap', side_effect=AssertionError('private apply must not attach')), \
             patch.object(adapter.protect, 'check_preflight'), \
             patch.object(adapter, '_apply_in_session', return_value={'status':'ok'}) as run:
            result=adapter.apply_open({'can_apply':True,'session_mode':'privado'},source,self.sdb,
                ('X','Y','Z'),True,0.01,None,lambda _:None)
        self.assertEqual(result['status'],'ok')
        run.assert_called_once()
        self.assertEqual(self.sap.exits,[False])

    def test_live_mode_mismatch_still_blocks_apply(self):
        user_sap=FakeSap()
        with patch.object(live, 'connect_sap', return_value=user_sap), \
             patch.object(live, 'verify_active', side_effect=live.SyncBlocked('otro modelo')), \
             patch.object(live.s, 'start_sap', side_effect=AssertionError('no private start')):
            with self.assertRaisesRegex(live.SyncBlocked, 'cambió desde la verificación'):
                with live.session_for_sdb(self.sdb,expected_mode='abierto'): pass
        self.assertEqual(user_sap.exits, [])

    def test_private_preview_does_not_switch_to_matching_user_session(self):
        source=Path(self.tmp.name)/'source.sldprt'; source.write_bytes(b'cad')
        with patch.object(live, 'connect_sap', side_effect=AssertionError('should not attach')), \
             patch.object(adapter.protect, 'check_preflight'), \
             patch.object(adapter, '_apply_in_session', return_value={'status':'ok'}) as run:
            result=adapter.apply_open({'can_apply': True, 'session_mode':'privado'},
                                      source, self.sdb, ('X','Y','Z'), True, 0.01, None, lambda _:None)
        self.assertEqual(result['status'],'ok')
        run.assert_called_once()
        self.assertEqual(self.sap.exits,[False])

    def test_apply_against_matching_open_sap(self):
        source=Path(self.tmp.name)/'source.sldprt'; source.write_bytes(b'cad')
        with patch.object(live, 'connect_sap', return_value=self.sap), \
             patch.object(live.s, 'start_sap', side_effect=AssertionError('no private process')), \
             patch.object(adapter.protect, 'check_preflight'), \
             patch.object(adapter, '_apply_in_session', return_value={'status':'ok'}) as run:
            result=adapter.apply_open({'can_apply': True, 'session_mode':'abierto'},
                                      source,self.sdb,('X','Y','Z'),True,0.01,None,lambda _:None)
        self.assertEqual(result['status'],'ok')
        run.assert_called_once()
        self.assertEqual(self.sap.exits, [])

    def test_compare_tags_active_mode(self):
        source=Path(self.tmp.name)/'source.sldprt'; source.write_bytes(b'cad')
        with patch.object(live, 'connect_sap', return_value=self.sap), \
             patch.object(live.s, 'start_sap', side_effect=AssertionError('no private process')), \
             patch.object(adapter.v7,'validate_settings'), \
             patch.object(adapter,'_compare_in_session', return_value={'can_apply':True}):
            preview=adapter.compare_open(source,self.sdb,('X','Y','Z'),True,0.01,None,lambda _:None)
        self.assertEqual(preview['session_mode'],'abierto')
        self.assertEqual(self.sap.exits, [])

if __name__=='__main__':unittest.main()
