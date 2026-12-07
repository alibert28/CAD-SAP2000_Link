"""Tests for the file-first application contract (no Windows COM required)."""
from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sw_sap_link import project_files as pf
from sw_sap_link import file_associations as assoc


class FileWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.patch=patch.dict(os.environ, {'APPDATA':str(self.root/'data')})
        self.patch.start();self.addCleanup(self.patch.stop)
        self.source=self.root/'structure.sldprt'
        self.source.write_bytes(b'cad-geometry-v1')
        self.sdb=self.root/'structure.sdb'

    def test_no_association_is_not_a_proof_of_sdb(self):
        self.assertIsNone(assoc.get(self.source))

    def test_association_uses_source_as_key(self):
        self.sdb.write_bytes(b'sdb')
        assoc.remember(self.source,self.sdb)
        self.assertEqual(assoc.get(self.source),self.sdb.resolve())

    def test_multiple_cad_pairs_do_not_cross(self):
        other=self.root/'other.sldprt';other.write_bytes(b'other')
        assoc.remember(self.source,self.sdb)
        assoc.remember(other,self.root/'other.sdb')
        self.assertEqual(assoc.get(self.source),self.sdb.resolve())
        self.assertEqual(assoc.get(other),(self.root/'other.sdb').resolve())

    def test_association_rejects_wrong_extensions(self):
        with self.assertRaises(ValueError):assoc.remember(self.source,self.root/'structure.txt')

    def test_companion_file_is_next_to_cad_not_global(self):
        assoc.remember(self.source, self.sdb)
        companion = self.source.with_suffix('.cadsap.json')
        self.assertTrue(companion.is_file())
        self.assertEqual(json.loads(companion.read_text())['sdb'], str(self.sdb.resolve()))
        self.assertFalse((self.root/'data'/'CAD_SAP_Link'/'associations.json').exists())

    def test_corrupt_companion_does_not_trigger_new_creation(self):
        assoc.association_path(self.source).write_text('{broken')
        with self.assertRaises(ValueError):
            assoc.get(self.source)

    def test_companion_cannot_silently_switch_to_another_sdb(self):
        assoc.remember(self.source,self.sdb)
        with self.assertRaises(ValueError):
            assoc.remember(self.source,self.root/'different.sdb')
        self.assertEqual(assoc.get(self.source),self.sdb.resolve())

    def test_file_association_survives_registry_reset(self):
        assoc.remember(self.source,self.sdb)
        self.assertEqual(assoc.get(self.source),self.sdb.resolve())
        self.assertTrue(assoc.association_path(self.source).is_file())

    def test_baseline_is_explicit_and_immutable_until_saved_again(self):
        baseline=assoc.save_baseline(self.source)
        self.source.write_bytes(b'new-geometry')
        self.assertEqual(baseline.read_bytes(),b'cad-geometry-v1')

    def test_recovery_retains_edited_cad(self):
        assoc.save_baseline(self.source)
        self.source.write_bytes(b'erroneous-cad')
        copy=assoc.recover_baseline(self.source)
        self.assertEqual(self.source.read_bytes(),b'cad-geometry-v1')
        self.assertEqual(copy.read_bytes(),b'erroneous-cad')

    def test_recovery_never_overwrites_previous_backup(self):
        assoc.save_baseline(self.source)
        self.source.write_bytes(b'edit-a');copy1=assoc.recover_baseline(self.source)
        self.source.write_bytes(b'edit-b');copy2=assoc.recover_baseline(self.source)
        self.assertNotEqual(copy1,copy2)
        self.assertEqual(copy1.read_bytes(),b'edit-a')
        self.assertEqual(copy2.read_bytes(),b'edit-b')

    def test_recovery_requires_baseline(self):
        with self.assertRaises(FileNotFoundError):assoc.recover_baseline(self.source)

    def test_new_suffix_only(self):
        self.assertEqual(pf.geometry_path(self.sdb),self.root/'structure.cadlink.json')
        self.assertEqual(pf.structure_path(self.sdb),self.root/'structure.structdata.json')
        (self.root/'structure.swlink.json').write_text('old')
        self.assertFalse(pf.any_geometry_file(self.sdb))

    def test_existing_sdb_blocks_initial_creation(self):
        self.assertFalse(pf.destination_occupied(self.sdb))
        self.sdb.write_bytes(b'contents')
        self.assertTrue(pf.destination_occupied(self.sdb))

    def test_inventor_is_not_falsely_supported(self):
        with self.assertRaises(NotImplementedError):pf.require_supported_source('piece.ipt')

    def test_relocation_requires_correct_manifest(self):
        self.sdb.write_bytes(b'sdb')
        assoc.remember(self.source,self.sdb)
        dest=self.root/'moved'/'structure.sdb';dest.parent.mkdir();dest.write_bytes(b'sdb')
        pf.geometry_path(dest).write_text(json.dumps({'source':str(self.root/'other.sldprt'), 'sdb':str(self.sdb)}))
        with self.assertRaises(ValueError):assoc.reassociate_moved_sdb(self.source,self.sdb,dest)
        self.assertEqual(assoc.get(self.source),self.sdb.resolve())

    def test_relocation_updates_manifest_and_companion_with_backup(self):
        self.sdb.write_bytes(b'sdb')
        assoc.remember(self.source,self.sdb)
        dest=self.root/'moved'/'structure.sdb';dest.parent.mkdir();dest.write_bytes(b'sdb')
        pf.geometry_path(dest).write_text(json.dumps({'source':str(self.source), 'sdb':str(self.sdb)}))
        pf.structure_path(dest).write_text(json.dumps({'sdb':str(self.sdb), 'frames':{}, 'points':{}}))
        assoc.reassociate_moved_sdb(self.source,self.sdb,dest)
        self.assertEqual(assoc.get(self.source),dest.resolve())
        self.assertEqual(json.loads(pf.geometry_path(dest).read_text())['sdb'],str(dest.resolve()))
        self.assertEqual(json.loads(pf.structure_path(dest).read_text())['sdb'],str(dest.resolve()))
        self.assertTrue((pf.geometry_path(dest).with_name(pf.geometry_path(dest).name+'.antes_de_reasociar')).exists())

    def test_sdb_alone_moved_and_sidecars_at_old_location(self):
        assoc.remember(self.source,self.sdb)
        dest=self.root/'new_folder'/'moved.sdb';dest.parent.mkdir();dest.write_bytes(b'sdb')
        pf.geometry_path(self.sdb).write_text(json.dumps({'source':str(self.source),'sdb':str(self.sdb)}))
        pf.structure_path(self.sdb).write_text(json.dumps({'sdb':str(self.sdb),'frames':{},'points':{}}))
        assoc.reassociate_moved_sdb(self.source,self.sdb,dest)
        self.assertEqual(assoc.get(self.source),dest.resolve())
        self.assertEqual(json.loads(pf.geometry_path(dest).read_text())['sdb'],str(dest.resolve()))
        self.assertEqual(json.loads(pf.geometry_path(self.sdb).read_text())['sdb'],str(self.sdb))

    def test_relocation_without_link_is_rejected(self):
        assoc.remember(self.source,self.sdb)
        dest=self.root/'moved.sdb';dest.write_bytes(b'sdb')
        with self.assertRaises(ValueError):assoc.reassociate_moved_sdb(self.source,self.sdb,dest)


if __name__=='__main__':unittest.main()
