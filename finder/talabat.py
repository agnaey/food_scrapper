"""
Talabat UAE menu crawler.

Talabat's pages carry their data in a Next.js __NEXT_DATA__ block:
  - /uae/restaurants/<areaId>/<slug>?cuisine=<slug>&page=N  -> vendors (branchId, name, cuisines)
  - /uae/restaurant/<branchId>/<slug>?aid=<areaId>          -> menuData.items (name, image, section)
Menus are cached in the database; a vendor is fetched again only after MENU_MAX_AGE_DAYS.
Requests are polite: a few at a time, with a short pause, and they stop on repeated errors.
"""
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta

import requests
from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone

from .matching import normalise

logger = logging.getLogger('finder.talabat')

BASE = 'https://www.talabat.com'
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                  'Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
}
MENU_MAX_AGE_DAYS = 7
# Talabat answers 429 "too many requests" after ~200 quick menu reads (measured 30 Dec 2026),
# so reads are spaced out and a 429 makes every worker wait before trying again.
WORKERS = 2
PAUSE_SECONDS = 1.2
MAX_RETRIES = 3
BACKOFF_SECONDS = 45
_NEXT_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)

_session = requests.Session()
_session.headers.update(HEADERS)

# One crawl at a time; the page polls this for progress
JOB = {'running': False}
_job_lock = threading.Lock()


_backoff_until = [0.0]


def _wait_for_backoff():
    delay = _backoff_until[0] - time.time()
    if delay > 0:
        _update(message=f'Talabat asked to slow down, waiting {int(delay)}s...')
        time.sleep(delay)
        _update(message='')


def _page_props(url):
    for attempt in range(MAX_RETRIES + 1):
        _wait_for_backoff()
        r = _session.get(url, timeout=25)
        if r.status_code == 429 and attempt < MAX_RETRIES:
            try:
                wait = min(300, max(BACKOFF_SECONDS, int(r.headers.get('Retry-After', 0))))
            except ValueError:
                wait = BACKOFF_SECONDS
            _backoff_until[0] = max(_backoff_until[0], time.time() + wait * (attempt + 1))
            logger.info('Talabat 429, backing off %ss (attempt %s)', wait * (attempt + 1), attempt + 1)
            continue
        break
    r.raise_for_status()
    m = _NEXT_RE.search(r.text)
    if not m:
        raise ValueError('Talabat page had no data block (layout changed or blocked)')
    return json.loads(m.group(1))['props']['pageProps'], r.url


def list_vendors(area_id, area_slug, cuisine, max_pages):
    """Vendors that deliver to the area and list the cuisine (first max_pages pages, 15 per page)."""
    vendors = []
    for page in range(1, max_pages + 1):
        url = f'{BASE}/uae/restaurants/{area_id}/{area_slug}?cuisine={cuisine}&page={page}'
        props, _ = _page_props(url)
        data = props.get('data') or {}
        batch = data.get('vendors') or []
        for v in batch:
            if v.get('isGrocery') or not v.get('branchId'):
                continue
            vendors.append({
                'branch_id': int(v['branchId']),
                'name': (v.get('name') or '').strip(),
                'cuisines': (v.get('cuisineString') or '').strip(),
                'slug': v.get('branchSlug') or v.get('restaurantSlug') or 'restaurant',
                'area_id': area_id,
            })
        total = data.get('totalVendors') or 0
        if not batch or page * (data.get('size') or 15) >= total:
            break
        time.sleep(PAUSE_SECONDS)
    return vendors


def fetch_menu(branch_id, slug, area_id):
    """Menu items with photos for one branch."""
    props, final_url = _page_props(f'{BASE}/uae/restaurant/{branch_id}/{slug}?aid={area_id}')
    menu = (props.get('initialMenuState') or {}).get('menuData') or {}
    if not menu and '/restaurant/' not in final_url:
        raise ValueError('Talabat sent the menu link to another page (branch closed?)')
    items = []
    for it in menu.get('items') or []:
        img = it.get('originalImage') or it.get('image') or ''
        name = (it.get('name') or '').strip()
        if not img or not name or not it.get('isWithImage', True):
            continue
        items.append({
            'talabat_id': int(it['id']),
            'name': name[:300],
            'description': (it.get('description') or '').strip()[:500],
            'section': (it.get('originalSection') or it.get('sectionName') or '').strip()[:200],
            'image_url': img.split('?')[0],
        })
    return items


def _save_menu(vendor, items):
    from .models import MenuItem
    with transaction.atomic():
        MenuItem.objects.filter(vendor=vendor).delete()
        MenuItem.objects.bulk_create([
            MenuItem(vendor=vendor, talabat_id=i['talabat_id'], name=i['name'],
                     description=i['description'], section=i['section'],
                     image_url=i['image_url'], norm=normalise(i['name']))
            for i in items
        ], ignore_conflicts=True)
        vendor.item_count = len(items)
        vendor.menu_fetched_at = timezone.now()
        vendor.error = ''
        vendor.save(update_fields=['item_count', 'menu_fetched_at', 'error'])


def _update(**kw):
    with _job_lock:
        JOB.update(kw)


def _bump(key, n=1):
    with _job_lock:
        JOB[key] = JOB.get(key, 0) + n


def crawl(cuisines=None, refresh=False):
    """
    Collect vendors for each (cuisine, pages) pair, then fetch their menus.
    Runs in a background thread.
    """
    from .models import Vendor
    close_old_connections()
    cuisines = cuisines or settings.TALABAT_CUISINES
    area_id, area_slug = settings.TALABAT_AREA
    try:
        _update(phase='Finding restaurants', done=0, total=len(cuisines), message='')
        found = {}
        for cuisine, max_pages in cuisines:
            try:
                for v in list_vendors(area_id, area_slug, cuisine, max_pages):
                    found.setdefault(v['branch_id'], v)
            except Exception as e:
                logger.warning('Vendor list failed for %s: %s', cuisine, e)
                _bump('errors')
            _bump('done')
            _update(restaurants=len(found))

        stale_before = timezone.now() - timedelta(days=MENU_MAX_AGE_DAYS)
        todo = []
        for v in found.values():
            vendor, _ = Vendor.objects.update_or_create(
                branch_id=v['branch_id'],
                defaults={'name': v['name'], 'cuisines': v['cuisines'], 'slug': v['slug'],
                          'area_id': v['area_id']})
            if refresh or not vendor.menu_fetched_at or vendor.menu_fetched_at < stale_before:
                todo.append(vendor)

        _update(phase='Reading menus', done=0, total=len(todo))
        consecutive_errors = [0]

        def work(vendor):
            close_old_connections()
            try:
                items = fetch_menu(vendor.branch_id, vendor.slug, vendor.area_id)
                _save_menu(vendor, items)
                consecutive_errors[0] = 0
                _bump('dishes', len(items))
            except Exception as e:
                consecutive_errors[0] += 1
                vendor.error = str(e)[:300]
                vendor.save(update_fields=['error'])
                _bump('errors')
                logger.warning('Menu failed for %s (%s): %s', vendor.name, vendor.branch_id, e)
            finally:
                time.sleep(PAUSE_SECONDS)
                _bump('done')
                close_old_connections()

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futures = [pool.submit(work, v) for v in todo]
            for f in as_completed(futures):
                if consecutive_errors[0] >= 8:
                    _update(message='Stopped early: Talabat refused many requests in a row. Try again later.')
                    for other in futures:
                        other.cancel()
                    break
        _update(phase='Finished')
    except Exception as e:
        logger.exception('Talabat crawl failed')
        _update(phase='Failed', message=str(e)[:300])
    finally:
        _update(running=False, finished=time.time())
        close_old_connections()


def start_crawl(refresh=False):
    """Start a crawl unless one is running. Returns False when already running."""
    with _job_lock:
        if JOB.get('running'):
            return False
        JOB.clear()
        JOB.update({'running': True, 'phase': 'Starting', 'done': 0, 'total': 0, 'restaurants': 0,
                    'dishes': 0, 'errors': 0, 'started': time.time(), 'message': ''})
    threading.Thread(target=crawl, kwargs={'refresh': refresh}, daemon=True).start()
    return True


def job_status():
    with _job_lock:
        return dict(JOB)
