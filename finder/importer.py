"""Reads the 'missing photos' workbook: one sheet per restaurant, columns No., Item, Category, Price, Dashboard page."""
import pandas as pd
from django.db import transaction

from .models import Dish, Restaurant

COLUMN_ALIASES = {
    'row': ('no.', 'no', '#', 'sl', 'sl.no', 's.no'),
    'item': ('item', 'item name', 'dish', 'name', 'menu item'),
    'category': ('category', 'section'),
    'price': ('price (aed)', 'price', 'aed'),
    'dashboard_page': ('dashboard page', 'page'),
}


class ImportErrorForUser(ValueError):
    """A problem with the file, worded for the page."""


def _find_columns(df):
    found = {}
    lower = {str(c).strip().lower(): c for c in df.columns}
    for key, aliases in COLUMN_ALIASES.items():
        for a in aliases:
            if a in lower:
                found[key] = lower[a]
                break
    return found


def _num(v, cast):
    try:
        if pd.isna(v):
            return None
        return cast(v)
    except (TypeError, ValueError):
        return None


def import_workbook(file_obj):
    """
    Adds or updates dishes from every sheet. Photos already saved are kept when a dish is
    re-imported with the same row number and name. Returns {restaurant: dishes} counts.
    """
    try:
        sheets = pd.read_excel(file_obj, sheet_name=None)
    except Exception as e:
        raise ImportErrorForUser(f'Could not read the file as Excel ({type(e).__name__}).')
    counts = {}
    with transaction.atomic():
        for sheet_name, df in sheets.items():
            df = df.dropna(how='all')
            cols = _find_columns(df)
            if 'item' not in cols:
                continue
            restaurant, _ = Restaurant.objects.get_or_create(name=str(sheet_name).strip())
            n = 0
            for idx, r in enumerate(df.itertuples(index=False), start=1):
                rowvals = dict(zip(df.columns, r))
                item = str(rowvals.get(cols['item']) or '').strip()
                if not item or item.lower() == 'nan':
                    continue
                row = _num(rowvals.get(cols.get('row')), int) if 'row' in cols else None
                row = row or idx
                defaults = {
                    'item': item[:300],
                    'category': str(rowvals.get(cols.get('category'), '') or '').strip()[:200]
                    if 'category' in cols else '',
                    'price': _num(rowvals.get(cols.get('price')), float) if 'price' in cols else None,
                    'dashboard_page': _num(rowvals.get(cols.get('dashboard_page')), int)
                    if 'dashboard_page' in cols else None,
                }
                dish = Dish.objects.filter(restaurant=restaurant, row=row).first()
                if dish and dish.item != defaults['item']:
                    # Same row number, different dish: start fresh for this row
                    dish.status, dish.image_url, dish.saved_file = Dish.STATUS_MISSING, '', ''
                if dish:
                    for k, v in defaults.items():
                        setattr(dish, k, v)
                    dish.save()
                else:
                    Dish.objects.create(restaurant=restaurant, row=row, **defaults)
                n += 1
            counts[restaurant.name] = n
    if not counts:
        raise ImportErrorForUser('No sheet had an "Item" column.')
    return counts
