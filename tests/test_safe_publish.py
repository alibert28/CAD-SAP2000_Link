"""Filesystem-only tests; Windows SAP2000 integration remains to be verified."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sw_sap_link.SAP2000 import safe_publish
from sw_sap_link import project_files as pf


class PublishTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.dir=Path(t.name)
        self.sdb=self.dir/'building.sdb';self.sdb.write_bytes(b'original structural data')
        self.link=pf.geometry_path(self.sdb)
        self.link.write_text(json.dumps({'sdb':str(self.sdb),'source':'cad.sldprt'}))
        self.struct=pf.structure_path(self.sdb)
        self.struct.write_text('{"stale":true}')
        self.rev=self.dir/'working.sdb';self.rev.write_bytes(b'new structural data')
        self.manifest={'sdb':str(self.rev),'source':'cad.sldprt'}

    def test_publish_replaces_original_and_keeps_undo_copy(self):
        backup=safe_publish.prepare_backup(self.sdb)
        opened=[]
        result=safe_publish.publish(self.sdb,self.rev,backup,manifest=self.manifest,
                                     reopen=lambda path:opened.append(path),
                                     verify=lambda:None)
        self.assertEqual(result,backup)
        self.assertEqual(self.sdb.read_bytes(),b'new structural data')
        self.assertEqual(opened,[self.sdb])
        self.assertFalse(self.rev.exists())
        self.assertEqual(json.loads(self.link.read_text())['sdb'],str(self.sdb))
        self.assertFalse(self.struct.exists())
        self.assertEqual((backup/'sdb.sdb').read_bytes(),b'original structural data')
        self.assertEqual(json.loads((backup/'backup.json').read_text())['status'],'published')
        saved=safe_publish.restore_backup(self.sdb,backup,confirm=True)
        self.assertEqual(self.sdb.read_bytes(),b'original structural data')
        self.assertEqual(self.struct.read_text(),'{"stale":true}')
        self.assertEqual((saved/'sdb.sdb').read_bytes(),b'new structural data')

    def test_no_publish_when_original_changed_after_backup(self):
        backup=safe_publish.prepare_backup(self.sdb)
        self.sdb.write_bytes(b'changed by other actor')
        with self.assertRaisesRegex(Exception,'cambiaron'):
            safe_publish.publish(self.sdb,self.rev,backup,manifest=self.manifest,reopen=lambda p:None,verify=lambda:None)
        self.assertEqual(self.sdb.read_bytes(),b'changed by other actor')

    def test_failed_reopen_rolls_back_files(self):
        backup=safe_publish.prepare_backup(self.sdb)
        with self.assertRaisesRegex(Exception,'No se publicó'):
            safe_publish.publish(self.sdb,self.rev,backup,manifest=self.manifest,
                    reopen=lambda p:(_ for _ in ()).throw(RuntimeError('bad COM session')),verify=lambda:None)
        self.assertEqual(self.sdb.read_bytes(),b'original structural data')
        self.assertEqual(self.struct.read_text(),'{"stale":true}')

    def test_locked_sdb_does_not_corrupt_original(self):
        backup=safe_publish.prepare_backup(self.sdb)
        original_replace=safe_publish.os.replace
        def lock(src,dest):
            if Path(dest)==self.sdb:raise PermissionError('simulated Windows lock')
            return original_replace(src,dest)
        with patch.object(safe_publish.os,'replace',side_effect=lock):
            with self.assertRaisesRegex(Exception,'No se publicó'):
                safe_publish.publish(self.sdb,self.rev,backup,manifest=self.manifest,
                                      reopen=lambda p:None,verify=lambda:None)
        self.assertEqual(self.sdb.read_bytes(),b'original structural data')
        self.assertEqual(self.rev.read_bytes(),b'new structural data')

    def test_undo_requires_confirmation_and_correct_target(self):
        backup=safe_publish.prepare_backup(self.sdb)
        with self.assertRaisesRegex(Exception,'confirmación'):
            safe_publish.restore_backup(self.sdb,backup)
        with self.assertRaisesRegex(Exception,'no pertenece'):
            safe_publish.restore_backup(self.dir/'other.sdb',backup,confirm=True)


if __name__=='__main__':unittest.main()
