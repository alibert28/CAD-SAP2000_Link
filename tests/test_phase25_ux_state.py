"""Regresión del estado persistente, progreso COM y guía de acciones de Fase 25."""
import tempfile
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from sw_sap_link.gui import status as ps
from sw_sap_link.gui import ui_state as ux
from sw_sap_link.gui.app import Window


class ModelPresentationTests(unittest.TestCase):
    def _dashboard(self):
        with tempfile.TemporaryDirectory() as folder:
            cad=Path(folder)/'a.sldprt'; cad.write_bytes(b'CAD')
            sdb=Path(folder)/'a.sdb'; sdb.write_bytes(b'SDB')
            return ps.evaluate(str(cad),str(sdb))

    def test_single_source_of_truth_and_precise_priorities(self):
        base=self._dashboard()
        self.assertEqual(ux.describe_model(base).code,'no_link')
        verified=replace(base,link=ps.State('current','Vínculo geométrico disponible',''),
                         action='Archivos comprobados')
        self.assertEqual(ux.describe_model(verified).code,'verified')
        changes=replace(verified,action='Actualizar modelo SAP2000')
        self.assertEqual(ux.describe_model(changes).code,'changes')
        self.assertEqual(ux.describe_model(changes,source_changed=True).code,'outdated')
        blocked=replace(verified,action='Resolver conflicto y comparar')
        self.assertEqual(ux.describe_model(blocked).code,'conflict')
        invalid=replace(blocked,link=ps.State('error','Vínculo ilegible',''))
        self.assertEqual(ux.describe_model(invalid).code,'link_error')

    def test_reasons_do_not_authorize_operations(self):
        view=ux.guide_actions(busy=False,source_ok=True,sdb_ok=True,linked=True,
                              can_verify=True,can_sync=False,can_create=False,can_link=False,
                              recreate_possible=True,recreate_checked=False)
        self.assertIn('Verifica',view.reasons['sync'])
        self.assertIn('Marca',view.reasons['create'])
        busy=ux.guide_actions(busy=True,source_ok=True,sdb_ok=True,linked=True,
                              can_verify=True,can_sync=True,can_create=False,can_link=False,
                              recreate_possible=True,recreate_checked=True)
        self.assertIn('en curso',busy.instruction)
        protected=ux.guide_actions(busy=False,source_ok=True,sdb_ok=True,linked=True,
                                    can_verify=True,can_sync=False,can_create=False,can_link=False,
                                    recreate_possible=True,recreate_checked=True)
        self.assertIn('destructiva',protected.reasons['create'])
        self.assertIn('Recreación habilitada',protected.instruction)
        no_target=ux.guide_actions(busy=False,source_ok=True,sdb_ok=False,linked=False,
                                    can_verify=False,can_sync=False,can_create=False,can_link=False,
                                    recreate_possible=False,recreate_checked=False,has_sdb_target=False)
        self.assertIn('ruta libre',no_target.instruction)


class VisualUxTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root=tk.Tk()
        except tk.TclError:
            self.skipTest('Tk display unavailable')
        self.window=Window(self.root)
        self.root.update_idletasks()
        self.addCleanup(self.root.destroy)

    def test_periodic_model_refresh_preserves_operation_result(self):
        w=self.window
        w._progress_finish(failed=True)
        failed=w.progress_label.get()
        w._refresh_dashboard()
        self.assertEqual(failed,w.progress_label.get())
        self.assertEqual(w.project_state.get(),'Sin CAD')
        # No presentar «Error» como si fuera el estado de los archivos.
        self.assertNotEqual(w.sync_hint.get(),'Error')
        w._sync_state('blocked','Error en comparar · consulta Registro')
        info=w.progress_label.get()
        w._refresh_dashboard()
        self.assertEqual(info,w.progress_label.get())
        self.assertEqual(w.project_state.get(),'Sin CAD')

    def test_progress_is_separate_from_model_card(self):
        w=self.window
        title=w.project_state.get(); detail=w.activity_status.get(); badge=w.sync_hint.get()
        w.busy=True
        w.started_at=1
        w._progress_display({'phase':'Leyendo geometría'})
        self.assertEqual(str(w.progress_bar.cget('mode')),'indeterminate')
        self.assertEqual((w.project_state.get(),w.activity_status.get(),w.sync_hint.get()),
                         (title,detail,badge))
        w._progress_display({'phase':'Leyendo geometría','done':2,'total':5})
        self.assertEqual(str(w.progress_bar.cget('mode')),'determinate')
        w._progress_finish()
        self.assertEqual(str(w.progress_bar.cget('mode')),'determinate')

    def test_hover_rationale_survives_periodic_refresh(self):
        w=self.window
        w._show_action_help('sync')
        message=w.action_hint.get()
        self.assertIn('Primero',message)
        w._refresh_dashboard()
        self.assertEqual(w.action_hint.get(),message)
        w._show_action_help(None)
        self.assertEqual(w.action_hint.get(),w._default_action_hint)

    def test_model_status_is_not_replaced_by_background_reading(self):
        w=self.window
        card=(w.status_card.winfo_width(),w.status_card.winfo_height(),
              w.main_tabs.winfo_y())
        w._sync_state('current','Inventario actualizado')
        w._refresh_dashboard()
        self.root.update_idletasks()
        self.assertEqual(w.project_state.get(),'Sin CAD')
        self.assertEqual((w.status_card.winfo_width(),w.status_card.winfo_height(),
                          w.main_tabs.winfo_y()),card)

    def test_filter_preference_not_forcibly_reset_on_verify(self):
        source=Path(__file__).resolve().parents[1]/'src/sw_sap_link/gui/app.py'
        body=source.read_text(encoding='utf-8').split("elif kind=='compare':",1)[1]
        compare_handler=body.split("elif kind=='apply':",1)[0]
        self.assertNotIn('self.only_changes.set(False)',compare_handler)
        self.assertNotIn('self.show_all.set(True)',compare_handler)


if __name__ == '__main__':
    unittest.main()
