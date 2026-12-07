"""Regresión: cuatro acciones visibles de sincronización en una fila uniforme."""
from pathlib import Path
import re
import unittest


class ButtonDimensionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Path(__file__).resolve().parents[1] / 'src' / 'sw_sap_link' / 'gui' / 'app.py'
        cls.source = app.read_text(encoding='utf-8')

    def test_four_buttons_share_a_grid_row_and_column_uniform(self):
        source = self.source
        self.assertIn("bar.columnconfigure(column,weight=1,uniform='sync_actions')",source)
        self.assertIn('enumerate((self.b_verify,self.b_compare,self.b_init,self.b_link))',source)
        self.assertIn("button.grid(row=0,column=column,sticky='ew'",source)

    def test_four_buttons_have_same_style_and_no_explicit_width(self):
        source = self.source
        for name in ('b_verify','b_compare','b_init','b_link'):
            match = re.search(r'self\.' + name + r'=ttk\.Button\(bar,.*?\)', source, re.S)
            self.assertIsNotNone(match,name)
            expected="Main.TButton" if name in ('b_verify','b_compare') else "Secondary.TButton"
            self.assertIn(f"style='{expected}'",match.group(0))
            self.assertNotIn('width=',match.group(0))

    def test_actions_use_full_width_and_status_moves_to_header(self):
        source=self.source
        self.assertIn("actions_card.grid(row=0,column=0,sticky='ew')",source)
        self.assertIn("self.status_card=tk.Frame(head",source)
        self.assertNotIn("state_panel.grid(row=1,column=0,sticky='ew'",source)
