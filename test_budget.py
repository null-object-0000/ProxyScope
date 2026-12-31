import unittest
from budget import allocate,cost,PAYLOAD,MIB


class Budget(unittest.TestCase):
    def test_rates(self):
        for name,rate in [('Node丨3x HK',3),('Node[倍率:0.6]',1),('倍率：2',2),('未知',1),('2.5×',2.5)]:
            self.assertEqual(cost(name),PAYLOAD*rate)

    def test_coverage(self):
        pools={'a':['fast 5x','b','c'],'b':['xx 2x'],'c':['z']}
        selected,used=allocate(pools,3*MIB)
        self.assertEqual(selected,{'a':['b'],'b':['xx 2x'],'c':['z']})
        self.assertEqual(used,3*MIB)

    def test_limit(self):
        pools={'a':['a','b','a','c','4x'],'b':['1.2x','2x','3x']}
        for limit in range(0,15*MIB,19297):
            selected,used=allocate(pools,limit)
            self.assertLessEqual(used,limit)
            self.assertEqual(used,sum(cost(n) for names in selected.values() for n in names))

    def test_expensive_substitute_and_failed_attempt(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        import tournament as t
        charged=[]
        nodes=[dict(name=n) for n in ['5x','1x','2x']]
        with patch.object(t,'sandbox',return_value=nullcontext((None,None))),patch.object(t,'delay',side_effect=lambda c,n:{'5x':10,'1x':40,'2x':50}[n]),patch.object(t,'transfer',side_effect=TimeoutError):
            rows=t.compare(nodes,2,charged.append,ceilings=[PAYLOAD,2*PAYLOAD])
        self.assertEqual(charged,['1x','2x'])
        self.assertFalse(rows)
