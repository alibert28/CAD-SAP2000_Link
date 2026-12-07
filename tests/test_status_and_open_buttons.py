"""Regression checks for the compact status card and file actions."""
from pathlib import Path
import unittest

SOURCE=(Path(__file__).parents[1]/'src/sw_sap_link/gui/app.py').read_text(encoding='utf-8')

class StatusAndOpenActions(unittest.TestCase):
    def test_state_card_lives_in_header(self):
        self.assertIn("self.status_card=tk.Frame(head",SOURCE)
        self.assertIn("self.status_card.pack(side='right',anchor='ne'",SOURCE)
        self.assertIn("textvariable=self.project_state",SOURCE)
        self.assertIn("textvariable=self.activity_status",SOURCE)
        self.assertIn("textvariable=self.sync_hint",SOURCE)
        self.assertNotIn("LabelFrame(top_cards,text='Estado de sincronización'",SOURCE)
    def test_status_always_available(self):
        self.assertIn("self.sync_banner.place(x=231,y=34,width=106,height=24)",SOURCE)
        self.assertNotIn("self.sync_banner.pack_forget()",SOURCE)
    def test_open_buttons_displayed_next_to_files(self):
        self.assertIn("opener.configure(text='Abrir')",SOURCE)
        self.assertIn("opener.pack(side='left'",SOURCE)
        self.assertIn("open_command=self._open_sw",SOURCE)
        self.assertIn("open_command=self._open_sdb",SOURCE)

if __name__=='__main__': unittest.main()
