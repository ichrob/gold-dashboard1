"""Clock helpers from the pinned Render model, isolated from its database runtime."""
import math
from datetime import datetime

def finite(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0


def stamp(value):
    if finite(value): return value
    try:
        at=datetime.fromisoformat(value.replace('Z','+00:00'))
        return at.timestamp()*1000 if at.tzinfo else None
    except (TypeError,ValueError,AttributeError): return None

