"""Regresión: creación+vínculo reutilizan la instancia recién creada."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from sw_sap_link.gui import app
from sw_sap_link.SAP2000 import sap_vivo as live
from sw_sap_link.gui import status as ps


class InitialCreationTests(unittest.TestCase):
    def _run_create(self, link_raises=False):
        with tempfile.TemporaryDirectory() as folder:
            cad=Path(folder)/'sample.sldprt'
            cad.write_bytes(b'CAD')
            sdb=Path(folder)/'sample.sdb'
            window=app.Window.__new__(app.Window)
            window._config=lambda: (cad,sdb,('-Z','-X','Y'),True,0.01)
            window.axis_mode=type('V',(),{'get':lambda self:app.core.AXIS_SW})()
            window.axis_x=type('V',(),{'get':lambda self:'-Z'})()
            window.axis_y=type('V',(),{'get':lambda self:'-X'})()
            window.axis_z=type('V',(),{'get':lambda self:'Y'})()
            queued=[]
            window._task=lambda kind, work:queued.append((kind,work))
            private_sap=object()
            def fake_convert(*args,after_save=None,**kwargs):
                self.assertIsNotNone(after_save)
                self.assertIs(kwargs.get('close_after'), True)
                self.assertEqual(args[0],cad)
                self.assertEqual(args[1],sdb)
                sdb.write_bytes(b'SDB')
                token=live._own_session.set(private_sap)
                try:after_save(sdb)
                finally:live._own_session.reset(token)
                return 25,25
            def fake_link(*args,**kwargs):
                self.assertIs(live.connect_sap(), private_sap)
                self.assertEqual(args[:2],(cad,sdb))
                if link_raises:raise RuntimeError('Fallo de coincidencia geométrica')
                return {'link':str(sdb.with_suffix('.cadlink.json'))}
            with patch.object(app.core,'convert',side_effect=fake_convert),\
                 patch.object(app.sync,'link_open',side_effect=fake_link):
                window._init_project()
                self.assertEqual(queued[0][0],'project_init')
                result=queued[0][1](lambda _:None,lambda _:None)
            self.assertTrue(sdb.exists())
            self.assertEqual(result['linked'],not link_raises)
            if link_raises:self.assertIn('Fallo de coincidencia',result['reason'])

    def test_created_sdb_linked_through_own_private_session(self):
        self._run_create()

    def test_failed_link_keeps_created_sdb_and_returns_reason(self):
        self._run_create(link_raises=True)


class StatusNotificationTests(unittest.TestCase):
    def test_missing_sdb_shows_first_use_not_error(self):
        with tempfile.TemporaryDirectory() as folder:
            cad=Path(folder)/'a.sldprt';cad.write_bytes(b'CAD')
            state=ps.evaluate(str(cad),str(Path(folder)/'a.sdb'))
            text=app.Window._state_notification(state)
            self.assertEqual(text,'SDB pendiente')

    def test_existing_sdb_without_link_shows_link_pending(self):
        with tempfile.TemporaryDirectory() as folder:
            cad=Path(folder)/'a.sldprt';cad.write_bytes(b'CAD')
            sdb=Path(folder)/'a.sdb';sdb.write_bytes(b'SDB')
            text=app.Window._state_notification(ps.evaluate(str(cad),str(sdb)))
            self.assertEqual(text,'Vínculo pendiente')

    def test_progress_is_reserved_before_expanding_tabs(self):
        src=Path(app.__file__).read_text(encoding='utf-8')
        self.assertLess(src.index("progress_box.pack(side='bottom'"),
                        src.index('self.main_tabs=ttk.Notebook(frame)'))
        self.assertIn('textvariable=self.activity_status',src)

if __name__=='__main__':unittest.main()
