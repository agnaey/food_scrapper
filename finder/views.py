import io
import json
import logging
import os
import zipfile

import pandas as pd
from django.conf import settings
from django.db.models import Count, Max, Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_POST

from . import talabat
from .importer import ImportErrorForUser, import_workbook
from .models import Dish, MenuItem, Restaurant, Vendor
from .noon import noon_status
from .search import INDEX, remove_photo, save_photo

logger = logging.getLogger('finder.views')
FILTERS = ('missing', 'saved', 'skipped', 'all')


def _restaurant_stats():
    return Restaurant.objects.annotate(
        total=Count('dishes'),
        saved=Count('dishes', filter=Q(dishes__status=Dish.STATUS_SAVED)),
        skipped=Count('dishes', filter=Q(dishes__status=Dish.STATUS_SKIPPED)),
    )


def _index_stats():
    agg = Vendor.objects.filter(menu_fetched_at__isnull=False).aggregate(
        menus=Count('id'), last=Max('menu_fetched_at'))
    return {'menus': agg['menus'] or 0, 'last': agg['last'], 'dishes': MenuItem.objects.count(),
            'failed': Vendor.objects.exclude(error='').count()}


@require_GET
def home(request):
    restaurants = list(_restaurant_stats())
    total = sum(r.total for r in restaurants)
    saved = sum(r.saved for r in restaurants)
    for r in restaurants:
        r.pct = round(100 * r.saved / r.total) if r.total else 0
        r.left = r.total - r.saved - r.skipped
    return render(request, 'finder/home.html', {
        'restaurants': restaurants,
        'total': total, 'saved': saved,
        'pct': round(100 * saved / total, 1) if total else 0,
        'index': _index_stats(),
        'job': talabat.job_status(),
        'default_workbook': settings.DEFAULT_WORKBOOK.name if settings.DEFAULT_WORKBOOK.exists() else '',
        'cuisines': settings.TALABAT_CUISINES,
    })


@require_GET
def restaurant_view(request, pk):
    restaurant = get_object_or_404(_restaurant_stats(), pk=pk)
    flt = request.GET.get('show', 'missing')
    if flt not in FILTERS:
        flt = 'missing'
    dishes = restaurant.dishes.all()
    if flt != 'all':
        dishes = dishes.filter(status=flt)
    rows = []
    index_ready = INDEX.size() > 0
    for d in dishes:
        cands = INDEX.candidates(d.item, d.category) if (index_ready and d.status != Dish.STATUS_SAVED) else []
        rows.append({'dish': d, 'candidates': cands})
    return render(request, 'finder/restaurant.html', {
        'restaurant': restaurant, 'rows': rows, 'show': flt, 'index_ready': index_ready,
        'restaurants': _restaurant_stats(),
        'counts': {
            'missing': restaurant.total - restaurant.saved - restaurant.skipped,
            'saved': restaurant.saved, 'skipped': restaurant.skipped, 'all': restaurant.total,
        },
    })


# ---- JSON API (writes are guarded by AppWriteGuardMiddleware) ------------------------------

def _json_body(request):
    try:
        return json.loads(request.body or b'{}')
    except ValueError:
        return {}


def _dish_json(d):
    return {'id': d.id, 'status': d.status, 'media_url': d.media_url, 'resolution': d.resolution,
            'source': d.source, 'source_dish': d.source_dish, 'source_restaurant': d.source_restaurant}


@require_POST
def api_import(request):
    try:
        if request.FILES.get('file'):
            f = request.FILES['file']
            if not f.name.lower().endswith(('.xlsx', '.xls')):
                return JsonResponse({'error': 'Please choose an Excel file (.xlsx).'}, status=400)
            counts = import_workbook(f)
        else:
            if not settings.DEFAULT_WORKBOOK.exists():
                return JsonResponse({'error': 'The default workbook was not found. Upload it instead.'}, status=400)
            with open(settings.DEFAULT_WORKBOOK, 'rb') as f:
                counts = import_workbook(f)
    except ImportErrorForUser as e:
        return JsonResponse({'error': str(e)}, status=400)
    return JsonResponse({'ok': True, 'restaurants': counts})


@require_POST
def api_talabat_start(request):
    started = talabat.start_crawl(refresh=bool(_json_body(request).get('refresh')))
    return JsonResponse({'ok': True, 'started': started, 'job': talabat.job_status()})


@require_GET
def api_talabat_status(request):
    return JsonResponse({'job': talabat.job_status(), 'index': {
        k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in _index_stats().items()}})


@require_GET
def api_noon_status(request):
    return JsonResponse(noon_status())


@require_GET
def api_candidates(request, pk):
    dish = get_object_or_404(Dish, pk=pk)
    q = (request.GET.get('q') or '').strip()[:120]
    return JsonResponse({'candidates': INDEX.candidates(q or dish.item, '' if q else dish.category)})


@require_POST
def api_save(request, pk):
    dish = get_object_or_404(Dish.objects.select_related('restaurant'), pk=pk)
    body = _json_body(request)
    url = (body.get('image_url') or '').strip()
    source = body.get('source') or 'Talabat'
    if source not in ('Talabat', 'Noon', 'Pasted link'):
        source = 'Pasted link'
    try:
        save_photo(dish, url, source=source, source_dish=body.get('source_dish') or '',
                   source_restaurant=body.get('source_restaurant') or '')
    except ValueError as e:
        return JsonResponse({'error': str(e)}, status=400)
    except Exception as e:
        logger.warning('Saving photo for dish %s failed: %s', dish.id, e)
        return JsonResponse({'error': 'The photo could not be saved. Try another one.'}, status=502)
    return JsonResponse({'ok': True, 'dish': _dish_json(dish)})


@require_POST
def api_skip(request, pk):
    dish = get_object_or_404(Dish, pk=pk)
    dish.status = Dish.STATUS_MISSING if dish.status == Dish.STATUS_SKIPPED else Dish.STATUS_SKIPPED
    dish.save(update_fields=['status'])
    return JsonResponse({'ok': True, 'dish': _dish_json(dish)})


@require_POST
def api_remove(request, pk):
    dish = get_object_or_404(Dish, pk=pk)
    remove_photo(dish)
    return JsonResponse({'ok': True, 'dish': _dish_json(dish)})


# ---- Downloads ---------------------------------------------------------------------------

def _dishes_for_download(pk):
    qs = Dish.objects.select_related('restaurant')
    if pk:
        qs = qs.filter(restaurant_id=pk)
    return qs


@require_GET
def export_excel(request, pk=None):
    rows = [{
        'Restaurant': d.restaurant.name, 'No.': d.row, 'Item': d.item, 'Category': d.category,
        'Price (AED)': float(d.price) if d.price is not None else None, 'Dashboard page': d.dashboard_page,
        'Status': d.get_status_display(), 'Photo file': d.saved_file, 'Resolution': d.resolution,
        'Source': d.source, 'Source dish': d.source_dish, 'Source restaurant': d.source_restaurant,
        'Photo link': d.image_url,
    } for d in _dishes_for_download(pk)]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as xw:
        df = pd.DataFrame(rows)
        df.to_excel(xw, index=False, sheet_name='Dish photos')
        ws = xw.sheets['Dish photos']
        for col, width in zip('ABCDEFGHIJKLM', (24, 6, 30, 22, 11, 9, 14, 44, 11, 10, 34, 30, 60)):
            ws.column_dimensions[col].width = width
        ws.freeze_panes = 'A2'
    name = 'dish_photos.xlsx' if not pk else f'dish_photos_{pk}.xlsx'
    resp = HttpResponse(buf.getvalue(),
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{name}"'
    return resp


@require_GET
def download_zip(request, pk=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for d in _dishes_for_download(pk).filter(status=Dish.STATUS_SAVED).exclude(saved_file=''):
            p = os.path.join(str(settings.MEDIA_ROOT), d.saved_file)
            if os.path.isfile(p):
                zf.write(p, d.saved_file)
    resp = HttpResponse(buf.getvalue(), content_type='application/zip')
    resp['Content-Disposition'] = f'attachment; filename="dish_photos{"_" + str(pk) if pk else ""}.zip"'
    return resp
