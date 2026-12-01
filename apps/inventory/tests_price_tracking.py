from datetime import timedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth import get_user_model
from apps.inventory.models import Product, PriceScan, Category
from apps.inventory import price_tracking


class PriceTrackingTests(TestCase):
    def setUp(self):
        self.cat = Category.objects.create(name='c')
        self.p = Product.objects.create(name='رز', code='R1', barcode='111', sale_price=10, category=self.cat)
        self.u = get_user_model().objects.create_user('u', password='x')

    def test_dedupe_window(self):
        t = timezone.now()
        s1, _ = price_tracking.record_scan('111', 'D1', now=t)
        s2, _ = price_tracking.record_scan('111', 'D1', now=t + timedelta(seconds=2))
        s3, _ = price_tracking.record_scan('111', 'D1', now=t + timedelta(seconds=3.5))
        s4, _ = price_tracking.record_scan('111', 'D2', now=t + timedelta(seconds=1))
        self.assertEqual([s1.is_duplicate, s2.is_duplicate, s3.is_duplicate, s4.is_duplicate], [False, True, False, False])
        self.assertEqual(PriceScan.objects.count(), 4)
        rows = price_tracking.interest_report(7, 1)
        self.assertEqual(rows[0]['views'], 3)
        self.assertEqual(rows[0]['raw'], 4)

    def test_unknown_code_stored_no_product(self):
        s, p = price_tracking.record_scan('zzz', 'D1')
        self.assertIsNone(p); self.assertIsNone(s.product)

    def test_api_and_pages(self):
        self.client.login(username='u', password='x')
        r = self.client.post(reverse('inventory:api_price_scan'), '{"code":"111"}', content_type='application/json')
        self.assertTrue(r.json()['found']); self.assertEqual(r.json()['price'], '10.00')
        r = self.client.post(reverse('inventory:api_price_scan'), '{"code":"111"}', content_type='application/json')
        self.assertTrue(r.json()['duplicate'])
        self.assertEqual(self.client.post(reverse('inventory:api_price_scan'), 'x', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.get(reverse('inventory:price_check')).status_code, 200)
        self.assertEqual(self.client.get(reverse('inventory:price_interest') + '?days=abc').status_code, 200)


class PriceInterestSettingsTests(TestCase):
    """أرقام التحليل (أيام، أقل مشاهدات، نسبة المتوسط) من إعدادات النظام ويعدلها المدير فقط."""
    def setUp(self):
        from apps.core.models import SystemSettings
        self.cat = Category.objects.create(name='c')
        self.p = Product.objects.create(name='رز', code='R1', barcode='111', sale_price=10, category=self.cat)
        self.cashier = get_user_model().objects.create_user('cash', password='x', role='CASHIER')
        self.manager = get_user_model().objects.create_user('mgr', password='x', role='MANAGER')
        self.s = SystemSettings.get_settings()

    def test_page_uses_stored_settings_not_get_params(self):
        self.s.price_interest_days = 30
        self.s.price_interest_min_views = 5
        self.s.price_interest_conv_factor = 75
        self.s.save()
        self.client.login(username='cash', password='x')
        r = self.client.get(reverse('inventory:price_interest') + '?days=1&min_views=999')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['days'], 30)
        self.assertEqual(r.context['min_views'], 5)
        self.assertEqual(r.context['conv_factor_pct'], 75)

    def test_cashier_cannot_change_thresholds_via_settings(self):
        self.client.login(username='cash', password='x')
        r = self.client.post(reverse('core:settings'), {
            'store_name': 'x', 'currency': 'ج.م', 'price_interest_days': 1,
            'price_interest_min_views': 1, 'price_interest_conv_factor': 99,
        })
        self.assertRedirects(r, reverse('core:dashboard'), fetch_redirect_response=False)
        self.s.refresh_from_db()
        self.assertEqual((self.s.price_interest_days, self.s.price_interest_min_views, self.s.price_interest_conv_factor), (7, 10, 50))

    def test_manager_can_change_thresholds(self):
        self.client.login(username='mgr', password='x')
        self.client.post(reverse('core:settings'), {
            'store_name': 'x', 'currency': 'ج.م', 'min_profit_margin_percent': '15',
            'default_low_stock_limit': 10, 'near_expiry_days': 30,
            'price_interest_days': 14, 'price_interest_min_views': 3, 'price_interest_conv_factor': 60,
        })
        self.s.refresh_from_db()
        self.assertEqual((self.s.price_interest_days, self.s.price_interest_min_views, self.s.price_interest_conv_factor), (14, 3, 60))

    def test_bad_threshold_input_no_500(self):
        self.client.login(username='mgr', password='x')
        r = self.client.post(reverse('core:settings'), {
            'store_name': 'x', 'currency': 'ج.م', 'price_interest_days': 'abc',
        })
        self.assertEqual(r.status_code, 200)

    def test_conv_factor_applied_in_report(self):
        p2 = Product.objects.create(name='ب', code='R2', barcode='222', sale_price=5, category=self.cat)
        t = timezone.now() - timedelta(minutes=10)
        from apps.sales.models import Sale, SaleItem
        u = self.manager
        sale = Sale.objects.create(invoice_number='T-1', cashier=u, status='COMPLETED', total_amount=50)
        SaleItem.objects.create(sale=sale, product=self.p, quantity=5, unit_price=10)
        for i in range(12):
            PriceScan.objects.create(product=self.p, code='111', created_at=t + timedelta(seconds=i * 10))
            PriceScan.objects.create(product=p2, code='222', created_at=t + timedelta(seconds=i * 10))
        # p: conv 5/12 = 0.42; p2: conv 0. cat conv = 5/24 = 0.208
        rows = {r['product'].code: r for r in price_tracking.interest_report(7, 10, conv_factor=0.5)}
        self.assertFalse(rows['R1']['flag'])   # 0.42 > 0.5*0.208
        self.assertTrue(rows['R2']['flag'])    # 0 < 0.104
        rows = {r['product'].code: r for r in price_tracking.interest_report(7, 10, conv_factor=1.0)}
        self.assertFalse(rows['R1']['flag'])   # 0.42 > 0.208 still
        self.assertTrue(rows['R2']['flag'])

    def test_flag_logic(self):
        p2 = Product.objects.create(name='ب', code='R2', barcode='222', sale_price=5, category=self.cat)
        t = timezone.now() - timedelta(minutes=10)
        for i in range(12):
            PriceScan.objects.create(product=self.p, code='111', created_at=t + timedelta(seconds=i * 10))
            PriceScan.objects.create(product=p2, code='222', created_at=t + timedelta(seconds=i * 10))
        rows = {r['product'].code: r for r in price_tracking.interest_report(7, 10)}
        self.assertTrue(rows['R1']['flag'] and rows['R2']['flag'])  # no sales at all
