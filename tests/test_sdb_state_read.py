"""New read-only SDB inspection, independent from geometry synchronization."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from sw_sap_link.SAP2000.estructura_snapshot import model_summary,format_model_summary

class SdbStateTests(unittest.TestCase):
    def test_summary_counts_assignments_and_sections(self):
        snapshot={'frames':{'F1':{'section':'W200','loads':{'point':[{'v':2}], 'distributed':[]}},
                            'F2':{'section':'None','loads':{'point':[], 'distributed':[{'v':4}]}}},
                  'points':{'P1':{'restraint':[True,False,False,False,False,False], 'load_force':[], 'load_displacement':[]},
                            'P2':{'restraint':[False]*6, 'load_force':[{'v':1}], 'load_displacement':[]}},
                  'coverage':{'errors':[]}}
        result=model_summary(snapshot)
        self.assertEqual(result,{'frames':2,'points':2,'sections':1,'loads':3,'supports':1,'warnings':0})
        self.assertIn('3 asignaciones', format_model_summary({'summary':result}))
    def test_failed_com_read_is_unknown_not_zero(self):
        snapshot={'frames':{'F1':{'section':None,'loads':{'point':None,'distributed':[]}}},
                  'points':{'P1':{'restraint':None,'load_force':[],'load_displacement':[]}},
                  'coverage':{'errors':[{'critico':True}]}}
        result=model_summary(snapshot)
        self.assertIsNone(result['sections'])
        self.assertIsNone(result['supports'])
        self.assertIsNone(result['loads'])
        self.assertIn('sin verificar',format_model_summary({'summary':result}))
    def test_ui_actions_are_separate(self):
        source=(Path(__file__).resolve().parents[1]/'src/sw_sap_link/gui/app.py').read_text(encoding='utf-8')
        self.assertIn("text='Sincronizar',command=self._sync_start",source)
        self.assertIn("text='Leer modelo',command=self._save_structure",source)
        self.assertIn('self.structural_view.set(structural.format_model_summary(payload))',source)
if __name__=='__main__': unittest.main()
