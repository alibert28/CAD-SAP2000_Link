import unittest
from pathlib import Path

class UnifiedModelViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src=(Path(__file__).resolve().parents[1]/'src/sw_sap_link/gui/app.py').read_text(encoding='utf-8')

    def test_two_primary_tabs(self):
        for item in (
            "self.main_tabs=ttk.Notebook(frame)",
            "self.main_tabs.add(self.sync_page,text='Sincronización')",
            "self.main_tabs.add(self.struct_page,text='Modelo SAP2000')",
        ):
            self.assertIn(item,self.src)

    def test_tabs_use_full_workspace(self):
        self.assertIn("self.sync_workspace=ttk.Frame(self.sync_page)",self.src)
        self.assertIn("self.struct_workspace=ttk.Frame(self.struct_page)",self.src)
        self.assertIn("connection=ttk.LabelFrame(self.sync_workspace,text='Archivos',padding=10)",self.src)
        self.assertNotIn("structure_connection=ttk.LabelFrame",self.src)

    def test_tables_separated_by_task(self):
        self.assertIn("ttk.LabelFrame(self.sync_workspace,text='Cambios geométricos'",self.src)
        self.assertIn("ttk.LabelFrame(self.struct_workspace,text='Propiedades del modelo'",self.src)
        self.assertIn("self.model_tabs.add(self.frames_page,text='Barras')",self.src)
        self.assertIn("self.model_tabs.add(self.points_page,text='Nodos')",self.src)
        self.assertNotIn("self.model_tabs.add(self.changes_page",self.src)
        self.assertNotIn('dlg=tk.Toplevel(self.root)',self.src)

    def test_buttons_in_correct_tabs(self):
        self.assertIn("model_actions=ttk.Frame(self.struct_workspace)",self.src)
        self.assertIn("text='Leer modelo',command=self._save_structure",self.src)
        self.assertIn("text='Sincronizar',command=self._sync_start",self.src)
        self.assertNotIn("self.b_struct_main.pack(side='left',padx=(10,0))",self.src)

    def test_progress_panel_does_not_reference_removed_tab_container(self):
        self.assertIn("progress_box.pack(side='bottom',fill='x',pady=(8,0))",self.src)
        self.assertNotIn('before=tab',self.src)

    def test_unknown_not_zero(self):
        self.assertIn("else 'No leído'",self.src)

if __name__=='__main__': unittest.main()
