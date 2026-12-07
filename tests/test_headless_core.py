"""Regresiones de sesiones privadas y emparejamiento geométrico sin COM real."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import sys
import unittest

from sw_sap_link.SW.session import read_model
from sw_sap_link.sync.sincronizacion import Segmento, topology, match_initial


class HeadlessSessions(unittest.TestCase):
    def _com_modules(self, *, active=None):
        sw = MagicMock()
        model = object()
        sw.GetOpenDocumentByName.return_value = model
        com = MagicMock()
        com.GetActiveObject.side_effect = RuntimeError('none') if active is None else None
        if active is not None:
            com.GetActiveObject.return_value = active
        com.DispatchEx.return_value = sw
        return com, model, sw

    def test_private_session_hidden_and_closed_after_read(self):
        com, model, sw = self._com_modules()
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, {
            'pythoncom': MagicMock(), 'win32com': SimpleNamespace(client=com),
            'win32com.client': com,
        }):
            with read_model(Path('dummy.sldprt'), lambda message: None) as actual:
                self.assertIs(actual, model)
                sw.ExitApp.assert_not_called()
            com.DispatchEx.assert_called_once()
            self.assertFalse(sw.Visible)
            sw.ExitApp.assert_called_once()

    def test_private_session_closed_on_exception(self):
        com, _, sw = self._com_modules()
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, {
            'pythoncom': MagicMock(), 'win32com': SimpleNamespace(client=com),
            'win32com.client': com,
        }):
            with self.assertRaisesRegex(ValueError, 'test'):
                with read_model(Path('dummy.sldprt'), lambda message: None):
                    raise ValueError('test')
            sw.ExitApp.assert_called_once()

    def test_existing_session_not_closed_or_hidden(self):
        com, model, sw = self._com_modules()
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, {
            'pythoncom': MagicMock(), 'win32com': SimpleNamespace(client=com),
            'win32com.client': com,
        }):
            com.GetActiveObject.side_effect = None
            com.GetActiveObject.return_value = sw
            sw.GetOpenDocumentByName.return_value = model
            with read_model(Path('dummy.sldprt'), lambda message: None):
                pass
            com.DispatchEx.assert_not_called()
            sw.ExitApp.assert_not_called()


class GeometryIndex(unittest.TestCase):
    def test_exact_one_to_one_geometry_and_reverse_frame(self):
        tagged = [Segmento('a', (0., 0., 0.), (1., 0., 0.)),
                  Segmento('b', (1., 0., 0.), (1., 1., 0.))]
        nodes, signatures, mapping = topology(tagged, 0.001)
        self.assertEqual((len(nodes), len(signatures)), (3, 3))
        self.assertEqual(mapping, {'a': [0, 1], 'b': [1, 2]})
        frames = {'F1': ('P2', 'P1'), 'F2': ('P2', 'P3')}
        points = {'P1': nodes[0], 'P2': nodes[1], 'P3': nodes[2]}
        matched = match_initial(tagged, frames, points, 0.001)
        self.assertEqual(matched['a'], {'frame': 'F1', 'i': 'P1', 'j': 'P2'})
        self.assertEqual(matched['b'], {'frame': 'F2', 'i': 'P2', 'j': 'P3'})

    def test_ambiguous_tolerance_still_blocks(self):
        tagged = [Segmento('a', (0.,0.,0.), (1.,0.,0.)),
                  Segmento('b', (0.0018,0.,0.), (2.,0.,0.)),
                  Segmento('c', (0.0009,0.,0.), (3.,0.,0.))]
        with self.assertRaisesRegex(RuntimeError, 'ambigua'):
            topology(tagged, 0.001)

    def test_duplicate_frame_matching_still_blocks(self):
        tagged = [Segmento('a', (0.,0.,0.), (1.,0.,0.))]
        frames = {'F1': ('P1','P2'), 'F2': ('P3','P4')}
        points = {'P1': (0.,0.,0.), 'P2': (1.,0.,0.),
                  'P3': (0.,0.,0.), 'P4': (1.,0.,0.)}
        # The precondition is intentionally a mismatch: either case must block.
        with self.assertRaises(RuntimeError):
            match_initial(tagged, frames, points, 0.001)

if __name__ == '__main__':
    unittest.main()
