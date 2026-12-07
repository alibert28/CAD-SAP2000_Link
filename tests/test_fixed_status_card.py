"""Regression: status messages never resize the workspace."""
import tkinter as tk
import time
import unittest
from sw_sap_link.gui.app import Window


class FixedStatusCardTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Requires a Tk display')
        self.addCleanup(self.root.destroy)
        self.window = Window(self.root)
        self._wait_for_layout()

    def _wait_for_layout(self):
        # On Windows, idle tasks alone may not process the native window's
        # initial Map/Configure events. Wait for real widget geometry, not
        # for the expected size: the assertions below still test the layout.
        widgets = (self.window.status_card, self.window.main_tabs)
        deadline = time.monotonic() + 3.0
        while True:
            self.root.update()
            if all(widget.winfo_ismapped() and widget.winfo_width() > 1
                   and widget.winfo_height() > 1 for widget in widgets):
                self.root.update_idletasks()
                return
            if time.monotonic() >= deadline:
                self.fail('Tk did not map and lay out the status card and tabs: '
                          + repr([(widget.winfo_ismapped(), widget.winfo_width(),
                                   widget.winfo_height()) for widget in widgets]))
            time.sleep(0.01)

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
            self.root.update()
            self.root.update_idletasks()
            current = (w.status_card.winfo_width(), w.status_card.winfo_height(),
                       w.main_tabs.winfo_y(), w.main_tabs.winfo_height())
            self.assertEqual(current, original)


if __name__ == '__main__':
    unittest.main()
