"""UX: navegación integrada y bloqueo permanente de ejes del vínculo."""
import unittest
from pathlib import Path
from unittest.mock import patch
from sw_sap_link.gui import app
from sw_sap_link.config.link_options import LinkOptions

class SingleWindowTests(unittest.TestCase):
    def test_app_has_no_separate_advanced_window_or_popup(self):
        source=Path(app.__file__).read_text(encoding='utf-8')
        self.assertNotIn('tk.Toplevel(',source)
        self.assertNotIn('self.advanced_window',source)
        self.assertIn("self.main_tabs.add(self.settings_page,text='Configuración')",source)
        self.assertIn("self.main_tabs.add(self.utilities_page,text='Herramientas')",source)

    def test_linked_mapping_cannot_be_overridden_even_programmatically(self):
        fake=app.Window.__new__(app.Window)
        class V:
            def __init__(self,x):self.x=x
            def get(self):return self.x
        fake.source=V('sample.sldprt'); fake.sdb=V('sample.sdb')
        fake.tol=V('0.01');fake.omit=V(True)
        fake.axis_mode=V(app.core.AXIS_KEEP)
        fake.axis_x=V('X');fake.axis_y=V('Y');fake.axis_z=V('Z')
        options=LinkOptions(('-Z','-X','Y'),True,0.01,Path('sample.cadlink.json'))
        with patch.object(app.saved_options,'load_link_options',return_value=options):
            with self.assertRaisesRegex(ValueError,'bloqueada'):
                fake._config()

    def test_prelink_mapping_remains_configurable(self):
        fake=app.Window.__new__(app.Window)
        class V:
            def __init__(self,x):self.x=x
            def get(self):return self.x
        fake.source=V('sample.sldprt'); fake.sdb=V('sample.sdb')
        fake.tol=V('0.01');fake.omit=V(True)
        fake.axis_mode=V(app.core.AXIS_KEEP)
        fake.axis_x=V('X');fake.axis_y=V('Y');fake.axis_z=V('Z')
        with patch.object(app.saved_options,'load_link_options',return_value=None):
            self.assertEqual(fake._config()[2],('X','Y','Z'))

if __name__=='__main__': unittest.main()
