"""Explicit coordinate modes and source-to-SAP mapping contract."""
import unittest
from sw_sap_link.SW import conversor_croquis3d_sap2000 as core

class AxisModesTests(unittest.TestCase):
    def test_requested_solidworks_mapping(self):
        mapping=core.axis_mapping(core.AXIS_SW,('X','Y','Z'))
        self.assertEqual(mapping,('-Z','-X','Y'))
        self.assertEqual(core.map_coordinates((1,2,3),mapping),(-3,-1,2))
        self.assertEqual(core.map_coordinates((1,0,0),mapping),(0,-1,0))
        self.assertEqual(core.map_coordinates((0,1,0),mapping),(0,0,1))
        self.assertEqual(core.map_coordinates((0,0,1),mapping),(-1,0,0))
    def test_identity(self):
        mapping=core.axis_mapping(core.AXIS_KEEP,('-X','Y','Z'))
        self.assertEqual(mapping,('X','Y','Z'))
    def test_custom(self):
        self.assertEqual(core.axis_mapping(core.AXIS_CUSTOM,('Y','-Z','X')),('Y','-Z','X'))
    def test_automatic_is_not_available(self):
        self.assertFalse(hasattr(core,'AXIS_AUTO'))
        with self.assertRaises(ValueError):
            core.axis_mapping('Automático según archivo',('X','Y','Z'))
    def test_length_preserved(self):
        a=core.map_coordinates((0,0,0),core.SW_TO_SAP)
        b=core.map_coordinates((3,4,12),core.SW_TO_SAP)
        self.assertEqual(sum((x-y)**2 for x,y in zip(a,b)),169)
