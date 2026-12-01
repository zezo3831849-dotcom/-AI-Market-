# -*- coding: utf-8 -*-
"""
قياس سرعة أهم صفحات Market Manager وعدد استعلامات قاعدة البيانات لكل صفحة.

    python bench_market.py

بيطبع جدول: الصفحة، كود الرد، عدد الاستعلامات، الزمن بالمللي ثانية، حجم الصفحة.
"""

import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'market_core.settings')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.db import connection, reset_queries  # noqa: E402
from django.test import Client  # noqa: E402

from apps.inventory.models import Product, ProductBatch  # noqa: E402
from apps.sales.models import Sale, SaleItem  # noqa: E402

PAGES = [
    ('/', 'لوحة التحكم (Dashboard)'),
    ('/inventory/products/', 'دليل المنتجات'),
    ('/inventory/products/?q=حليب', 'دليل المنتجات - بحث'),
    ('/inventory/batches/', 'الدفعات'),
    ('/inventory/movements/', 'حركات المخزون'),
    ('/inventory/categories/', 'التصنيفات'),
    ('/sales/pos/', 'نقطة البيع (POS)'),
    ('/sales/api/products-catalog/', 'كتالوج POS (JSON)'),
    ('/sales/invoices/', 'الفواتير'),
    ('/intelligence/', 'مركز الذكاء الاصطناعي'),
    ('/intelligence/smart-offers/', 'العروض الذكية'),
    ('/suppliers/', 'الموردون'),
    ('/expenses/', 'المصروفات'),
    ('/financial-report/', 'التقرير المالي'),
]


def main():
    settings.DEBUG = True
    User = get_user_model()
    user = (User.objects.filter(is_superuser=True).first()
            or User.objects.filter(is_staff=True).first())
    if user is None:
        print('مفيش مستخدم admin في قاعدة البيانات. شغّل seed_market_data الأول.')
        return 1

    client = Client()
    client.force_login(user)

    products = Product.objects.count()
    batches = ProductBatch.objects.count()
    sales = Sale.objects.count()
    items = SaleItem.objects.count()
    db_size = os.path.getsize(os.path.join(BASE_DIR, 'db.sqlite3')) / (1024 * 1024) if os.path.exists(
        os.path.join(BASE_DIR, 'db.sqlite3')) else 0

    print()
    print(f'  المنتجات: {products:,}   الدفعات: {batches:,}   الفواتير: {sales:,}   '
          f'بنود الفواتير: {items:,}   حجم قاعدة البيانات: {db_size:.1f} MB')
    print()
    print(f'  {"الصفحة":<32} {"كود":>5} {"استعلام":>8} {"الزمن":>10} {"الحجم":>9}')
    print('  ' + '-' * 70)

    slow = []
    for path, label in PAGES:
        try:
            client.get(path)  # تسخين
            reset_queries()
            t0 = time.perf_counter()
            resp = client.get(path)
            elapsed = (time.perf_counter() - t0) * 1000
            queries = len(connection.queries)
        except Exception as exc:  # noqa: BLE001
            print(f'  {label:<32} {"ERR":>5}   {type(exc).__name__}: {exc}')
            continue
        size_kb = len(resp.content) / 1024
        print(f'  {label:<32} {resp.status_code:>5} {queries:>8,} {elapsed:>8.0f} ms {size_kb:>7.0f} KB')
        if elapsed > 800 or queries > 200:
            slow.append((label, queries, elapsed))

    print()
    if slow:
        print('  أبطأ الصفحات:')
        for label, q, ms in sorted(slow, key=lambda x: -x[2]):
            print(f'    - {label}: {ms:.0f} ms بـ {q:,} استعلام')
    else:
        print('  كل الصفحات سريعة (أقل من 800 مللي ثانية وأقل من 200 استعلام).')
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
