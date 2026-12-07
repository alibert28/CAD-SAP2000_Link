"""Regresiones de Fase 20: índices efímeros y COM simulado."""
import math
import random
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from sw_sap_link.sync.spatial import first_prior_collision
from sw_sap_link.sync.sincronizacion import frame_geometry
from sw_sap_link.SAP2000.sap_vivo import simple_sap_assignments


class PriorCollisionIndex(unittest.TestCase):
    @staticmethod
    def original(points, moves, tol):
        for name, target in moves:
            for other, xyz in points.items():
                if name != other and math.dist(xyz, target) <= tol:
                    return name, other
        return None

    def test_randomized_equivalence_with_original_for_large_models(self):
        rng = random.Random(20261122)
        for _ in range(50):
            points = {f'P{i}': tuple(rng.uniform(-2, 2) for _ in range(3)) for i in range(180)}
            moves = [(f'P{i}', tuple(rng.uniform(-2, 2) for _ in range(3))) for i in range(32)]
            # Includes exact existing points and near neighboring spatial cells.
            moves += [('P17', points['P53']), ('P0', points['P2'])]
            tolerance = rng.choice([0.00001, 0.001, 0.1, 0.5])
            self.assertEqual(first_prior_collision(points, moves, tolerance),
                             self.original(points, moves, tolerance))

    def test_boundary_and_order_are_preserved(self):
        points = {f'P{i}': (100 + i, 0., 0.) for i in range(40)}
        points['P2'] = (0.001, 0., 0.)
        points['P7'] = (0.001, 0., 0.)
        self.assertEqual(first_prior_collision(points, [('P0', (0., 0., 0.))], 0.001),
                         ('P0', 'P2'))

    def test_ignore_self_and_previous_positions_only(self):
        points = {f'P{i}': (float(i), 0., 0.) for i in range(40)}
        self.assertIsNone(first_prior_collision(points, [('P2', points['P2'])], 0.01))
        self.assertEqual(first_prior_collision(points, [('P2', points['P3'])], 0.01),
                         ('P2', 'P3'))

    def test_small_and_nonfinite_fallback(self):
        points = {f'P{i}': (float(i), 0., 0.) for i in range(40)}
        points['P37'] = (float('nan'), 0., 0.)
        self.assertEqual(first_prior_collision(points, [('P1', points['P2'])], 0.001),
                         ('P1', 'P2'))
        self.assertIsNone(first_prior_collision({'a': (0.,0.,0.)}, [('a', (0.,0.,0.))], .1))

    def test_invalid_tolerance_is_rejected(self):
        with self.assertRaises(ValueError):
            first_prior_collision({'p': (0,0,0)}, [('q', (0,0,0))], 0)


class ComInventory(unittest.TestCase):
    def test_geometry_queries_each_frame_and_unique_node_once(self):
        frames = {'B1': ('N1', 'N2'), 'B2': ('N2', 'N3')}
        coords = {'N1': (0., 0., 0.), 'N2': (1., 0., 0.), 'N3': (1., 1., 0.)}
        frame_api = MagicMock()
        point_api = MagicMock()
        frame_api.GetNameList.return_value = (2, ['B1', 'B2'], 0)
        frame_api.GetPoints.side_effect = lambda name, *_: (*frames[name], 0)
        point_api.GetCoordCartesian.side_effect = lambda name, *_: (*coords[name], 0)
        model = SimpleNamespace(FrameObj=frame_api, PointObj=point_api)
        result_frames, result_points = frame_geometry(model)
        self.assertEqual(result_frames, frames)
        self.assertEqual(result_points, coords)
        self.assertEqual(frame_api.GetPoints.call_count, 2)
        self.assertEqual(point_api.GetCoordCartesian.call_count, 3)

    def test_assignment_queries_remain_complete(self):
        frames = {'B1': ('N1', 'N2'), 'B2': ('N2', 'N3')}
        points = {'N1': (0,0,0), 'N2': (1,0,0), 'N3': (1,1,0)}
        frame_api = MagicMock()
        point_api = MagicMock()
        frame_api.GetSection.side_effect = lambda name, *_: ('SEC_'+name, '', 0)
        frame_api.GetReleases.side_effect = lambda name, *_: ([True]*6, [False]*6, [], [], 0)
        point_api.GetRestraint.side_effect = lambda name, *_: ([True]*6, 0)
        model = SimpleNamespace(FrameObj=frame_api, PointObj=point_api)
        data = simple_sap_assignments(model, frames, points)
        self.assertEqual(data['sections'], {'B1': 'SEC_B1', 'B2': 'SEC_B2'})
        self.assertEqual(set(data['releases']), set(frames))
        self.assertEqual(set(data['restraints']), set(points))
        self.assertEqual(frame_api.GetSection.call_count, 2)
        self.assertEqual(frame_api.GetReleases.call_count, 2)
        self.assertEqual(point_api.GetRestraint.call_count, 3)


if __name__ == '__main__':
    unittest.main()
