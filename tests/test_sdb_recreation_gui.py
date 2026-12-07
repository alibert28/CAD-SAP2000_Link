"""SDB existing/new safeguards. Tests Tk widgets when a display is available."""
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch
from sw_sap_link.gui.app import Window


class SdbGuiSafetyTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root=tk.Tk()
        except tk.TclError:
            self.skipTest('Tk display is unavailable (run under xvfb-run on Linux).')
        self.window=Window(self.root)
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.root.destroy)
        self.cad=Path(self.temp.name)/'testing.sldprt'
        self.cad.write_bytes(b'CAD stub for interface state only')
        self.sdb=Path(self.temp.name)/'testing.sdb'
        self.window.source.set(str(self.cad))
        self.window.sdb.set(str(self.sdb))
        self.root.update()

    def test_missing_sdb_is_editable_and_offers_create_without_checkbox(self):
        w=self.window
        self.assertEqual(str(w.sdb_entry.cget('state')),'normal')
        self.assertEqual(str(w.b_init.cget('text')),'Crear SDB inicial')
        self.assertEqual(str(w.b_init.cget('state')),'normal')
        self.assertFalse(w.recreate_line.winfo_manager())

    def test_existing_sdb_is_readonly_and_requires_checkbox(self):
        w=self.window
        self.sdb.write_bytes(b'existing model stub')
        w._refresh_dashboard();self.root.update()
        self.assertEqual(str(w.sdb_entry.cget('state')),'readonly')
        self.assertEqual(str(w.sdb_browse_button.cget('state')),'disabled')
        self.assertEqual(str(w.b_init.cget('text')),'Crear SDB inicial')
        self.assertEqual(str(w.b_init.cget('state')),'disabled')
        self.assertTrue(w.recreate_line.winfo_manager())
        w.allow_recreate.set(True)
        w._buttons()
        self.assertEqual(str(w.b_init.cget('text')),'Recrear SDB')
        self.assertEqual(str(w.b_init.cget('state')),'normal')
        w._file_changed()
        self.assertFalse(w.allow_recreate.get())

    def test_changing_sdb_rejects_different_association(self):
        w=self.window
        target=Path(self.temp.name)/'other.sdb'
        target.write_bytes(b'other')
        with patch('sw_sap_link.gui.app.filedialog.askopenfilename',return_value=str(target)), \
             patch('sw_sap_link.gui.app.associations.get',return_value=self.sdb.resolve()), \
             patch('sw_sap_link.gui.app.messagebox.showwarning') as warning:
            w._change_sdb()
        self.assertEqual(w.sdb.get(),str(self.sdb))
        warning.assert_called_once()

    def test_button_recreation_requires_checkbox_even_when_called_directly(self):
        w=self.window
        self.sdb.write_bytes(b'existing')
        w._refresh_dashboard()
        with patch.object(w,'_recreate_from_cad') as recreate, \
             patch('sw_sap_link.gui.app.messagebox.showwarning') as warning:
            w._create_or_recreate()
        recreate.assert_not_called()
        warning.assert_called_once()
        w.allow_recreate.set(True)
        with patch.object(w,'_recreate_from_cad') as recreate:
            w._create_or_recreate()
        recreate.assert_called_once()

    def test_conflicting_link_disables_destructive_action(self):
        w=self.window
        self.sdb.write_bytes(b'existing')
        self.sdb.with_suffix('.cadlink.json').write_text('{bad json',encoding='utf-8')
        w._refresh_dashboard()
        w.allow_recreate.set(True)
        w._buttons()
        self.assertFalse(w.allow_recreate.get())
        self.assertEqual(str(w.b_init.cget('state')),'disabled')


if __name__=='__main__':
    unittest.main()
