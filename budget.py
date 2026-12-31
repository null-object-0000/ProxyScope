"""Bound test payload and estimated multiplier-adjusted charges in bytes."""
from decimal import Decimal, ROUND_CEILING
import re

MIB = 1 << 20
PAYLOAD = 3 * MIB // 4
MARKER = re.compile(r'(?:倍率\s*[:：]?\s*|(?<![\d.]))(\d+(?:\.\d+)?)\s*[x×]|倍率\s*[:：]?\s*(\d+(?:\.\d+)?)', re.I)


def multiplier(name):
    matches = [Decimal(a or b) for a,b in MARKER.findall(name)]
    return max(matches,default=None)


def cost(name):
    factor = max(Decimal(1),multiplier(name) or Decimal(1))
    return int((PAYLOAD*factor).to_integral_value(rounding=ROUND_CEILING))


def allocate(pools,limit):
    """Give each profile a low-cost first slot, then rotate in priority order."""
    remaining=limit
    queues={key:list(dict.fromkeys(names)) for key,names in pools.items()}
    selected={key:[] for key in pools}
    first=True
    while True:
        changed=False
        keys=sorted(queues,key=lambda k:min((cost(n) for n in queues[k]),default=limit+1)) if first else queues
        for key in keys:
            names=queues[key]
            if not names:
                continue
            name=min(names,key=cost) if first else next((n for n in names if cost(n)<=remaining),None)
            if name is None or cost(name)>remaining:
                continue
            remaining-=cost(name)
            selected[key].append(name)
            names.remove(name)
            changed=True
        if not changed:
            return selected,limit-remaining
        first=False
