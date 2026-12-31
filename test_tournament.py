import unittest
from unittest.mock import patch
from contextlib import nullcontext
import tournament as t


class ComparisonTests(unittest.TestCase):
    def test_bound_and_history(self):
        nodes=[{'name':str(i)} for i in range(30)]
        selected=t.shortlist(nodes,{'22':{'up':300}})
        self.assertEqual(len(selected),12)
        self.assertEqual(selected[0]['name'],'22')

    def test_unavailable(self):
        nodes=[dict(name=n) for n in 'abcd']
        with patch.object(t,'sandbox',return_value=nullcontext((None,None))),patch.object(t,'delay',side_effect=lambda c,n:dict(a=40,b=None,c=30,d=90)[n]),patch.object(t,'transfer',side_effect=lambda c,p,n:dict(node=n)):
            result=t.compare(nodes,2,lambda n:None)
            self.assertEqual([r['node'] for r in result],['c','a'])
