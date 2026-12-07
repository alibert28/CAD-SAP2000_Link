"""Regresiones: instancias OAPI ocultas, vínculo de archivo y cierre seguro."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sw_sap_link.gui import app
from sw_sap_link.SAP2000 import sap_vivo as live
from sw_sap_link.SW import conversor_croquis3d_sap2000 as converter


class FakeModel:
    def __init__(self):
        self.opened=[]
        self.File=SimpleNamespace(NewBlank=lambda:0,Save=lambda _:0,
                                  OpenFile=lambda target: self.opened.append(target) or 0)
        self.InitializeNewModel=lambda _:0
        self.SetPresentUnits=lambda _:0
        self.PointObj=SimpleNamespace(AddCartesian=lambda *args:('P1',0))
        self.FrameObj=SimpleNamespace(AddByPoint=lambda *args:0)


class FakeSap:
    def __init__(self):
        self.SapModel=FakeModel()
        self.closed=[]

    def ApplicationExit(self, save):
        self.closed.append(save)
        return 0


class InitialSdbLifecycleTests(unittest.TestCase):
    def test_default_import_closes_private_sap(self):
        sap=FakeSap()
        with patch.object(converter.sys,'platform','win32'), \
             patch('sw_sap_link.SAP2000.session.start_private',return_value=sap):
            converter.write_sdb(Path('example.sdb'),[],[],lambda _:None)
        self.assertEqual(sap.closed,[False])

    def test_link_callback_runs_in_owned_session_and_cleanup_always_happens(self):
        sap=FakeSap()
        def callback(_):
            self.assertIs(live.connect_sap(),sap)
        with patch.object(converter.sys,'platform','win32'), \
             patch('sw_sap_link.SAP2000.session.start_private',return_value=sap):
            converter.write_sdb(Path('example.sdb'),[],[],lambda _:None,after_save=callback)
        self.assertEqual(sap.closed,[False])
        self.assertIsNone(live._own_session.get())

    def test_failed_callback_still_closes_private_sap(self):
        sap=FakeSap()
        def callback(_): raise ValueError('vínculo falló')
        with patch.object(converter.sys,'platform','win32'), \
             patch('sw_sap_link.SAP2000.session.start_private',return_value=sap):
            with self.assertRaisesRegex(ValueError,'vínculo falló'):
                converter.write_sdb(Path('example.sdb'),[],[],lambda _:None,after_save=callback)
        self.assertEqual(sap.closed,[False])
        self.assertIsNone(live._own_session.get())

    def test_failed_close_is_reported_not_silent(self):
        sap=FakeSap()
        sap.ApplicationExit=lambda _:9
        log=[]
        with patch.object(converter.sys,'platform','win32'), \
             patch('sw_sap_link.SAP2000.session.start_private',return_value=sap):
            with self.assertRaisesRegex(RuntimeError,'no se pudo cerrar'):
                converter.write_sdb(Path('example.sdb'),[],[],log.append)
        self.assertTrue(any('AVISO' in line for line in log))


class FileLinkTests(unittest.TestCase):
    def test_same_filename_different_folder_does_not_attach_user_model(self):
        # Reproduce la captura: ambas rutas terminan en ESTRUCTURA.sdb,
        # pero apuntan a carpetas distintas. Nunca editar ni cerrar el activo.
        with tempfile.TemporaryDirectory() as folder:
            selected=Path(folder)/'PROYECTOS-2026'/'ESTRUCTURA.sdb'
            selected.parent.mkdir(parents=True)
            selected.write_bytes(b'sdb')
            active=Path(folder)/'Desktop'/'ESTRUCTURA.sdb'
            active.parent.mkdir(parents=True)
            active.write_bytes(b'old sdb')
            user=FakeSap();private=FakeSap()
            def connect():
                return live._own_session.get() or user
            def verify(model, target):
                if model is user.SapModel:
                    raise live.SyncBlocked(f'Activo: {active}\nEsperado: {target}')
                self.assertIs(model,private.SapModel)
                return target
            with patch.object(live,'connect_sap',side_effect=connect), \
                 patch.object(live,'verify_active',side_effect=verify), \
                 patch.object(live.s,'start_sap',return_value=private):
                with live.session_for_sdb(selected) as mode:
                    self.assertEqual(mode,'privado')
                    self.assertIs(live.connect_sap(),private)
            self.assertEqual(user.closed,[])
            self.assertEqual(user.SapModel.opened,[])
            self.assertEqual(private.SapModel.opened,[str(selected.resolve())])
            self.assertEqual(private.closed,[False])

    def test_link_command_uses_selected_sdb_session(self):
        with tempfile.TemporaryDirectory() as folder:
            sw=Path(folder)/'test.sldprt';sw.write_bytes(b'cad')
            sdb=Path(folder)/'test.sdb';sdb.write_bytes(b'sdb')
            win=app.Window.__new__(app.Window)
            cfg=(sw,sdb,('-Z','-X','Y'),True,0.01)
            win._config=lambda: cfg
            queue=[]
            win._task=lambda kind,work:queue.append((kind,work))
            user_active=FakeSap()
            private=FakeSap()
            class FakeContext:
                def __init__(self): self.calls=[]
                def __call__(self, target, *, progress=None):
                    from contextlib import contextmanager
                    @contextmanager
                    def ctx():
                        self.calls.append(target)
                        token=live._own_session.set(private)
                        try: yield 'privado'
                        finally: live._own_session.reset(token)
                    return ctx()
            ctxt=FakeContext()
            def link(*args,**kwargs):
                self.assertIs(live.connect_sap(),private)
                self.assertEqual(args[:2],(sw,sdb))
                return {'link': 'ok'}
            with patch.object(app.saved_options,'load_link_options',return_value=None), \
                 patch.object(live,'session_for_sdb',ctxt), \
                 patch.object(app.sync,'link_open',side_effect=link), \
                 patch.object(live,'connect_sap',side_effect=lambda:live._own_session.get() or user_active):
                win._link()
                self.assertEqual(queue[0][0],'link')
                self.assertEqual(queue[0][1](lambda _:None, lambda _:None),{'link':'ok'})
            self.assertEqual(ctxt.calls,[sdb])
            self.assertEqual(user_active.closed,[])
            self.assertIsNone(live._own_session.get())


if __name__=='__main__': unittest.main()
