"""Croquis 2D/3D: pruebas sin SOLIDWORKS, con interfaces COM simuladas."""
import math
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from sw_sap_link.SW import conversor_croquis3d_sap2000 as core
from sw_sap_link.SW import sketch_geometry as sg
from sw_sap_link.sync import sincronizacion as sync
from sw_sap_link.sync.geometry_plan import plan
from sw_sap_link.gui.avance import LogicalProgress

IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1)
XZ = (1, 0, 0, 0, 0, 1, 0, -1, 0)
YZ = (0, 1, 0, 0, 0, 1, 1, 0, 0)


def segment(a=(0,0,0), b=(2,3,0), id=(0,1), kind=0, construction=False):
    return NS(GetType=lambda: kind, ConstructionGeometry=construction,
              GetStartPoint2=NS(**dict(zip('XYZ', a))) if a is not None else None,
              GetEndPoint2=NS(**dict(zip('XYZ', b))) if b is not None else None,
              GetID=lambda: id)


def feature(name, kind, segments, rotation=IDENTITY, translation=(0,0,0)):
    sketch = NS(GetSketchSegments=lambda: tuple(segments))
    if kind == 'ProfileFeature':
        # ArrayData describes the inverse (sketch -> model), as returned by COM.
        data = rotation + translation + (1,0,0,0)
        sketch.ModelToSketchTransform = NS(Inverse=Mock(spec=lambda: None, return_value=NS(ArrayData=data)))
    return NS(Name=name, GetTypeName2=lambda: kind, GetSpecificFeature2=sketch)


def model(*features, dirty=False):
    return NS(FeatureManager=NS(GetFeatures=lambda top: features), GetSaveFlag=dirty)


def tagged(doc, axes=core.SAME_AXES, omit=True, progress=None):
    return sync._extract_tagged(doc, omit, axes, core, lambda _: None, progress)


class SketchGeometryTests(unittest.TestCase):
    def assertPoint(self, actual, expected):
        for a,b in zip(actual, expected):
            self.assertAlmostEqual(a,b,places=10)

    def test_xy_xz_yz_and_translated_sketch(self):
        for rot, shift, end in [(IDENTITY,(0,0,0),(2,3,0)),
                                (XZ,(0,4,0),(2,4,3)),
                                (YZ,(5,0,0),(5,2,3))]:
            with self.subTest(rot=rot):
                doc=model(feature('Sketch1','ProfileFeature',[segment()],rot,shift))
                line=core.extract_sldprt_lines(doc,True,lambda _:None)[0]
                self.assertPoint(line.a,shift)
                self.assertPoint(line.b,end)
                self.assertEqual(tagged(doc)[0].b,line.b)

    def test_inclined_plane_and_axis_mapping_once(self):
        c=math.sqrt(0.5)
        rot=(c,0,c,0,1,0,-c,0,c)
        doc=model(feature('Inclinado','ProfileFeature',[segment()],rot,(4,5,6)))
        line=core.extract_sldprt_lines(doc,True,lambda _:None)[0]
        self.assertPoint(line.b,(4+2*c,8,6+2*c))
        result=tagged(doc,core.SW_TO_SAP)[0]
        self.assertPoint(result.b,(-6-2*c,-4-2*c,8))
        self.assertAlmostEqual(math.dist(result.a,result.b),math.sqrt(13))

    def test_3d_no_transform_required_and_old_id_unchanged(self):
        doc=model(feature('Croquis3D1','3DProfileFeature',[segment((1,2,3),(4,5,6),id=(5,9))]))
        line=tagged(doc)[0]
        self.assertEqual(line.key,'["Croquis3D1","LINE",[5,9]]')
        self.assertEqual((line.a,line.b),((1,2,3),(4,5,6)))

    def test_mixed_creation_and_link_matching(self):
        doc=model(feature('Plano','ProfileFeature',[segment((0,0,0),(1,0,0))],XZ,(0,2,0)),
                  feature('Espacial','3DProfileFeature',[segment((1,2,0),(1,2,3))]))
        # Test actual converter's path up to the SAP writer (only COM I/O mocked).
        with patch.object(core,'load_sldprt',side_effect=lambda path,omit,log: core.extract_sldprt_lines(doc,omit,log)), \
             patch.object(core,'write_sdb') as writer:
            self.assertEqual(core.convert(Path('a.sldprt'),Path('a.sdb'),0.01,True,core.AXIS_SW,core.SW_TO_SAP,lambda _:None),(3,2))
        nodes,edges=writer.call_args.args[1:3]
        self.assertEqual(len(nodes),3)
        points={f'P{i}': p for i,p in enumerate(nodes)}
        frames={f'F{i}':(f'P{a}',f'P{b}') for i,(a,b) in enumerate(edges)}
        lines=tagged(doc,core.SW_TO_SAP)
        self.assertEqual(len(sync.match_initial(lines,frames,points,1e-5)),2)
        self.assertNotEqual(lines[0].key,lines[1].key)

    def test_2d_edit_keeps_frame_identity_and_no_recreation(self):
        def read(length):
            return tagged(model(feature('Plano','ProfileFeature',[segment((0,0,0),(length,0,0))],XZ,(0,2,0))))
        old,new=read(1),read(2)
        self.assertEqual(old[0].key,new[0].key)
        points={'P1':old[0].a,'P2':old[0].b}
        frames={'F1':('P1','P2')}
        manifest={'segments':{old[0].key:{'frame':'F1','i':'P1','j':'P2'}},
                  'nodes':{'i':{'sap_point':'P1','xyz':old[0].a},'j':{'sap_point':'P2','xyz':old[0].b}}}
        result=plan(new,manifest,frames,points,1e-5)
        self.assertFalse(result.added or result.removed or result.new_points or result.remaps)
        self.assertEqual(result.targets['P2'],new[0].b)

    def test_construction_option_and_curves_consistent(self):
        f=feature('Plano','ProfileFeature',[segment(id=(1,)),segment(id=(2,),construction=True),segment(id=(3,),kind=1)])
        doc=model(f)
        for omit, count in [(True,1),(False,2)]:
            self.assertEqual(len(core.extract_sldprt_lines(doc,omit,lambda _:None)),count)
            self.assertEqual(len(tagged(doc,omit=omit)),count)
        # Once per sketch per extraction, not once per point/segment.
        self.assertEqual(f.GetSpecificFeature2.ModelToSketchTransform.Inverse.call_count,4)

    def test_empty_and_construction_only_errors(self):
        for doc, message in [(model(), '2D o 3D'),(model(feature('S','ProfileFeature',[segment(construction=True)])),'construcción')]:
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError,message): core.extract_sldprt_lines(doc,True,lambda _:None)
                with self.assertRaisesRegex(RuntimeError,message): tagged(doc)

    def test_invalid_transform_never_exports_partial_geometry(self):
        valid=feature('Valid','3DProfileFeature',[segment()])
        for invalid in [None, (0,)*16, (float('nan'),)*16, (1,2,3)]:
            f=feature('Malo','ProfileFeature',[segment()])
            f.GetSpecificFeature2.ModelToSketchTransform=NS(Inverse=NS(ArrayData=invalid))
            doc=model(valid,f)
            with self.assertRaisesRegex(RuntimeError,'croquis 2D Malo'): core.extract_sldprt_lines(doc,True,lambda _:None)
            with self.assertRaisesRegex(RuntimeError,'croquis 2D Malo'): tagged(doc)

    def test_missing_or_nonfinite_endpoint_fails_in_both_paths(self):
        for endpoint in [None,(float('inf'),0,0)]:
            doc=model(feature('Malo','3DProfileFeature',[segment(b=endpoint)]))
            with self.assertRaisesRegex(RuntimeError,'croquis 3D Malo'): core.extract_sldprt_lines(doc,True,lambda _:None)
            with self.assertRaisesRegex(RuntimeError,'croquis 3D Malo'): tagged(doc)

    def test_dirty_document_blocks_tagged_extraction(self):
        doc=model(feature('S','ProfileFeature',[segment()]),dirty=True)
        with self.assertRaisesRegex(RuntimeError,'sin guardar'): tagged(doc)

    def test_duplicate_ids_rejected(self):
        doc=model(feature('S','ProfileFeature',[segment(),segment()]))
        with self.assertRaisesRegex(RuntimeError,'duplicados'): tagged(doc)

    def test_fallback_finds_absorbed_2d_sketch(self):
        child=feature('Absorbido','ProfileFeature',[segment()])
        child.GetNextSubFeature=None
        child.GetFirstSubFeature=None
        parent=NS(GetTypeName2='Extrusion',GetNextFeature=None,GetFirstSubFeature=child)
        doc=NS(FirstFeature=parent,GetSaveFlag=False)
        self.assertEqual(len(tagged(doc)),1)

    def test_progress_remains_synchronized(self):
        progress=LogicalProgress('compare')
        events=[]
        tagged(model(feature('S','ProfileFeature',[segment()])),progress=events.append)
        self.assertEqual(events,[sg.EXTRACTION_PHASE+'…'])
        self.assertEqual(progress.update(events[0])[1],2)

    def test_callable_com_dispatch_is_not_called_again(self):
        class Dispatch:
            _oleobj_=object()
            def __call__(self): raise AssertionError('COM result must not be called')
        obj=Dispatch()
        self.assertIs(sg.sw_value(NS(GetSpecificFeature2=obj),'GetSpecificFeature2'),obj)
