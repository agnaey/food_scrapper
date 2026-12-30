"""Finds photo candidates for a dish in the stored Talabat menus, and saves the chosen photo."""
import io
import ipaddress
import os
import re
import socket
import threading
import urllib.parse
from collections import defaultdict

import requests
from django.conf import settings
from django.utils import timezone
from PIL import Image

from .matching import expand_vocabulary, query_words, score
from .models import MenuItem

MAX_CANDIDATES = 40   # the page shows 10 and reveals the rest with "Show more"
MIN_SCORE = 0.6


class MenuIndex:
    """Word -> menu item ids, rebuilt when the number of stored menu items changes."""

    def __init__(self):
        self._lock = threading.Lock()
        self._signature = None
        self.by_word = {}
        self.rows = {}
        self.vocabulary = []
        self._results = {}        # (query, limit) -> candidates, cleared when menus change
        self._expanded = {}       # query word -> index words with a close spelling

    def _ensure(self):
        sig = (MenuItem.objects.count(), MenuItem.objects.order_by('-id').values_list('id', flat=True).first())
        if sig == self._signature:
            return
        with self._lock:
            if sig == self._signature:
                return
            by_word, rows = defaultdict(set), {}
            for row in MenuItem.objects.select_related('vendor').values_list(
                    'id', 'name', 'norm', 'image_url', 'section', 'vendor__name', 'vendor__branch_id'):
                rows[row[0]] = row
                for w in set(row[2].split()):
                    by_word[w].add(row[0])
            self.by_word, self.rows = dict(by_word), rows
            self.vocabulary = list(self.by_word.keys())
            self._results, self._expanded = {}, {}
            self._signature = sig

    def candidates(self, item, category, limit=MAX_CANDIDATES):
        self._ensure()
        q = query_words(item, category)
        if not q:
            return []
        cache_key = (tuple(q), limit)
        if cache_key in self._results:
            return self._results[cache_key]
        for w in q:
            if w not in self._expanded:
                self._expanded[w] = {k for k in expand_vocabulary([w], self.vocabulary) if k in self.by_word}
        # Words no Talabat menu uses at all (house names and brand words) are left out,
        # so they don't block the rest of the name from matching
        known = [w for w in q if self._expanded[w]]
        if known and len(known) < len(q):
            q = known
        ids = set()
        for w in q:
            for key in self._expanded[w]:
                ids |= self.by_word.get(key, set())
        scored = []
        for i in ids:
            _id, name, norm, image_url, section, vendor, branch = self.rows[i]
            s = score(q, norm)
            if s >= MIN_SCORE:
                scored.append((s, len(name), _id))
        scored.sort(key=lambda t: (-t[0], t[1]))
        out, seen_images = [], set()
        for s, _len, _id in scored:
            _id, name, norm, image_url, section, vendor, branch = self.rows[_id]
            if image_url in seen_images:
                continue
            seen_images.add(image_url)
            out.append({'id': _id, 'name': name, 'restaurant': vendor, 'section': section, 'site': 'Talabat',
                        'image_url': image_url, 'thumb_url': f'{image_url}?width=360',
                        'score': s, 'strong': s >= 0.9})
            if len(out) >= limit:
                break
        self._results[cache_key] = out
        return out

    def size(self):
        self._ensure()
        return len(self.rows)


INDEX = MenuIndex()


# ---- Saving -------------------------------------------------------------------------------

def _is_public_url(url):
    try:
        p = urllib.parse.urlparse(url)
        if p.scheme not in ('http', 'https') or not p.hostname:
            return False
        for info in socket.getaddrinfo(p.hostname, None):
            if not ipaddress.ip_address(info[4][0]).is_global:
                return False
        return True
    except Exception:
        return False


def _safe_name(text, limit=80):
    text = re.sub(r'[\\/:*?"<>|#%]+', ' ', text or '')
    text = re.sub(r'\s+', ' ', text).strip(' .')
    return text[:limit] or 'dish'


def save_photo(dish, image_url, source='Talabat', source_dish='', source_restaurant=''):
    """
    Downloads the photo (public addresses only, images only) into
    media/<Restaurant>/<No> - <Item>.jpg and records it on the dish.
    """
    if not _is_public_url(image_url):
        raise ValueError('That link is not a public web address.')
    r = requests.get(image_url, timeout=20, allow_redirects=False,
                     headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'image/*'})
    if r.status_code != 200:
        raise ValueError(f'The photo could not be downloaded (HTTP {r.status_code}).')
    if not r.headers.get('Content-Type', '').lower().startswith('image/') or len(r.content) > 20 * 1024 * 1024:
        raise ValueError('That link is not a photo.')
    try:
        img = Image.open(io.BytesIO(r.content))
        img.load()
    except Exception:
        raise ValueError('That link is not a readable photo.')
    if min(img.size) < 200:
        raise ValueError(f'Photo too small ({img.size[0]}x{img.size[1]}).')
    if img.mode not in ('RGB', 'L'):
        bg = Image.new('RGB', img.size, (255, 255, 255))
        rgba = img.convert('RGBA')
        bg.paste(rgba, mask=rgba.split()[-1])
        img = bg
    folder = _safe_name(dish.restaurant.name, 60)
    rel = f'{folder}/{dish.row:03d} - {_safe_name(dish.item)}.jpg'
    path = os.path.join(str(settings.MEDIA_ROOT), folder)
    os.makedirs(path, exist_ok=True)
    if dish.saved_file and dish.saved_file != rel:
        old = os.path.join(str(settings.MEDIA_ROOT), dish.saved_file)
        if os.path.isfile(old):
            os.remove(old)
    img.convert('RGB').save(os.path.join(str(settings.MEDIA_ROOT), rel), 'JPEG', quality=92)
    dish.status = dish.STATUS_SAVED
    dish.image_url = image_url
    dish.source = source
    dish.source_dish = source_dish[:300]
    dish.source_restaurant = source_restaurant[:200]
    dish.saved_file = rel
    dish.resolution = f'{img.size[0]}x{img.size[1]}'
    dish.saved_at = timezone.now()
    dish.save()
    return dish


def remove_photo(dish):
    if dish.saved_file:
        p = os.path.join(str(settings.MEDIA_ROOT), dish.saved_file)
        if os.path.isfile(p):
            os.remove(p)
    dish.status = dish.STATUS_MISSING
    dish.image_url = dish.source = dish.source_dish = dish.source_restaurant = ''
    dish.saved_file = dish.resolution = ''
    dish.saved_at = None
    dish.save()
