import unittest, sys, json, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'blender-director'/'scripts'))
import director as d
import beats

class Shots(unittest.TestCase):
    def setUp(self):
        self.f=d.newfilm(3600,10,24,'1920x1080','clay','Test')

    def test_hour(self):
        rows=list(d.timeline(self.f))
        self.assertEqual(len(rows),360)
        self.assertEqual(rows[-1]['offset']+rows[-1]['frames'],86400)
        self.assertEqual(len(d.select(self.f,seq='seq060')),6)

    def test_partial_last_shot(self):
        f=d.newfilm(10.5,5,24,'1280x720','ink','End')
        self.assertEqual([s['frames'] for s in d.timeline(f)],[120,120,12])

    def test_selective_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            r=Path(folder)
            (r/'stage.py').write_text('# private stage')
            shots=list(d.timeline(self.f))[:2]
            first=[d.recipe(r,self.f,s) for s in shots]
            self.f['shots'][1]['action']='look up'
            last=[d.recipe(r,self.f,s) for s in list(d.timeline(self.f))[:2]]
            self.assertEqual(first[0],last[0])
            self.assertNotEqual(first[1],last[1])

    def test_rejects_duplicate_ids_and_paths(self):
        for bad in ['s0002','../source','S0002']:
            self.f['shots'][0]['id']=bad
            with self.assertRaises(ValueError): d.validate(self.f)

    def test_reaction_timing(self):
        self.assertEqual(beats.blink(10,10),1)
        self.assertEqual(beats.blink(16,10),0)
        self.assertTrue(0<beats.curve(3,(1,0),(5,1))<1)
        rows=(1,0,5),(5,1,3),(9,0,3)
        self.assertEqual([beats.curve(f,*rows) for f in (0,5,9)],[(0,5),(1,3),(0,3)])
        self.assertLess(beats.curve(1.1,*rows)[0],beats.curve(1.1,*rows,rest=False)[0])

if __name__=='__main__':unittest.main()
