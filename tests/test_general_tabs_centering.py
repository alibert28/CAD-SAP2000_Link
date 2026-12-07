"""Layout regression: one file selector and centered main window."""
import unittest
from pathlib import Path
from sw_sap_link.gui.app import Window

class GeneralTabsCenteringTests(unittest.TestCase):
    def test_centering_respects_screen_size(self):
        class Root:
            def winfo_screenwidth(self): return 1920
            def winfo_screenheight(self): return 1080
            def geometry(self, value): self.value=value
        root=Root()
        Window._center_window(root,1020,730)
        self.assertEqual(root.value,'1020x730+450+175')

    def test_small_screen_position_is_nonnegative(self):
        class Root:
            def winfo_screenwidth(self): return 900
            def winfo_screenheight(self): return 700
            def geometry(self, value): self.value=value
        root=Root()
        Window._center_window(root,1020,730)
        self.assertEqual(root.value,'900x700+0+0')

    def test_file_rows_exist_only_once(self):
        src=(Path(__file__).resolve().parents[1]/'src/sw_sap_link/gui/app.py').read_text(encoding='utf-8')
        self.assertEqual(src.count('self._path_row('),2)
        self.assertNotIn('structure_connection=ttk.LabelFrame',src)
        self.assertIn('textvariable=self.sdb,style=\'Muted.TLabel\'',src)

if __name__=='__main__': unittest.main()
