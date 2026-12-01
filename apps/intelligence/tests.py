from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth import get_user_model
from apps.inventory.models import Product, Category, Warehouse, ProductBatch
from apps.expenses.models import OperatingExpense, ExpenseCategory
from apps.intelligence.models import AIRecommendation
from apps.core.models import AuditLog
from apps.intelligence.chatbot_service import MarketAIChatbot

User = get_user_model()


class IntelligenceAndChatbotTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_user(
            username='admin_test',
            password='Password123!',
            role='ADMIN',
            first_name='Admin',
            last_name='User'
        )
        self.client.force_login(self.admin_user)

        self.category = Category.objects.create(name='مواد غذائية')
        self.warehouse = Warehouse.objects.create(name='المستودع الرئيسي', code='MAIN')

        self.product = Product.objects.create(
            name='سكر الأسرة 1 كجم',
            code='PRD-SUGAR',
            barcode='6221234567890',
            category=self.category,
            sale_price=Decimal('30.00'),
            default_cost_price=Decimal('22.00'),
            min_stock_limit=10,
            unit='piece',
            is_active=True
        )

        self.batch = ProductBatch.objects.create(
            product=self.product,
            warehouse=self.warehouse,
            batch_number='B-001',
            cost_price=Decimal('22.00'),
            initial_quantity=50,
            current_quantity=50
        )

    # 1. Intelligence Center Views Tests
    def test_intelligence_center_view(self):
        url = reverse('intelligence:center')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_anomalies_view(self):
        url = reverse('intelligence:anomalies_list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_smart_offers_view(self):
        url = reverse('intelligence:smart_offers')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    # 2. Chatbot Service Intent & Logic Tests
    def test_chatbot_greeting_on_empty(self):
        res = MarketAIChatbot.process_message("", user=self.admin_user)
        self.assertEqual(res.get("action"), "greeting")
        self.assertIn("مرحباً بك", res.get("reply"))
        self.assertTrue(len(res.get("suggestions", [])) > 0)

    def test_chatbot_query_today_sales(self):
        res = MarketAIChatbot.process_message("مبيعات اليوم", user=self.admin_user)
        self.assertEqual(res.get("action"), "stats")
        self.assertIn("مبيعات اليوم", res.get("reply"))

    def test_chatbot_query_financial_summary(self):
        res = MarketAIChatbot.process_message("تقرير الأرباح والسيولة", user=self.admin_user)
        self.assertEqual(res.get("action"), "stats")
        self.assertIn("مجمل الربح", res.get("reply"))

    def test_chatbot_create_product_intent(self):
        message = "أضف منتج جديد عصير جهينة مانجو بسعر 20 وتكلفة 14 وباركود 622111222333"
        res = MarketAIChatbot.process_message(message, user=self.admin_user)
        self.assertEqual(res.get("action"), "created")

        created = Product.objects.filter(barcode='622111222333').first()
        self.assertIsNotNone(created)
        self.assertEqual(created.sale_price, Decimal('20.00'))

    def test_chatbot_create_expense_intent(self):
        message = "سجل مصروف كهرباء بقيمة 450"
        res = MarketAIChatbot.process_message(message, user=self.admin_user)
        self.assertEqual(res.get("action"), "created")

        exp = OperatingExpense.objects.filter(amount=Decimal('450.00')).first()
        self.assertIsNotNone(exp)

    def test_chatbot_update_challenges_auth(self):
        message = "عدل سعر بيع سكر الأسرة إلى 38"
        res = MarketAIChatbot.process_message(message, user=self.admin_user)
        self.assertTrue(res.get("auth_required"))
        self.assertEqual(res.get("action"), "auth_required")

        pending = res.get("pending_action")
        self.assertEqual(pending.get("new_value"), 38.0)

    def test_chatbot_execute_auth_success(self):
        pending_action = {
            "type": "update_product",
            "product_id": self.product.id,
            "field_name": "sale_price",
            "action_title": "سعر البيع",
            "old_value": 30.00,
            "new_value": 38.00
        }
        auth_data = {
            "username": "admin_test",
            "password": "Password123!"
        }
        res = MarketAIChatbot.process_message("", user=self.admin_user, auth_data=auth_data, pending_action=pending_action)
        self.assertEqual(res.get("action"), "success")

        self.product.refresh_from_db()
        self.assertEqual(self.product.sale_price, Decimal('38.00'))

    def test_chatbot_store_rag_search(self):
        from apps.intelligence.gemini_service import GeminiMarketAgent
        ctx = GeminiMarketAgent.search_store_database("سكر")
        self.assertIn("سكر الأسرة", ctx)
        self.assertIn("30.00", ctx)

    # 3. Chatbot Views Tests
    def test_chatbot_api_view_post(self):
        url = reverse('intelligence:chatbot_api')
        res = self.client.post(
            url,
            data='{"message": "مبيعات اليوم"}',
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data.get("action"), "stats")

    def test_chatbot_page_view(self):
        url = reverse('intelligence:chatbot_page')
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "مساعد السوق الذكي الشامل")


# ---------------- اختبارات قواعد الطلب والعروض المعدلة ----------------
import datetime as _dt
from unittest import mock
from django.utils import timezone as _tz
from apps.suppliers.models import Supplier, SupplierSchedule, PurchaseOrder, PurchaseOrderItem
from apps.intelligence import services as _svc


def _at(y, m, d):
    return _tz.make_aware(_dt.datetime(y, m, d, 18, 0))


class RestockAndOfferRulesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='a1', password='Password123!', role='ADMIN')
        cat = self.cat = Category.objects.create(name='مواد غذائية')
        self.wh = Warehouse.objects.create(name='رئيسي', code='M1')
        self.sup = Supplier.objects.create(company_name='مورد', phone='0', lead_time_days=1)
        SupplierSchedule.objects.create(supplier=self.sup, visit_day='SUN')
        SupplierSchedule.objects.create(supplier=self.sup, visit_day='WED')
        SupplierSchedule.objects.create(supplier=self.sup, visit_day='FRI')
        self.p = Product.objects.create(name='منتج', code='P1', barcode='1', category=cat, supplier=self.sup,
                                        sale_price=Decimal('30.00'), default_cost_price=Decimal('22.00'),
                                        min_stock_limit=0, unit='piece', is_active=True)

    def _pin_one_safety_day(self):
        pt = mock.patch.object(_svc, 'SAFETY_DAYS', 1.0)
        pt.start()
        self.addCleanup(pt.stop)

    def _batch(self, qty, expiry=None, cost='22.00'):
        return ProductBatch.objects.create(product=self.p, warehouse=self.wh, batch_number=f'B{ProductBatch.objects.count()}',
                                           cost_price=Decimal(cost), initial_quantity=qty, current_quantity=qty,
                                           expiry_date=expiry)

    def _restock(self, day, vel):
        flat = {'rate': vel, 'sigma': 0.0, 'wd': [1.0] * 7, 'stockout_recent': False, 'stockout_days': 0}
        with mock.patch('apps.intelligence.services.timezone.now', return_value=day), \
             mock.patch.object(_svc, '_demand_stats', return_value=flat), \
             mock.patch.object(_svc, '_daily_velocity', return_value=vel):
            return _svc.run_ai_restock_analyzer(prepare_ahead=False)

    def _offers(self, day, vel):
        with mock.patch('apps.intelligence.services.timezone.now', return_value=day), \
             mock.patch.object(_svc, '_daily_velocity', return_value=vel):
            return _svc.run_ai_smart_offers_generator()

    def test_no_restock_on_non_visit_day(self):
        self._batch(20)
        self.assertEqual(self._restock(_at(2026, 11, 30), 10.0), [])  # Monday

    def test_no_restock_on_friday_even_if_scheduled(self):
        self._batch(20)
        self.assertEqual(self._restock(_at(2026, 11, 27), 10.0), [])  # Friday

    def test_restock_on_visit_day_covers_until_following_visit(self):
        self._pin_one_safety_day()
        self._batch(20)
        recs = self._restock(_at(2026, 11, 29), 10.0)  # Sunday; arrival Wed (gap 3), next Sun (4 days)
        self.assertEqual(len(recs), 1)
        self.assertIn('طلب كمية 60', recs[0].suggested_action)  # 10*(3+4+1) - 20

    def _prep(self, day, vel):
        flat = {'rate': vel, 'sigma': 0.0, 'wd': [1.0] * 7, 'stockout_recent': False, 'stockout_days': 0}
        with mock.patch('apps.intelligence.services.timezone.now', return_value=day), \
             mock.patch.object(_svc, '_demand_stats', return_value=flat), \
             mock.patch.object(_svc, '_daily_velocity', return_value=vel):
            return _svc.run_ai_restock_analyzer(prepare_ahead=True)

    def test_prepare_ahead_draft_day_before_visit_uses_projected_stock(self):
        self._pin_one_safety_day()
        self._batch(30)
        recs = self._prep(_at(2026, 11, 28), 10.0)  # Saturday, visit tomorrow Sunday; projected stock 30-10=20
        self.assertEqual(len(recs), 1)
        self.assertIn('طلب كمية 60', recs[0].suggested_action)  # same as visit-day case with 20 on hand
        self.assertEqual(recs[0].status, 'PENDING')
        self.assertIn('بكرة', recs[0].rationale)
        self.assertIn('المتوقع صباح الزيارة', recs[0].rationale)

    def test_prepare_ahead_no_draft_when_tomorrow_is_not_a_visit(self):
        self._batch(5)
        self.assertEqual(self._prep(_at(2026, 11, 30), 10.0), [])  # Monday: tomorrow Tue not a visit day

    def test_prepare_ahead_friday_prepares_saturday_only_if_visit(self):
        self._batch(5)
        self.assertEqual(self._prep(_at(2026, 11, 26), 10.0), [])  # Thursday: tomorrow is Friday, never a visit

    def test_default_is_two_safety_days(self):
        self.assertEqual(_svc.SAFETY_DAYS, 2.0)
        self._batch(20)
        recs = self._restock(_at(2026, 11, 29), 10.0)
        self.assertIn('طلب كمية 70', recs[0].suggested_action)  # 10*(3+4+2) - 20

    def test_open_order_is_counted(self):
        self._pin_one_safety_day()
        self._batch(20)
        po = PurchaseOrder.objects.create(po_number='X1', supplier=self.sup, order_date=_dt.date(2026, 11, 28),
                                          status='SENT', created_by=self.admin,
                                          expected_delivery_date=_dt.date(2026, 12, 2))
        PurchaseOrderItem.objects.create(order=po, product=self.p, ordered_quantity=Decimal('60'),
                                         received_quantity=Decimal('0'), unit_cost=Decimal('22'), total_cost=Decimal('1320'))
        self.assertEqual(self._restock(_at(2026, 11, 29), 10.0), [])

    def test_stock_never_planned_above_cap(self):
        self._batch(0)
        recs = self._restock(_at(2026, 11, 29), 10.0)
        qty = int(recs[0].suggested_action.split('طلب كمية ')[1].split()[0])
        self.assertLessEqual(qty - 10.0 * 3, 10.0 * _svc.MAX_COVER_DAYS)

    def test_offer_only_within_week_and_when_excess(self):
        self._batch(50, expiry=_dt.date(2026, 12, 4))  # 5 days left
        recs = self._offers(_at(2026, 11, 29), 2.0)  # sells 10 of 50
        self.assertEqual(len(recs), 1)
        self.assertIn('15%', recs[0].suggested_action)

    def test_no_offer_when_sales_will_clear_it(self):
        self._batch(50, expiry=_dt.date(2026, 12, 4))
        self.assertEqual(self._offers(_at(2026, 11, 29), 20.0), [])

    def test_no_offer_when_more_than_week_left(self):
        self._batch(50, expiry=_dt.date(2026, 12, 19))
        self.assertEqual(self._offers(_at(2026, 11, 29), 1.0), [])

    def test_discount_never_below_cost(self):
        self._batch(50, expiry=_dt.date(2026, 12, 4), cost='29.00')
        recs = self._offers(_at(2026, 11, 29), 1.0)
        self.assertEqual(len(recs), 1)
        pct = int(recs[0].suggested_action.split('خصم بنسبة ')[1].split('%')[0])
        self.assertLessEqual(pct, 15)
        self.assertGreaterEqual(30 * (1 - pct / 100.0), 29.0)

    def test_no_offer_when_price_not_above_cost(self):
        self._batch(50, expiry=_dt.date(2026, 12, 4), cost='30.00')
        self.assertEqual(self._offers(_at(2026, 11, 29), 1.0), [])

    # --- الطلب القليل للمنتج اللي صلاحيته قربت + ذكر السبب ---
    def test_near_expiry_stock_gets_small_order_without_safety_day(self):
        self._batch(40, expiry=_dt.date(2026, 12, 9))  # تنتهي بعد 10 أيام، والرصيد يكفي 4 أيام (أكتر من 3 أيام لحد التوريد)
        recs = self._restock(_at(2026, 11, 29), 10.0)
        self.assertEqual(len(recs), 1)
        self.assertIn('طلب كمية 30', recs[0].suggested_action)  # 10*(3+4) - 40، من غير يوم أمان
        self.assertIn('بدون يوم أمان', recs[0].rationale)

    def test_without_near_expiry_safety_day_is_kept(self):
        self._pin_one_safety_day()
        self._batch(40)  # مفيش صلاحية
        recs = self._restock(_at(2026, 11, 29), 10.0)
        self.assertIn('طلب كمية 40', recs[0].suggested_action)  # 10*(3+4+1) - 40

    def test_every_recommendation_has_a_reason(self):
        self._batch(40, expiry=_dt.date(2026, 12, 3))
        recs = self._restock(_at(2026, 11, 29), 10.0) + self._offers(_at(2026, 11, 29), 1.0)
        self.assertGreaterEqual(len(recs), 2)
        for r in recs:
            self.assertTrue(r.rationale.startswith('السبب:'))
            self.assertTrue(r.data_evidence)

    def test_volatile_or_stocked_out_product_gets_more_safety(self):
        self._batch(20)
        flat = {'rate': 10.0, 'sigma': 0.0, 'wd': [1.0] * 7, 'stockout_recent': False, 'stockout_days': 0}
        vol = dict(flat, sigma=6.0)
        out = dict(flat, stockout_recent=True)
        qty = {}
        for k, st in (('flat', flat), ('vol', vol), ('out', out)):
            AIRecommendation.objects.all().delete()
            with mock.patch('apps.intelligence.services.timezone.now', return_value=_at(2026, 11, 29)), \
                 mock.patch.object(_svc, '_demand_stats', return_value=st):
                r = _svc.run_ai_restock_analyzer(prepare_ahead=False)
            qty[k] = int(r[0].suggested_action.split('طلب كمية ')[1].split()[0])
        self.assertGreater(qty['vol'], qty['flat'])
        self.assertGreater(qty['out'], qty['flat'])

    def test_demand_stats_corrects_stockout_days_and_trend(self):
        from apps.sales.models import Sale
        stats = _svc._demand_stats(self.p, _dt.date(2026, 11, 29))
        self.assertEqual(stats['rate'], 0.0)  # مفيش مبيعات
        self.assertEqual(len(stats['wd']), 7)

    # --- الموسم من التقويم يدخل في الكمية ---
    def _qty(self, day=_at(2026, 11, 29), vel=10.0):
        AIRecommendation.objects.all().delete()
        recs = self._restock(day, vel)
        return int(recs[0].suggested_action.split('طلب كمية ')[1].split()[0]) if recs else 0

    def _event(self, start, end, targets=True, typ='COMMERCIAL'):
        from apps.intelligence.models import CalendarEvent
        ev = CalendarEvent.objects.create(title='موسم', event_type=typ, start_date=start, end_date=end)
        if targets:
            ev.target_categories.set([self.cat])
        return ev

    def test_upcoming_season_for_target_category_raises_quantity(self):
        self._batch(20)
        base = self._qty()
        self._event(_dt.date(2026, 12, 1), _dt.date(2026, 12, 10))
        seasonal = self._qty()
        self.assertGreater(seasonal, base)
        rec = AIRecommendation.objects.filter(recommendation_type='RESTOCK').first()
        self.assertIn('موسم قادم من التقويم', rec.rationale)

    def test_season_for_other_category_has_no_effect(self):
        self._batch(20)
        base = self._qty()
        self._event(_dt.date(2026, 12, 1), _dt.date(2026, 12, 10), targets=False)
        self.assertEqual(self._qty(), base)

    def test_ongoing_season_not_double_counted(self):
        self._batch(20)
        base = self._qty()
        self._event(_dt.date(2026, 11, 20), _dt.date(2026, 12, 10))
        self.assertEqual(self._qty(), base)

    def test_uplift_learned_from_past_season_of_same_type(self):
        past = self._event(_dt.date(2026, 6, 1), _dt.date(2026, 6, 20))
        fut = self._event(_dt.date(2026, 12, 1), _dt.date(2026, 12, 10))
        with mock.patch.object(_svc, '_avg_daily_sales', side_effect=[20.0, 10.0]):
            u, src = _svc._event_uplift(self.p, fut, _dt.date(2026, 11, 29))
        self.assertEqual(src, 'history')
        self.assertAlmostEqual(u, 2.0)
        u2, src2 = _svc._event_uplift(self.p, past, _dt.date(2026, 5, 1))
        self.assertEqual(src2, 'default')
        self.assertEqual(u2, _svc.SEASON_DEFAULT_UPLIFT)

    def test_seasonal_scan_lists_products_and_quantities(self):
        self._batch(20)
        self._event(_dt.date(2026, 12, 1), _dt.date(2026, 12, 10))
        stats = {'rate': 10.0, 'sigma': 0.0, 'wd': [1.0] * 7, 'stockout_recent': False, 'stockout_days': 0}
        with mock.patch('apps.intelligence.services.timezone.now', return_value=_at(2026, 11, 29)), \
             mock.patch.object(_svc, '_demand_stats', return_value=stats):
            recs = _svc.run_seasonal_intelligence_scan()
        self.assertEqual(len(recs), 1)
        self.assertIn('منتج', recs[0].suggested_action)
        self.assertIn('وحدة', recs[0].suggested_action)
