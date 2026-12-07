import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sw_sap_link.SAP2000 import recreate_from_cad
from sw_sap_link import project_files as pf

class FakeCore:
    @staticmethod
    def convert(src, stage, tol, omit, mode, custom, log, *, after_save=None, close_after=False):
        stage.write_bytes(b'new geometry only')
        if after_save: after_save(stage)
        return 3,2

class FakeSync:
    @staticmethod
    def link_open(src,stage,axes,omit,tol,core,log,progress=None):
        path=pf.geometry_path(stage)
        path.write_text(json.dumps({'sdb':str(stage),'source':str(src),
                                    'segments':{'a':{},'b':{}}}))
        return {'link':str(path)}

class RecreateTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.dir=Path(folder.name)
        self.source=self.dir/'building.sldprt';self.source.write_bytes(b'CAD geometry')
        self.target=self.dir/'building.sdb';self.target.write_bytes(b'profiles loads supports')
        pf.geometry_path(self.target).write_text('old geometry link')
        pf.structure_path(self.target).write_text('old structural inventory')

    def run_recreate(self,core=FakeCore,sync=FakeSync):
        return recreate_from_cad.recreate(self.source,self.target,('-Z','-X','Y'),True,
                    0.01,'SOLIDWORKS',('-Z','-X','Y'),core,sync,lambda msg:None)

    def test_rebuild_retains_name_and_full_backup(self):
        result=self.run_recreate()
        self.assertEqual(self.target.read_bytes(),b'new geometry only')
        self.assertEqual(Path(result['backup'],'sdb.sdb').read_bytes(),b'profiles loads supports')
        self.assertEqual(Path(result['backup'],'structure.json').read_text(),'old structural inventory')
        self.assertFalse(pf.structure_path(self.target).exists())
        self.assertEqual(json.loads(pf.geometry_path(self.target).read_text())['sdb'],str(self.target))

    def test_verification_failure_keeps_original(self):
        class BadSync:
            @staticmethod
            def link_open(src,stage,axes,omit,tol,core,log,progress=None):
                return {'link':None}
        with self.assertRaisesRegex(RuntimeError,'vínculo'):
            self.run_recreate(sync=BadSync)
        self.assertEqual(self.target.read_bytes(),b'profiles loads supports')

    def test_file_lock_prevents_replace(self):
        original=recreate_from_cad.safe_publish.os.replace
        def fail_stage(src,dst):
            if Path(dst)==self.target: raise PermissionError('locked')
            return original(src,dst)
        with patch.object(recreate_from_cad.safe_publish.os,'replace',side_effect=fail_stage):
            with self.assertRaises(Exception):self.run_recreate()
        self.assertEqual(self.target.read_bytes(),b'profiles loads supports')

if __name__=='__main__':unittest.main()
