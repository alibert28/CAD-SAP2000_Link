"""Regression: status messages never resize the workspace."""
import tkinter as tk
import unittest
from sw_sap_link.gui.app import Window


class FixedStatusCardTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Requires a Tk display')
        self.window = Window(self.root)
        self.addCleanup(self.root.destroy)
        self.root.update_idletasks()

    def test_card_and_tabs_do_not_move_with_status_text(self):
        w = self.window
        self.root.update_idletasks()
        original = (w.status_card.winfo_width(), w.status_card.winfo_height(),
                    w.main_tabs.winfo_y(), w.main_tabs.winfo_height())
        self.assertEqual(original[:2], (350,108))
        for title, badge, detail in (
            ('Sin CAD', 'Nuevo', 'Selecciona tu CAD'),
            ('Pendiente de verificación', 'Por verificar',
             'Se detectaron diferencias importantes y debes comprobar el modelo antes de continuar.'),
            ('Un estado especialmente largo que no debe alterar la cabecera ni mover pestañas',
             'Desactualizado', 'Texto de diagnóstico largo ' * 35),
        ):
            w.project_state.set(title)
            w.sync_hint.set(badge)
            w.activity_status.set(detail)
            self.root.update_idletasks()
            current = (w.status_card.winfo_width(), w.status_card.winfo_height(),
                       w.main_tabs.winfo_y(), w.main_tabs.winfo_height())
            self.assertEqual(current, original)


if __name__ == '__main__':
    unittest.main()
