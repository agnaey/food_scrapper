import io
import shutil
import tempfile
from unittest.mock import MagicMock, patch

import pandas as pd
from django.test import Client, TestCase, override_settings
from PIL import Image

from .importer import import_workbook
from .matching import normalise, query_words, score
from .models import Dish, MenuItem, Restaurant, Vendor
from .search import INDEX


def _workbook():
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as xw:
        pd.DataFrame({'No.': [1, 2, 3], 'Item': ['Kerala Poratta', 'Orange', 'Zinker Berger'],
                      'Category': ['Breakfast', 'Fresh Juices', 'Burgers'], 'Price (AED)': [18.75, 10, 18],
                      'Dashboard page': [1, 2, 3]}).to_excel(xw, sheet_name='Demo Kitchen', index=False)
    buf.seek(0)
    return buf


def _jpeg(size=(810, 540)):
    buf = io.BytesIO()
    Image.new('RGB', size, (200, 120, 40)).save(buf, 'JPEG')
    return buf.getvalue()


class MatchingTests(TestCase):
    def test_spelling_variants_match(self):
        pairs = [('Kerala Poratta', 'Kerala Paratha'), ('Chicken Kuruma', 'Chicken Korma'),
                 ('Zinker Berger', 'Zinger Burger'), ('Omelettte Poratta', 'Omlette Parotta'),
                 ('Bluberry Mojito', 'Blueberry Mojito'), ('Normal Chi. Biriyani', 'Chicken Biryani'),
                 ('Veg. in Schezwan Sauce', 'Veg Szechuan')]
        for ours, theirs in pairs:
            self.assertGreaterEqual(score(query_words(ours), normalise(theirs)), 0.9, (ours, theirs))

    def test_short_names_use_category(self):
        self.assertEqual(query_words('Orange', 'Fresh Juices'), ['orange', 'juice'])
        self.assertEqual(query_words('Oreo', 'Crushed Milk Shake'), ['oreo', 'milkshake'])
        self.assertLess(score(query_words('Oreo', 'Crushed Milk Shake'), normalise('Oreo Cheesecake')), 0.9)

    def test_option_number_and_wrong_dish(self):
        self.assertEqual(query_words('Mutton Mandi #1', 'Mandi Sp.'), ['mutton', 'mandi'])
        self.assertEqual(score(query_words('Beef Fry'), normalise('Chicken Fry')), 0.0)


class FlowTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        import_workbook(_workbook())
        v = Vendor.objects.create(branch_id=1, name='Kerala Hotel', slug='kerala-hotel')
        for i, name in enumerate(['Kerala Paratha', 'Orange Juice', 'Zinger Burger', 'Orange Cake']):
            MenuItem.objects.create(vendor=v, talabat_id=i, name=name, image_url=f'https://talabat.dhmedia.io/{i}.jpg',
                                    norm=normalise(name))
        self.dish = Dish.objects.get(item='Orange')
        self.c = Client()

    def post(self, url, data=None, **extra):
        extra.setdefault('HTTP_X_PLATE_APP', '1')
        return self.c.post(url, data or {}, content_type='application/json', **extra)

    def test_import_creates_restaurant_and_dishes(self):
        self.assertEqual(Restaurant.objects.get().dishes.count(), 3)

    def test_candidates_find_the_drink_not_the_cake(self):
        names = [c['name'] for c in INDEX.candidates('Orange', 'Fresh Juices')]
        self.assertEqual(names[0], 'Orange Juice')
        self.assertNotIn('Orange Cake', names)

    def test_pages_render(self):
        r = Restaurant.objects.get()
        self.assertEqual(self.c.get('/').status_code, 200)
        page = self.c.get(f'/r/{r.pk}/')
        self.assertContains(page, 'Orange Juice')
        self.assertContains(page, 'Kerala Paratha')

    def test_writes_need_app_header(self):
        resp = self.c.post(f'/api/dish/{self.dish.pk}/skip/', content_type='application/json')
        self.assertEqual(resp.status_code, 403)
        resp = self.post(f'/api/dish/{self.dish.pk}/skip/', HTTP_ORIGIN='https://evil.example')
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.post(f'/api/dish/{self.dish.pk}/skip/').status_code, 200)

    def test_save_downloads_photo_into_restaurant_folder(self):
        fake = MagicMock(status_code=200, content=_jpeg(), headers={'Content-Type': 'image/jpeg'})
        with override_settings(MEDIA_ROOT=self.media), patch('finder.search.requests.get', return_value=fake), \
                patch('finder.search._is_public_url', return_value=True):
            resp = self.post(f'/api/dish/{self.dish.pk}/save/', {'image_url': 'https://talabat.dhmedia.io/1.jpg',
                                                                'source_dish': 'Orange Juice',
                                                                'source_restaurant': 'Kerala Hotel'})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.dish.refresh_from_db()
        self.assertEqual(self.dish.status, 'saved')
        self.assertEqual(self.dish.saved_file, 'Demo Kitchen/002 - Orange.jpg')
        self.assertEqual(self.dish.resolution, '810x540')

    def test_save_refuses_private_address(self):
        resp = self.post(f'/api/dish/{self.dish.pk}/save/', {'image_url': 'http://192.168.10.20/x.jpg'})
        self.assertEqual(resp.status_code, 400)
        self.dish.refresh_from_db()
        self.assertEqual(self.dish.status, 'missing')

    def test_save_refuses_non_image(self):
        fake = MagicMock(status_code=200, content=b'<html>', headers={'Content-Type': 'text/html'})
        with patch('finder.search.requests.get', return_value=fake), patch('finder.search._is_public_url', return_value=True):
            resp = self.post(f'/api/dish/{self.dish.pk}/save/', {'image_url': 'https://example.com/page'})
        self.assertEqual(resp.status_code, 400)

    def test_exports(self):
        r = Restaurant.objects.get()
        x = self.c.get(f'/r/{r.pk}/export.xlsx')
        self.assertEqual(x.status_code, 200)
        df = pd.read_excel(io.BytesIO(x.content))
        self.assertEqual(list(df['Item']), ['Kerala Poratta', 'Orange', 'Zinker Berger'])
        self.assertEqual(self.c.get('/photos.zip').status_code, 200)
