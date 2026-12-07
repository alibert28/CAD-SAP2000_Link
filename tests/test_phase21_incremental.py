"""Regresiones del planificador incremental y recuperación de archivos, sin COM real."""
import json
import math
import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from sw_sap_link.sync.endpoint_index import EndpointIndex
from sw_sap_link.sync.geometry_plan import Conflict, build_graph, plan
from sw_sap_link.SAP2000 import safe_publish
from sw_sap_link import project_files


class SpatialEndpointTests(unittest.TestCase):
    def test_equal_to_original_linear_scan_random_and_boundary(self):
        rng = random.Random(210026)
        for tol in (0.001, 0.1, 1.0):
            idx = EndpointIndex(tol)
            points = []
            for i in range(250):
                xyz = tuple(rng.uniform(-5, 5) for _ in range(3))
                if i % 10 == 0:
                    xyz = (i * tol, 0., 0.)
                for probe in (xyz, (xyz[0] + tol, xyz[1], xyz[2])):
                    expected = [j for j, point in enumerate(points) if math.dist(point, probe) <= tol]
                    self.assertEqual(idx.matches(probe), expected)
                idx.add(i, xyz)
                points.append(xyz)

    def test_ambiguous_graph_ends_still_block(self):
        segments = [SimpleNamespace(key='a', a=(0.,0.,0.), b=(2.,0.,0.)),
                    SimpleNamespace(key='b', a=(0.19,0.,0.), b=(2.,1.,0.)),
                    SimpleNamespace(key='c', a=(0.095,0.,0.), b=(3.,1.,0.))]
        with self.assertRaisesRegex(Conflict, 'ambiguos'):
            build_graph(segments, 0.1)

    def test_noop_plan_does_not_schedule_writes(self):
        tagged = [SimpleNamespace(key='k', a=(0.,0.,0.), b=(1.,0.,0.))]
        frames = {'F1': ('N1', 'N2')}
        points = {'N1': (0.,0.,0.), 'N2': (1.,0.,0.)}
        manifest = {'segments': {'k': {'frame':'F1','i':'N1','j':'N2'}},
                    'nodes': {'i': {'sap_point':'N1','xyz':[0,0,0]},
                              'j': {'sap_point':'N2','xyz':[1,0,0]}}}
        result = plan(tagged, manifest, frames, points, 0.001)
        self.assertFalse(result.added or result.removed or result.new_points or result.remaps)
        self.assertEqual(result.targets, points)
        self.assertFalse(any(math.dist(points[n], xyz) > 1e-9 for n, xyz in result.targets.items()))

    def test_new_endpoint_matching_existing_is_preserved(self):
        tagged = [SimpleNamespace(key='old',a=(0.,0.,0.),b=(1.,0.,0.)),
                  SimpleNamespace(key='new',a=(1.,0.,0.),b=(2.,0.,0.))]
        manifest = {'segments': {'old': {'frame':'F1','i':'N1','j':'N2'}},
                    'nodes': {'i': {'sap_point':'N1','xyz':[0,0,0]},
                              'j': {'sap_point':'N2','xyz':[1,0,0]}}}
        result = plan(tagged, manifest, {'F1':('N1','N2')},
                      {'N1':(0,0,0),'N2':(1,0,0)},0.001)
        self.assertEqual(len(result.added),1)
        self.assertEqual(result.added[0]['i'],'N2')
        self.assertEqual(len(result.new_points),1)


class BackupIntegrityTests(unittest.TestCase):
    def test_corrupt_companion_never_partially_restores_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            sdb=folder/'a.sdb'
            sdb.write_bytes(b'original')
            link=project_files.geometry_path(sdb)
            link.write_text('original link')
            backup=safe_publish.prepare_backup(sdb)
            sdb.write_bytes(b'new model')
            link.write_text('new link')
            metadata=json.loads((backup/'backup.json').read_text())
            (backup/metadata['files']['link']['copy']).write_text('corrupt')
            with self.assertRaisesRegex(Exception, 'corrupto'):
                safe_publish._restore_files(backup, names=('sdb','link','structure'))
            self.assertEqual(sdb.read_bytes(),b'new model')
            self.assertEqual(link.read_text(),'new link')

    def test_absent_original_companion_is_restored_as_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            sdb=Path(tmp)/'a.sdb'
            sdb.write_bytes(b'original')
            backup=safe_publish.prepare_backup(sdb)
            link=project_files.geometry_path(sdb)
            link.write_text('created later')
            safe_publish._restore_files(backup,names=('link',))
            self.assertFalse(link.exists())

if __name__ == '__main__':
    unittest.main()
