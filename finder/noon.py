"""
Noon Food status check.

On 30 Dec 2026 food.noon.com and www.noon.com resolved (Akamai) but every connection from this
computer hung: Python, curl and a real Edge browser all got no answer, while Talabat and Google
worked. That points to the office network or Akamai blocking this connection, so Noon is not
searched yet. This check shows on the page whether Noon answers now; a Noon menu reader can be
added once it does.
"""
import time

import requests

NOON_URL = 'https://food.noon.com/uae-en/'
_cache = {'at': 0, 'result': None}


def noon_status(max_age=300):
    """{'reachable': bool, 'detail': str}, cached for max_age seconds (the check can take 8s)."""
    if _cache['result'] and time.time() - _cache['at'] < max_age:
        return _cache['result']
    try:
        r = requests.get(NOON_URL, timeout=8, headers={'User-Agent': 'Mozilla/5.0'})
        result = {'reachable': r.status_code < 500, 'detail': f'Answered with HTTP {r.status_code}'}
    except requests.exceptions.Timeout:
        result = {'reachable': False, 'detail': 'No answer from noon.com (connection timed out)'}
    except Exception as e:
        result = {'reachable': False, 'detail': f'Could not connect: {type(e).__name__}'}
    _cache.update(at=time.time(), result=result)
    return result
