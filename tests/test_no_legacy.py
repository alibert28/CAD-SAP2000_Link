import inspect
import unittest
from sw_sap_link.SW import conversor_croquis3d_sap2000 as core

class NoLegacyTests(unittest.TestCase):
    def test_single_converter_contract(self):
        self.assertEqual(list(inspect.signature(core.convert).parameters),
                         ['input_path','output_path','tolerance_mm','omit_construction','axis_mode','custom_axes','log','after_save','close_after'])
    def test_old_importers_removed(self):
        for symbol in ('load_dxf','load_iges','Window','write_dxf','unit_factor','AXIS_AUTO'):
            self.assertFalse(hasattr(core,symbol), symbol)
    def test_reject_old_mode(self):
        with self.assertRaises(ValueError):
            core.axis_mapping('Automático', ('X','Y','Z'))
    def test_refuse_legacy_file_before_com(self):
        with self.assertRaisesRegex(ValueError,'SLDPRT'):
            core.convert('old.dxf','new.sdb',0.01,True,core.AXIS_SW,core.SW_TO_SAP,lambda _:None)
