import unittest
from contextlib import nullcontext
from tempfile import TemporaryDirectory
from pathlib import Path
import opportunity_research_view_v96 as v

class Mock:
    def __init__(self):self.texts=[];self.tables=[]
    def caption(self,x):self.texts.append(x)
    def dataframe(self,x,**kw):self.tables.append(x)
    def expander(self,x):return nullcontext()

class ViewTests(unittest.TestCase):
    def test_report(self):
        st=Mock();v.render(st)
        self.assertEqual(len(st.tables[0]),6)
        row=next(r for r in st.tables[0] if r['Signal']=='Combined opportunity')
        self.assertEqual(row['Original Top 3'],'15/33 (45.5%)')
        self.assertEqual(row['V96 Top 3'],'16/33 (48.5%)')
        self.assertEqual(row['V96 Top 10'],'40/110 (36.4%)')
        self.assertTrue(any('No production ranking changes' in t for t in st.texts))
    def test_unavailable(self):
        with TemporaryDirectory() as root:
            st=Mock();v.render(st,Path(root)/'missing.json')
            self.assertEqual(st.tables,[])
            self.assertIn('unavailable',st.texts[0])
if __name__=='__main__':unittest.main()
