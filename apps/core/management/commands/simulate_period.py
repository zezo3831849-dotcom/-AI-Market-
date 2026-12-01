"""
محاكاة فترة تشغيل كاملة (بيانات مولّدة، مش حقيقية).

الاستخدام:
    set MM_DB_PATH=sim_demo.sqlite3        (ويندوز)   |   export MM_DB_PATH=sim_demo.sqlite3
    python manage.py migrate
    python manage.py simulate_period --days 120 --seed 42
    python manage.py simulation_report      (يكتب sim_results.json)

الأمر ده بيرفض يشتغل على قاعدة البيانات الأصلية (db.sqlite3) إلا لو كتبت --force.
كل البيانات المولّدة اسمها فيه [محاكاة] / كودها بيبدأ بـ SIM-.
الفواتير والحركات والدفعات بتتسجل من خلال نفس دوال النظام (process_sale / process_return)
والتاريخ بيتزاحف لورا عشان الميزات اللي بتعتمد على "النهارده" تشتغل عادي.
"""
import json
import random
from contextlib import contextmanager
from datetime import datetime, timedelta, date, time
from decimal import Decimal
from unittest import mock

import numpy as np
from django.conf import settings as dj_settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import User
from apps.core.models import SystemSettings
from apps.expenses.models import ExpenseCategory, OperatingExpense
from apps.intelligence.models import CalendarEvent
from apps.intelligence.services import run_complete_ai_pipeline, run_ai_restock_analyzer, run_ai_smart_offers_generator
from apps.intelligence import services as _ai_svc
from apps.intelligence.models import AIRecommendation, RecommendationDecision
import re
from apps.inventory.models import (Category, Warehouse, Product, ProductBatch,
                                   InventoryMovement, BarcodeEvent, PriceScan)
from apps.sales.models import Sale, SaleItem
from apps.sales.services import process_sale, process_return, InsufficientStockError
from apps.suppliers.models import Supplier, SupplierSchedule, PurchaseOrder, PurchaseOrderItem, SpecialDeal

TAG = '[محاكاة]'

CATS = ['ألبان وأجبان', 'مشروبات وعصائر', 'بقوليات وسلع أساسية', 'زيوت وسمن', 'منظفات',
        'حلويات ومقرمشات', 'أدوات مدرسية', 'مأكولات مجمدة وآيس كريم']
# (code, اسم, مهلة التوريد بالأيام, أيام زيارة المندوب/التوريد صباحاً، الجمعة ممنوعة)
SUPS = [('SIM-S1', 'جهينة (محاكاة)', 1, ['SAT', 'MON', 'WED']), ('SIM-S2', 'دومتي (محاكاة)', 1, ['SUN', 'TUE', 'THU']),
        ('SIM-S3', 'صافولا (محاكاة)', 2, ['SAT', 'TUE']), ('SIM-S4', 'موزع عام (محاكاة)', 1, ['SUN', 'WED', 'SAT']),
        ('SIM-S5', 'مكتبة الجملة (محاكاة)', 2, ['SUN', 'THU'])]
PYDAY = {'MON': 0, 'TUE': 1, 'WED': 2, 'THU': 3, 'FRI': 4, 'SAT': 5, 'SUN': 6}
# توزيع الطلب على ساعات اليوم (محل شغال 24/7، ذروة مسائية، هدوء بعد منتصف الليل)
HOUR_W = [0.4, 0.25, 0.15, 0.1, 0.1, 0.2, 0.6, 1.2, 2, 3, 4, 5, 6, 6, 6, 6.5, 7.5, 9, 10, 10, 9.5, 8, 5.5, 2.5]
# (code, اسم, name_en, فهرس التصنيف, وحدة, تكلفة, سعر, طلب يومي أساسي, عمر الصلاحية بالأيام, فهرس المورد, بروفايل)
# المورد: 0 جهينة 1 دومتي 2 صافولا 3 موزع 4 مكتبة. ملاحظة: الفهرس هنا بعد التعديل أدناه
P = [
 ('SIM-001', 'حليب كامل الدسم 1 لتر', 'Milk 1L', 0, 'piece', 30, 38, 22, 10, 0, 'star'),
 ('SIM-002', 'لبن زبادي 105 جم', 'Yogurt cup', 0, 'piece', 5.5, 8, 30, 12, 0, 'nearexp'),
 ('SIM-003', 'جبنة رومي 250 جم', 'Roumy cheese', 0, 'pack', 62, 85, 5, 45, 1, 'normal'),
 ('SIM-004', 'جبنة قريش 500 جم', 'Feta 500g', 0, 'pack', 48, 62, 8, 20, 1, 'normal'),
 ('SIM-005', 'قشطة 150 جم', 'Cream 150g', 0, 'pack', 18, 27, 2, 14, 1, 'slow'),
 ('SIM-006', 'عصير مانجو 1 لتر', 'Mango juice 1L', 1, 'piece', 22, 32, 14, 120, 0, 'summer'),
 ('SIM-007', 'مياه معدنية 1.5 لتر', 'Water 1.5L', 1, 'piece', 5, 8, 40, 365, 3, 'summer'),
 ('SIM-008', 'مشروب غازي 1 لتر', 'Soda 1L', 1, 'piece', 13, 19, 18, 240, 3, 'summer'),
 ('SIM-009', 'شاي 100 كيس', 'Tea 100', 1, 'box', 55, 78, 7, 540, 2, 'winter'),
 ('SIM-010', 'نسكافيه 200 جم', 'Coffee 200g', 1, 'pack', 150, 205, 1.2, 540, 2, 'winter'),
 ('SIM-011', 'عصير تفاح فاخر 1 لتر', 'Premium apple juice', 1, 'piece', 38, 69, 2.5, 120, 0, 'overpriced'),
 ('SIM-012', 'أرز مصري 1 كجم', 'Rice 1kg', 2, 'kg', 28, 35, 25, 540, 2, 'star'),
 ('SIM-013', 'سكر 1 كجم', 'Sugar 1kg', 2, 'kg', 27, 32, 20, 720, 2, 'star'),
 ('SIM-014', 'عدس أصفر 500 جم', 'Lentils 500g', 2, 'pack', 22, 29, 6, 540, 2, 'normal'),
 ('SIM-015', 'مكرونة 400 جم', 'Pasta 400g', 2, 'pack', 9, 13, 18, 540, 2, 'normal'),
 ('SIM-016', 'فول مدمس معلب', 'Canned fava', 2, 'piece', 11, 15, 9, 540, 2, 'normal'),
 ('SIM-017', 'ياميش رمضان (خلطة)', 'Ramadan nuts mix', 2, 'pack', 90, 135, 0.6, 270, 3, 'feast'),
 ('SIM-018', 'تمر مجهول 500 جم', 'Dates 500g', 2, 'pack', 70, 98, 1.0, 270, 3, 'feast'),
 ('SIM-019', 'دقيق 1 كجم', 'Flour 1kg', 2, 'kg', 17, 22, 12, 365, 2, 'costup'),
 ('SIM-020', 'زيت عباد الشمس 1 لتر', 'Sunflower oil 1L', 3, 'piece', 62, 78, 14, 540, 2, 'costup'),
 ('SIM-021', 'سمن نباتي 1 كجم', 'Ghee 1kg', 3, 'pack', 70, 92, 5, 540, 2, 'normal'),
 ('SIM-022', 'زيت زيتون 500 مل', 'Olive oil 500ml', 3, 'piece', 175, 260, 0.7, 720, 2, 'dead'),
 ('SIM-023', 'منظف أرضيات 1 لتر', 'Floor cleaner', 4, 'piece', 28, 42, 6, 720, 3, 'normal'),
 ('SIM-024', 'سائل جلى 750 مل', 'Dish soap', 4, 'piece', 22, 34, 9, 720, 3, 'normal'),
 ('SIM-025', 'مسحوق غسيل 3 كجم', 'Detergent 3kg', 4, 'pack', 105, 148, 3, 720, 3, 'normal'),
 ('SIM-026', 'معطر جو', 'Air freshener', 4, 'piece', 25, 45, 0.25, 720, 3, 'dead'),
 ('SIM-027', 'شيبسي كبير', 'Chips large', 5, 'piece', 8, 12, 30, 150, 3, 'school'),
 ('SIM-028', 'شيكولاتة ألواح', 'Chocolate bar', 5, 'piece', 11, 17, 18, 270, 3, 'normal'),
 ('SIM-029', 'بسكويت بالتمر', 'Date biscuit', 5, 'piece', 4.5, 7, 22, 270, 3, 'school'),
 ('SIM-030', 'حلويات موسمية علبة', 'Seasonal sweets box', 5, 'box', 55, 90, 1.5, 60, 3, 'feast'),
 ('SIM-031', 'شوكولاتة فاخرة علبة', 'Luxury chocolate box', 5, 'box', 160, 290, 0.4, 365, 3, 'dead'),
 ('SIM-032', 'كراسة 80 ورقة', 'Notebook 80p', 6, 'piece', 6, 10, 1.0, None, 4, 'school'),
 ('SIM-033', 'علبة أقلام 12', 'Pen box', 6, 'box', 20, 35, 0.7, None, 4, 'school'),
 ('SIM-034', 'شنطة مدرسية', 'School bag', 6, 'piece', 150, 260, 0.15, None, 4, 'school'),
 ('SIM-035', 'آيس كريم عائلي', 'Ice cream tub', 7, 'piece', 42, 65, 5, 180, 0, 'summer'),
 ('SIM-036', 'بطاطس مجمدة 1 كجم', 'Frozen fries', 7, 'pack', 40, 58, 4, 270, 0, 'normal'),
 ('SIM-037', 'دجاج مجمد 1 كجم', 'Frozen chicken', 7, 'kg', 85, 108, 6, 180, 0, 'winter'),
 ('SIM-038', 'شوربة جاهزة (منتج جديد)', 'Instant soup (new)', 2, 'pack', 8, 14, 7, 365, 2, 'launch'),
 ('SIM-039', 'مكسرات محمصة', 'Roasted nuts', 5, 'pack', 35, 55, 4, 120, 3, 'winter'),
 ('SIM-040', 'تونة معلبة', 'Canned tuna', 2, 'piece', 38, 48, 8, 720, 2, 'normal'),
]


def _in(d, a, b):
    return date(*a) <= d <= date(*b)


def season_mult(profile, d, day0):
    """مضاعف الطلب الموسمي (افتراضات المحاكاة، مش حقيقة). تقريبي للمواسم المتغيرة (رمضان والأعياد والمولد)."""
    m = 1.0
    doy = (d.month, d.day)
    if profile == 'summer':
        if (6, 1) <= doy < (9, 20): m = 1.45
        elif (9, 20) <= doy < (10, 20) or (5, 1) <= doy < (6, 1): m = 1.0
        else: m = 0.6
    if profile == 'winter':
        if doy >= (10, 25) or doy < (3, 1): m = 1.5
        elif (3, 1) <= doy < (5, 1) or (10, 1) <= doy < (10, 25): m = 0.9
        else: m = 0.75
    if profile == 'school':
        if (9, 10) <= doy <= (10, 5): m = 4.0
        elif (8, 25) <= doy < (9, 10): m = 1.8
        elif (2, 1) <= doy <= (2, 10): m = 1.5  # بداية الترم التاني
        else: m = 0.8
    if profile == 'feast':
        if (_in(d, (2026, 8, 18), (2026, 8, 28)) or _in(d, (2025, 9, 1), (2025, 9, 8))):
            m = 3.0  # المولد النبوي (تقريبي)
        elif _in(d, (2026, 2, 1), (2026, 3, 19)) or d >= date(2027, 1, 20):
            m = 3.0  # رمضان 2026 وتجهيز رمضان 2027 (تقريبي)
        elif _in(d, (2026, 5, 20), (2026, 5, 31)):
            m = 1.8  # عيد الأضحى (تقريبي)
        elif d >= date(2026, 11, 20):
            m = 1.6
        else:
            m = 0.7
    if profile == 'launch':
        age = (d - day0).days - 55
        m = 0.0 if age < 0 else min(1.0, 0.35 + age / 30.0)
    if (d.month, d.day) >= (11, 25) and (d.month, d.day) <= (11, 29):
        m *= 1.25  # الجمعة البيضاء
    return m


DOW = {4: 1.35, 5: 1.25, 3: 1.05, 6: 1.0, 0: 0.9, 1: 0.9, 2: 0.95}  # الأسبوع: Mon=0 .. Sun=6

# عروض (محاكاة): (code, خصم %, من يوم رقم, إلى يوم رقم, ضرب الطلب)
OFFERS = [
    ('SIM-006', 15, 30, 44, 1.5), ('SIM-027', 10, 40, 60, 1.35), ('SIM-029', 10, 40, 60, 1.35),
    ('SIM-011', 25, 70, 90, 2.4), ('SIM-002', 20, 15, 22, 1.8), ('SIM-035', 20, 5, 25, 1.4),
    ('SIM-030', 15, 18, 28, 1.3), ('SIM-022', 20, 95, 119, 1.3), ('SIM-009', 12, 85, 100, 1.4),
    ('SIM-012', 8, 100, 112, 1.2),
]


@contextmanager
def fake_now(dt):
    with mock.patch('django.utils.timezone.now', return_value=dt):
        yield


class Command(BaseCommand):
    help = 'يحاكي فترة بيع كاملة على قاعدة بيانات منفصلة (بيانات مولّدة)'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=120)
        parser.add_argument('--seed', type=int, default=42)
        parser.add_argument('--policy', choices=['rule', 'ai', 'stockout', 'fixed', 'rulefair', 'a90', 'a825', 'a75', 'typical', 'critical', 'rulevisit'], default='rule', help='stockout: بيطلب بس لما المنتج يخلص | rule: مدير المحاكاة بيطلب بقاعدته وعروض مخططة | ai: بيوافق على توصيات النظام (إعادة الطلب والعروض)')
        parser.add_argument('--force', action='store_true', help='يسمح بالتشغيل على db.sqlite3 الأصلية (مش مفضل)')

    def handle(self, *a, **o):
        dbname = str(dj_settings.DATABASES['default']['NAME'])
        if dbname.endswith('db.sqlite3') and not o['force']:
            raise CommandError('ده هيكتب بيانات محاكاة في قاعدة البيانات الأصلية. اعمل MM_DB_PATH=sim_demo.sqlite3 الأول.')
        if Sale.objects.exists() or Product.objects.exists():
            raise CommandError('القاعدة فيها بيانات بالفعل. استخدم ملف قاعدة بيانات جديد.')
        rng = np.random.default_rng(o['seed'])
        random.seed(o['seed'])
        policy = o['policy']
        rng_ops = np.random.default_rng([o['seed'], 99])
        rng_err = np.random.default_rng([o['seed'], 7777])
        FAMILY = {'rule': (False, 0.0, 0.04), 'rulevisit': (False, 0.0, 0.04), 'rulefair': (True, 0.0, 0.04), 'a90': (False, 0.10, 0.08),
                  'a825': (False, 0.175, 0.11), 'a75': (False, 0.25, 0.14)}  # (بدون معلومات داخلية؟, خطأ التقدير, نسبة النسيان)
        bias = {}
        ai_stats = dict(restock_recs_total=0, restock_approved=0, restock_skipped_open_order=0, offers_approved=0, offers_recs_total=0,
                        ai_orders_units=0.0, approved_restock_log=[], approved_offer_log=[])
        days = o['days']
        tz = timezone.get_current_timezone()
        today = timezone.now().astimezone(tz).date()
        start0 = today - timedelta(days=119)
        off = 120 - days
        start = start0 + timedelta(days=off)
        self.stdout.write(f'محاكاة {days} يوم من {start} إلى {today} (seed={o["seed"]})')

        ss = SystemSettings.get_settings()
        ss.store_name = f'{TAG} سوق تجريبي'
        ss.min_profit_margin_percent = Decimal('15.00')
        ss.near_expiry_days = 30
        ss.save()
        admin = User.objects.create(username='sim_admin', role='ADMIN', is_staff=True, is_superuser=True, first_name='مدير', last_name=TAG)
        admin.set_password('sim_admin_pw')
        admin.save()
        wh = Warehouse.objects.create(name=f'{TAG} المخزن', code='SIM-WH', is_default=True)
        cats = [Category.objects.create(name=f'{TAG} {c}') for c in CATS]
        sups = [Supplier.objects.create(company_name=n, phone='0000', lead_time_days=lt) for _, n, lt, _ in SUPS]
        for sp, (_, n, lt, vdays) in zip(sups, SUPS):
            for vd in vdays:
                SupplierSchedule.objects.create(supplier=sp, visit_day=vd, expected_delivery_delay_days=0,
                                                notes='توريد صباحي (محاكاة) - لا توريد يوم الجمعة')

        prods, prof, info = {}, {}, {}
        for (code, name, en, ci, unit, cost, price, base, shelf, si, profile) in P:
            p = Product.objects.create(name=f'{name} {TAG}', code=code, barcode=f'9990{code[-3:]}0001', category=cats[ci],
                                       supplier=sups[si], unit=unit, default_cost_price=Decimal(str(cost)),
                                       sale_price=Decimal(str(price)), min_stock_limit=Decimal(str(max(3, round(base * 2)))),
                                       notes='بيانات مولّدة للمحاكاة')
            prods[code] = p
            prof[code] = profile
            info[code] = dict(code=code, name=name, en=en, cat=CATS[ci], base=base, shelf=shelf, profile=profile,
                              cost=float(cost), price=float(price), sup=si)
        offers = {}
        if policy in ('rule', 'stockout', 'fixed', 'rulefair', 'a90', 'a825', 'a75', 'typical', 'critical', 'rulevisit'):
            for code, pct, d0, d1, mult in OFFERS:
                offers.setdefault(code, []).append((pct, d0, d1, mult))

        def ev(title, typ, s, e, cat_idx):
            c = CalendarEvent.objects.create(title=f'{title} {TAG}', event_type=typ, start_date=s, end_date=e, description='محاكاة')
            c.target_categories.set([cats[i] for i in cat_idx])
        ev('موسم الصيف', 'SEASON', date(2026, 6, 1), date(2026, 9, 20), [1, 7])
        ev('المولد النبوي', 'RELIGIOUS', date(2026, 8, 18), date(2026, 8, 28), [5])
        ev('العودة للمدارس', 'ACADEMIC', date(2026, 9, 10), date(2026, 10, 5), [6, 5])
        ev('الجمعة البيضاء', 'COMMERCIAL', date(2026, 11, 27), date(2026, 11, 27), [2, 3, 4])
        ev('رأس السنة والكريسماس', 'COMMERCIAL', date(2026, 12, 24), date(2027, 1, 1), [5, 1])
        ev('الشتاء', 'SEASON', date(2026, 12, 21), date(2027, 3, 20), [1, 7])
        ev('رمضان (تقريبي)', 'RELIGIOUS', date(2027, 2, 8), date(2027, 3, 9), [2, 5])

        exp_cats = {k: ExpenseCategory.objects.create(name=f'{TAG} {k}', code=f'SIM-{c}') for k, c in
                    [('إيجار', 'RENT'), ('رواتب', 'SAL'), ('كهرباء ومياه', 'UTIL'), ('نقل وتشغيل', 'OPS'),
                     ('صيانة', 'MAINT'), ('تسويق', 'MKT')]}

        ai_drafts = []
        pending = []
        cost_now = {c: info[c]['cost'] for c in info}
        price_now = {c: info[c]['price'] for c in info}
        price_changes = []
        po_count = 0
        lost_units = {c: 0.0 for c in info}
        lost_value = {c: 0.0 for c in info}
        waste_units = {c: 0.0 for c in info}
        waste_cost = {c: 0.0 for c in info}
        batch_seq = {c: 0 for c in info}
        sales_n = 0

        HW = np.array(HOUR_W) / sum(HOUR_W)

        def dt_at(d, hh=None, mm=None):
            h = hh if hh is not None else int(rng.choice(24, p=HW))
            m = mm if mm is not None else int(rng.integers(0, 60))
            return timezone.make_aware(datetime.combine(d, time(h, m)), tz)

        def receive(d, code, qty, cost, shelf, supplier_idx, label=None):
            batch_seq[code] += 1
            exp = d + timedelta(days=shelf) if shelf else None
            with fake_now(dt_at(d, 8, int(rng_ops.integers(0, 60)))):
                b = ProductBatch.objects.create(product=prods[code], warehouse=wh, batch_number=label or f'B{d:%y%m%d}-{batch_seq[code]}',
                                                initial_quantity=Decimal(qty), current_quantity=Decimal(qty),
                                                cost_price=Decimal(str(round(cost, 2))), received_date=d, expiry_date=exp,
                                                supplier=sups[supplier_idx])
                InventoryMovement.objects.create(product=prods[code], batch=b, warehouse=wh, movement_type='PURCHASE',
                                                 quantity=Decimal(qty), balance_after=prods[code].total_stock,
                                                 reference_id=b.batch_number, reason='استلام (محاكاة)', user=admin)
            return b

        for code, i in info.items():
            if prof[code] == 'launch' and off <= 55:
                continue
            cover = min(12, i['shelf'] * 0.5) if i['shelf'] else 12
            q = max(4, int(round(i['base'] * cover * (4 if prof[code] == 'dead' else 1))))
            if i['shelf']:
                rem = max(3, int(i['shelf'] * rng.uniform(0.5, 0.9)))
                age = max(1, i['shelf'] - rem)
                sh = i['shelf']
            else:
                age = int(rng.integers(2, 8))
                sh = None
            receive(start - timedelta(days=age), code, q, cost_now[code], sh, i['sup'], label='OPEN')

        deal_day = start0 + timedelta(days=12)

        def daily_expected(code, d, dayidx):
            i = info[code]
            lam = i['base'] * DOW[d.weekday()] * season_mult(prof[code], d, start0)
            if prof[code] == 'overpriced':
                lam *= 0.45
            ratio = price_now[code] / i['price']
            if ratio > 1:
                lam *= ratio ** -1.2
            for pct, d0, d1, mult in offers.get(code, []):
                if d0 <= dayidx <= d1:
                    lam *= mult
            return lam

        def offer_price(code, dayidx):
            for pct, d0, d1, mult in offers.get(code, []):
                if d0 <= dayidx <= d1:
                    return price_now[code] * (1 - pct / 100.0)
            return None

        recent_sold = {c: [] for c in info}
        if off > 60:
            for c in ('SIM-019', 'SIM-020'):
                cost_now[c] *= 1.22
        if off > 75:
            for c in ('SIM-001', 'SIM-012'):
                price_now[c] = round(price_now[c] * 1.06, 2)
                Product.objects.filter(code=c).update(sale_price=Decimal(str(price_now[c])))
        for dayidx in range(off, 120):
            d = start0 + timedelta(days=dayidx)
            rng = np.random.default_rng([o['seed'], dayidx + 1000])
            rng_pay = np.random.default_rng([o['seed'], dayidx + 2000])
            rng_scan = np.random.default_rng([o['seed'], dayidx + 3000])
            random.seed(o['seed'] * 100000 + dayidx)
            if dayidx == 60:
                for c in ('SIM-019', 'SIM-020'):
                    cost_now[c] *= 1.22
                    price_changes.append(dict(day=str(d), code=c, what='زيادة تكلفة المورد 22% والسعر لم يتغير'))
            if dayidx == 75:
                for c in ('SIM-001', 'SIM-012'):
                    price_now[c] = round(price_now[c] * 1.06, 2)
                    Product.objects.filter(code=c).update(sale_price=Decimal(str(price_now[c])))
                    price_changes.append(dict(day=str(d), code=c, what='رفع السعر 6% يدوياً'))
            def do_receipts(d=d, dayidx=dayidx):
                if d.weekday() == 4:
                    return  # الجمعة: لا توريدات
                for arr in [x for x in pending if x[0] <= d]:
                    receive(d, arr[1], arr[2], arr[3], arr[4], info[arr[1]]['sup'])
                    pending.remove(arr)
                if d == deal_day:
                    receive(d, 'SIM-002', 220, cost_now['SIM-002'] * 0.7, 9, 0, label='DEAL-NEAR-EXP')
                    with fake_now(dt_at(d, 8, 5)):
                        SpecialDeal.objects.create(title=f'صفقة زبادي قرب الانتهاء {TAG}', supplier=sups[0], product_name='لبن زبادي',
                                                   linked_product=prods['SIM-002'], quantity_offered=Decimal(220),
                                                   deal_unit_cost=Decimal('3.85'), expected_selling_price=Decimal('8.00'), status='EXECUTED')
                if dayidx == 55:
                    receive(d, 'SIM-038', 120, cost_now['SIM-038'], 365, 2)
            received_today = False

            lines = []
            for code in info:
                n = int(rng.poisson(max(daily_expected(code, d, dayidx), 0)))
                units = n
                while units > 0:
                    q = 1 if units == 1 or info[code]['cost'] > 100 else int(rng.choice([1, 1, 1, 2, 2, 3]))
                    q = min(q, units)
                    units -= q
                    lines.append((code, q))
            random.shuffle(lines)
            i0 = 0
            baskets = []
            while i0 < len(lines):
                k = int(rng.choice([1, 2, 2, 3, 4, 5, 6]))
                baskets.append((dt_at(d), lines[i0:i0 + k]))
                i0 += k
            baskets.sort(key=lambda x: x[0])
            for when, basket in baskets:
                if not received_today and when.hour >= 9:
                    do_receipts()
                    received_today = True
                items, seen = [], set()
                for code, q in basket:
                    if code in seen:
                        continue
                    seen.add(code)
                    have = float(sum(b.current_quantity for b in prods[code].batches.all()))
                    if have < q:
                        if have >= 1:
                            q = int(have)
                        else:
                            lost_units[code] += q
                            lost_value[code] += q * price_now[code]
                            continue
                    op = offer_price(code, dayidx)
                    it = {'product_id': prods[code].id, 'quantity': q}
                    if op is not None:
                        it['unit_price'] = round(op, 2)
                    elif abs(price_now[code] - float(prods[code].sale_price)) > 0.001:
                        it['unit_price'] = price_now[code]
                    items.append(it)
                if not items:
                    continue
                with fake_now(when):
                    try:
                        sale, ok, msg = process_sale(admin, items, payment_method=str(rng_pay.choice(['CASH', 'CASH', 'CARD', 'WALLET'])),
                                                     notes=f'{TAG} فاتورة مولّدة')
                    except (InsufficientStockError, ValueError):
                        continue
                newnum = f'SIM-{d:%Y%m%d}-{sales_n:06d}'
                old = sale.invoice_number
                Sale.objects.filter(pk=sale.pk).update(created_at=when, invoice_number=newnum)
                InventoryMovement.objects.filter(reference_id=old).update(reference_id=newnum)
                sales_n += 1
                if rng_pay.random() < 0.012:
                    si = sale.items.first()
                    try:
                        with fake_now(when + timedelta(hours=3)):
                            process_return(admin, sale.id, [{'product_id': si.product_id, 'quantity': 1, 'unit_price': si.unit_price,
                                                             'condition': random.choice(['SELLABLE', 'DAMAGED']), 'batch_id': si.batch_id}], 'محاكاة')
                    except Exception:
                        pass
            if not received_today:
                do_receipts()
                received_today = True
            if dayidx in (50, 51, 52, 88, 89, 90, 91):
                with fake_now(dt_at(d)):
                    BarcodeEvent.objects.create(barcode=prods['SIM-022'].barcode, product=prods['SIM-022'], cashier=admin,
                                                status='UNMATCHED', notes='محاكاة')
            scans = []
            for code in info:
                if prof[code] == 'launch' and dayidx < 55:
                    continue
                lam = daily_expected(code, d, dayidx)
                kk = 4.0
                if prof[code] == 'overpriced': kk = 26.0
                elif prof[code] == 'dead': kk = 7.0
                nviews = int(rng_scan.poisson(max(lam, 0.15) * kk))
                for _ in range(nviews):
                    scans.append(PriceScan(product=prods[code], code=prods[code].barcode, device_id='PRICE-01', source='PRICE_CHECK',
                                           is_duplicate=False, created_at=dt_at(d)))
            PriceScan.objects.bulk_create(scans, batch_size=2000)

            for b in ProductBatch.objects.filter(expiry_date__lt=d, current_quantity__gt=0).select_related('product'):
                with fake_now(dt_at(d, 7, 30)):
                    qy = b.current_quantity
                    c = b.product.code
                    waste_units[c] += float(qy)
                    waste_cost[c] += float(qy * b.cost_price)
                    b.current_quantity = Decimal('0')
                    b.save(update_fields=['current_quantity'])
                    InventoryMovement.objects.create(product=b.product, batch=b, warehouse=wh, movement_type='WASTE', quantity=qy,
                                                     balance_after=b.product.total_stock, reference_id=b.batch_number,
                                                     reason='انتهاء صلاحية (محاكاة)', user=admin)
            # مراجعة الطلب اليومية (الجمعة لا اتصال بالشركات): الطلب بيتم بناءً على معدل السحب قبل ما المخزون يوصل للحد الحرج
            if policy in FAMILY and d.weekday() != 4:
                fair, err_sd, p_forget = FAMILY[policy]
                if err_sd > 0 and (dayidx % 7 == 0 or not bias):
                    bias = {c: float(np.exp(rng_err.normal(0, err_sd))) for c in info}
                orders = {}
                for code, i in info.items():
                    if prof[code] == 'launch' and dayidx < 55:
                        continue
                    si_ = i['sup']
                    lt = SUPS[si_][2]
                    vis = sorted(PYDAY[x] for x in SUPS[si_][3])
                    if policy == 'rulevisit' and d.weekday() not in vis:
                        continue  # A-visit: القرار يوم زيارة المندوب بس
                    # أقرب يوم توريد (مش جمعة) بعد مهلة المورد
                    dd = d + timedelta(days=lt)
                    while dd.weekday() not in vis:
                        dd += timedelta(days=1)
                    nxt = dd + timedelta(days=1)
                    while nxt.weekday() not in vis:
                        nxt += timedelta(days=1)
                    gap = (dd - d).days
                    spacing = (nxt - dd).days
                    hist = recent_sold[code][-14:]
                    n_hist = len(hist)
                    if fair:
                        # بدون معلومات داخلية: المبيعات الفعلية بس (المعدل الأساسي بس في أول 3 أيام تأسيس)
                        vel = (sum(hist) / n_hist) if n_hist >= 3 else i['base']
                    else:
                        vel = (sum(hist) + i['base'] * (14 - n_hist)) / 14.0 if n_hist < 14 else sum(hist) / 14.0
                        vel = max(vel, 0.7 * i['base'] * season_mult(prof[code], d, start0) ** 0.5)
                        if prof[code] == 'dead':
                            vel = min(vel, i['base'])
                    if err_sd > 0:
                        vel *= bias.get(code, 1.0)
                    onhand = float(sum(b.current_quantity for b in prods[code].batches.all()))
                    onorder = sum(x[2] for x in pending if x[1] == code)
                    # نقطة إعادة الطلب: هيخلص قبل التوريد اللي بعد الجاي؟
                    projected = onhand + onorder - vel * (gap + spacing)
                    safety = vel * 1.5
                    if projected < safety:
                        horizon = gap + spacing + 3
                        if i['shelf']:
                            horizon = min(horizon, max(gap + spacing, int(i['shelf'] * 0.6)))
                        q = int(np.ceil(vel * horizon - onhand - onorder))
                        if q >= 1 and rng_ops.random() > p_forget:  # نسيان/تأخير بشري (4% للأصل)
                            orders.setdefault(si_, []).append((code, q, dd))
                for si_, po_items in orders.items():
                    dd = max(x[2] for x in po_items)
                    with fake_now(dt_at(d, 18, 0)):
                        po = PurchaseOrder.objects.create(po_number=f'SIM-PO-{d:%y%m%d}-{si_}', supplier=sups[si_], order_date=d,
                                                          expected_delivery_date=dd, actual_delivery_date=dd, status='RECEIVED',
                                                          created_by=admin, notes=TAG)
                        tot = 0
                        for code, q, ddi in po_items:
                            PurchaseOrderItem.objects.create(order=po, product=prods[code], ordered_quantity=Decimal(q),
                                                             received_quantity=Decimal(q), unit_cost=Decimal(str(round(cost_now[code], 2))),
                                                             total_cost=Decimal(str(round(q * cost_now[code], 2))))
                            tot += q * cost_now[code]
                            pending.append((ddi, code, q, cost_now[code], info[code]['shelf']))
                        po.total_amount = Decimal(str(round(tot, 2)))
                        po.save()
                    po_count += 1
            if policy in ('stockout', 'critical') and d.weekday() != 4:
                orders = {}
                for code, i in info.items():
                    if prof[code] == 'launch' and dayidx < 55:
                        continue
                    onhand = float(sum(b.current_quantity for b in prods[code].batches.all()))
                    crit = 1 if policy == 'stockout' else max(3, round(i['base'] * 2))  # F: الحد الحرج = min_stock_limit (يومين من الطلب الأساسي)
                    if (onhand >= crit if policy == 'critical' else onhand >= 1) or any(x[1] == code for x in pending):
                        continue
                    si_ = i['sup']
                    lt = SUPS[si_][2]
                    vis = sorted(PYDAY[x] for x in SUPS[si_][3])
                    dd = d + timedelta(days=lt)
                    while dd.weekday() not in vis:
                        dd += timedelta(days=1)
                    hist = recent_sold[code][-14:]
                    vel = sum(hist) / 14.0 if len(hist) >= 14 else (sum(hist) + i['base'] * (14 - len(hist))) / 14.0
                    q = max(5, int(np.ceil(vel * 10)))
                    orders.setdefault(si_, []).append((code, q, dd))
                for si_, po_items in orders.items():
                    dd = max(x[2] for x in po_items)
                    with fake_now(dt_at(d, 18, 0)):
                        po = PurchaseOrder.objects.create(po_number=f'SIM-PO-{d:%y%m%d}-{si_}', supplier=sups[si_], order_date=d,
                                                          expected_delivery_date=dd, actual_delivery_date=dd, status='RECEIVED',
                                                          created_by=admin, notes=TAG + ' (طلب عند النفاد)')
                        tot = 0
                        for code, q, ddi in po_items:
                            PurchaseOrderItem.objects.create(order=po, product=prods[code], ordered_quantity=Decimal(q),
                                                             received_quantity=Decimal(q), unit_cost=Decimal(str(round(cost_now[code], 2))),
                                                             total_cost=Decimal(str(round(q * cost_now[code], 2))))
                            tot += q * cost_now[code]
                            pending.append((ddi, code, q, cost_now[code], info[code]['shelf']))
                        po.total_amount = Decimal(str(round(tot, 2)))
                        po.save()
                    po_count += 1
            if policy == 'typical':
                # E: مدير عادي. بيطلب يوم زيارة المندوب بالتقدير: يشوف الرف، يقدّر المبيعات تقريبًا (غلط 30% بيتغير كل أسبوعين)،
                # يطلب لو الرصيد قليل (< 60% من هدفه)، بيقرب الكمية لمضاعفات 5، بينسى 12%، وساعات مايشوفش الطلب المفتوح (20%).
                if dayidx % 14 == 0 or not bias:
                    bias = {c: float(np.exp(rng_err.normal(0, 0.30))) for c in info}
                orders = {}
                for code, i in info.items():
                    si_ = i['sup']
                    vis = sorted(PYDAY[x] for x in SUPS[si_][3])
                    if d.weekday() not in vis or d.weekday() == 4:
                        continue
                    if prof[code] == 'launch' and dayidx < 55:
                        continue
                    lt = SUPS[si_][2]
                    dd = d + timedelta(days=lt)
                    while dd.weekday() not in vis:
                        dd += timedelta(days=1)
                    nxt = dd + timedelta(days=1)
                    while nxt.weekday() not in vis:
                        nxt += timedelta(days=1)
                    hist = recent_sold[code][-14:]
                    est = (sum(hist) / len(hist)) if len(hist) >= 3 else i['base']
                    est *= bias[code]
                    target = est * ((dd - d).days + (nxt - dd).days + 1)
                    onhand = float(sum(b.current_quantity for b in prods[code].batches.all()))
                    onorder = sum(x[2] for x in pending if x[1] == code) if rng_ops.random() > 0.20 else 0.0
                    if onhand + onorder >= 0.6 * target:
                        continue
                    if rng_ops.random() < 0.12:
                        continue
                    q = int(np.ceil((target - onhand - onorder) / 5.0) * 5) if target > 10 else int(np.ceil(target - onhand - onorder))
                    if q >= 1:
                        orders.setdefault(si_, []).append((code, q, dd))
                for si_, po_items in orders.items():
                    dd = max(x[2] for x in po_items)
                    with fake_now(dt_at(d, 18, 0)):
                        po = PurchaseOrder.objects.create(po_number=f'SIM-PO-{d:%y%m%d}-{si_}', supplier=sups[si_], order_date=d,
                                                          expected_delivery_date=dd, actual_delivery_date=dd, status='RECEIVED',
                                                          created_by=admin, notes=TAG + ' (مدير عادي)')
                        tot = 0
                        for code, q, ddi in po_items:
                            PurchaseOrderItem.objects.create(order=po, product=prods[code], ordered_quantity=Decimal(q),
                                                             received_quantity=Decimal(q), unit_cost=Decimal(str(round(cost_now[code], 2))),
                                                             total_cost=Decimal(str(round(q * cost_now[code], 2))))
                            tot += q * cost_now[code]
                            pending.append((ddi, code, q, cost_now[code], info[code]['shelf']))
                        po.total_amount = Decimal(str(round(tot, 2)))
                        po.save()
                    po_count += 1
            if policy == 'fixed':
                # D: كمية ثابتة لكل منتج بتوصل مع كل زيارة مندوب (بتتحدد مرة واحدة من متوسط الطلب العادي x فترة الزيارة x 1.15)
                orders = {}
                for code, i in info.items():
                    si_ = i['sup']
                    vis = sorted(PYDAY[x] for x in SUPS[si_][3])
                    if d.weekday() not in vis or d.weekday() == 4:
                        continue
                    if prof[code] == 'launch' and dayidx < 55:
                        continue
                    lt = SUPS[si_][2]
                    dd = d + timedelta(days=lt)
                    while dd.weekday() not in vis:
                        dd += timedelta(days=1)
                    avg_spacing = 7.0 / len(vis)
                    q = max(1, int(np.ceil(i['base'] * avg_spacing * 1.15)))
                    if i['shelf']:
                        q = min(q, max(1, int(i['base'] * i['shelf'] * 0.5)))
                    orders.setdefault(si_, []).append((code, q, dd))
                for si_, po_items in orders.items():
                    dd = max(x[2] for x in po_items)
                    with fake_now(dt_at(d, 18, 0)):
                        po = PurchaseOrder.objects.create(po_number=f'SIM-PO-{d:%y%m%d}-{si_}', supplier=sups[si_], order_date=d,
                                                          expected_delivery_date=dd, actual_delivery_date=dd, status='RECEIVED',
                                                          created_by=admin, notes=TAG + ' (كمية ثابتة كل زيارة)')
                        tot = 0
                        for code, q, ddi in po_items:
                            PurchaseOrderItem.objects.create(order=po, product=prods[code], ordered_quantity=Decimal(q),
                                                             received_quantity=Decimal(q), unit_cost=Decimal(str(round(cost_now[code], 2))),
                                                             total_cost=Decimal(str(round(q * cost_now[code], 2))))
                            tot += q * cost_now[code]
                            pending.append((ddi, code, q, cost_now[code], info[code]['shelf']))
                        po.total_amount = Decimal(str(round(tot, 2)))
                        po.save()
                    po_count += 1
            if policy == 'ai':
                with fake_now(dt_at(d, 18, 0)):
                    if _ai_svc.PREPARE_AHEAD:
                        r_recs = ai_drafts  # مسودات جهزها النظام امبارح، المدير يعتمدها النهاردة يوم الزيارة
                    else:
                        r_recs = run_ai_restock_analyzer()
                    o_recs = run_ai_smart_offers_generator()
                if not _ai_svc.PREPARE_AHEAD:
                    ai_stats['restock_recs_total'] += len(r_recs)
                ai_stats['offers_recs_total'] += len(o_recs)
                if d.weekday() != 4:  # الجمعة: لا اتصال بالشركات، التوصية بتستنى لبكرة
                    orders = {}
                    for rec in r_recs:
                        if rec.status != 'PENDING' or not rec.product:
                            continue
                        code = rec.product.code
                        if any(x[1] == code for x in pending):
                            ai_stats['restock_skipped_open_order'] += 1
                            rec.status = 'REJECTED'
                            rec.save(update_fields=['status'])
                            RecommendationDecision.objects.create(recommendation=rec, manager=admin, decision='REJECTED',
                                                                  modification_notes='يوجد طلب مفتوح بالفعل لنفس المنتج (محاكاة)')
                            continue
                        mq = re.search(r'طلب كمية (\d+)', rec.suggested_action)
                        if not mq:
                            continue
                        q = int(mq.group(1))
                        si_ = info[code]['sup']
                        lt = SUPS[si_][2]
                        vis = sorted(PYDAY[x] for x in SUPS[si_][3])
                        dd = d + timedelta(days=lt)
                        while dd.weekday() not in vis:
                            dd += timedelta(days=1)
                        orders.setdefault(si_, []).append((code, q, dd))
                        rec.status = 'APPROVED'
                        rec.save(update_fields=['status'])
                        RecommendationDecision.objects.create(recommendation=rec, manager=admin, decision='APPROVED')
                        ai_stats['restock_approved'] += 1
                        ai_stats['ai_orders_units'] += q
                        ai_stats['approved_restock_log'].append(dict(day=str(d), code=code, qty=q, delivery=str(dd)))
                    for si_, po_items in orders.items():
                        dd = max(x[2] for x in po_items)
                        with fake_now(dt_at(d, 18, 5)):
                            po = PurchaseOrder.objects.create(po_number=f'SIM-PO-{d:%y%m%d}-{si_}', supplier=sups[si_], order_date=d,
                                                              expected_delivery_date=dd, actual_delivery_date=dd, status='RECEIVED',
                                                              created_by=admin, notes=TAG + ' (توصية النظام)')
                            tot = 0
                            for code, q, ddi in po_items:
                                PurchaseOrderItem.objects.create(order=po, product=prods[code], ordered_quantity=Decimal(q),
                                                                 received_quantity=Decimal(q), unit_cost=Decimal(str(round(cost_now[code], 2))),
                                                                 total_cost=Decimal(str(round(q * cost_now[code], 2))))
                                tot += q * cost_now[code]
                                pending.append((ddi, code, q, cost_now[code], info[code]['shelf']))
                            po.total_amount = Decimal(str(round(tot, 2)))
                            po.save()
                        po_count += 1
                for rec in o_recs:
                    if rec.status != 'PENDING' or not rec.product:
                        continue
                    code = rec.product.code
                    if any(d1 >= dayidx for _, _, d1, _ in offers.get(code, [])):
                        continue  # فيه عرض شغال على نفس المنتج
                    mp = re.search(r'خصم بنسبة (\d+)%', rec.suggested_action)
                    if not mp:
                        continue
                    pct = int(mp.group(1))
                    offers.setdefault(code, []).append((pct, dayidx + 1, dayidx + 7, 1 + 0.03 * pct))
                    rec.status = 'APPROVED'
                    rec.save(update_fields=['status'])
                    RecommendationDecision.objects.create(recommendation=rec, manager=admin, decision='APPROVED')
                    ai_stats['offers_approved'] += 1
                    ai_stats['approved_offer_log'].append(dict(day=str(d), code=code, pct=pct))
            if policy == 'ai' and _ai_svc.PREPARE_AHEAD:
                with fake_now(dt_at(d, 18, 10)):
                    ai_drafts = run_ai_restock_analyzer()  # تجهيز مسودة لزيارة بكرة (لو بكرة زيارة لمورد)
                ai_stats['restock_recs_total'] += len(ai_drafts)
            lo = dt_at(d, 0, 0)
            day_sold = {r['product__code']: float(r['q']) for r in
                        SaleItem.objects.filter(sale__created_at__gte=lo, sale__created_at__lt=lo + timedelta(days=1))
                        .values('product__code').annotate(q=Sum('quantity'))}
            for code in info:
                recent_sold[code].append(day_sold.get(code, 0.0))
            if (dayidx - off) % 20 == 0:
                self.stdout.write(f'  يوم {dayidx - off}/{days} - فواتير: {sales_n}')

        def exp(title, cat, amt, d, status='PAID'):
            amt = Decimal(str(round(amt, 2)))
            OperatingExpense.objects.create(title=f'{title} {TAG}', category=exp_cats[cat], amount=amt,
                                            paid_amount=amt if status == 'PAID' else Decimal('0'),
                                            expense_date=d, payment_status=status, created_by=admin, notes='محاكاة')
        if days <= 31:
            # فترة قصيرة: المصروفات الشهرية بتتوزع بالنسبة (عشان ربح الأسبوع ما يتأثرش بإيجار شهر كامل)
            fr = days / 30.0
            exp('إيجار المحل (حصة الفترة)', 'إيجار', 12000 * fr, start)
            exp('رواتب العاملين (حصة الفترة)', 'رواتب', 21000 * fr, start)
            exp('كهرباء ومياه (حصة الفترة)', 'كهرباء ومياه', 3100 * fr, start)
        else:
            cur = date(start.year, start.month, 1)
            while cur <= today:
                if cur + timedelta(days=27) >= start:
                    exp('إيجار المحل', 'إيجار', 12000, max(cur, start))
                    exp('رواتب العاملين (3)', 'رواتب', 21000, max(start, min(cur + timedelta(days=26), today)))
                    if start <= cur + timedelta(days=9) <= today:
                        exp('فاتورة كهرباء ومياه', 'كهرباء ومياه',
                            3100 + float(rng.normal(0, 150)) + (700 if cur.month in (8, 9) else 0), cur + timedelta(days=9))
                cur = date(cur.year + (cur.month == 12), (cur.month % 12) + 1, 1)
        wd = start
        while wd <= today:
            exp('نقل وتشغيل أسبوعي', 'نقل وتشغيل', 450 + float(rng.normal(0, 60)), wd)
            wd += timedelta(days=7)
        if start0 + timedelta(days=71) >= start:
            exp('إصلاح تبريد (عطل مفاجئ)', 'صيانة', 14500, start0 + timedelta(days=71))
        if start0 + timedelta(days=36) >= start:
            exp('إعلان ممول للعودة للمدارس', 'تسويق', 2500, start0 + timedelta(days=36))
        exp('فاتورة نقل شاذة (غير معتادة)', 'نقل وتشغيل', 2900, today - timedelta(days=3))

        self.stdout.write('تشغيل ميزات الذكاء...')
        res = run_complete_ai_pipeline()
        self.stdout.write(f'نتيجة الـ pipeline: {res}')
        meta = dict(start=str(start), end=str(today), days=days, seed=o['seed'], invoices=sales_n,
                    lost_units=lost_units, lost_value=lost_value, waste_units=waste_units, waste_cost=waste_cost,
                    price_changes=price_changes, purchase_orders=po_count, policy=policy, ai_stats=ai_stats, info=info,
                    offers=[dict(code=c, pct=p, day_from=str(start + timedelta(days=a)), day_to=str(start + timedelta(days=b)),
                                 demand_mult=m) for c, p, a, b, m in OFFERS], pipeline=res)
        with open('sim_meta.json', 'w', encoding='utf-8') as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
        self.stdout.write(self.style.SUCCESS(f'تمت المحاكاة: {sales_n} فاتورة. شغّل simulation_report لاستخراج النتائج.'))
