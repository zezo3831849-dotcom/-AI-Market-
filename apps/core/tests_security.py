"""
Security regression tests: each test maps to a vulnerability that was
found during the security review and is now fixed.
"""

import io
import json
from decimal import Decimal

from django.test import TestCase, Client
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.models import Category, Warehouse, Product, ProductBatch
from apps.sales.models import Sale
from apps.sales.services import process_sale, process_return, InsufficientStockError
from apps.expenses.models import ExpenseCategory, OperatingExpense


class BaseSetup(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin', password='admin1234', role='ADMIN', is_staff=True
        )
        self.cashier = User.objects.create_user(
            username='cashier1', password='cashier123', role='CASHIER'
        )
        self.category = Category.objects.create(name='اختبار')
        self.warehouse = Warehouse.objects.create(name='مخزن', code='WH-1', is_default=True)
        self.product = Product.objects.create(
            name='منتج اختبار', code='SKU-1', category=self.category,
            sale_price=Decimal('42.00'), default_cost_price=Decimal('30.00'),
            min_stock_limit=1, is_active=True
        )
        self.batch = ProductBatch.objects.create(
            product=self.product, warehouse=self.warehouse, batch_number='B-1',
            initial_quantity=Decimal('5'), current_quantity=Decimal('5'),
            cost_price=Decimal('30.00')
        )


class ChatbotSecurityTests(BaseSetup):
    def test_anonymous_chatbot_api_is_blocked(self):
        """The chatbot API previously answered queries and created records with no login."""
        resp = Client().post(
            '/intelligence/chatbot/api/',
            data=json.dumps({'message': 'مبيعات اليوم'}),
            content_type='application/json'
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/accounts/login/', resp.url)

    def test_authenticated_chatbot_still_works(self):
        client = Client()
        client.force_login(self.admin)
        resp = client.post(
            '/intelligence/chatbot/api/',
            data=json.dumps({'message': 'مبيعات اليوم'}),
            content_type='application/json'
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn('reply', resp.json())

    def test_update_field_whitelist_rejects_other_fields(self):
        """pending_action used to allow setattr on ANY product field."""
        client = Client()
        client.force_login(self.admin)
        payload = {
            'message': 'x',
            'pending_action': {
                'type': 'update_product', 'product_id': self.product.id,
                'field_name': 'name', 'new_value': 'اسم مزيف',
                'action_title': 'الاسم', 'old_value': 'منتج اختبار'
            },
            'auth_data': {'username': 'admin', 'password': 'admin1234'}
        }
        resp = client.post('/intelligence/chatbot/api/', data=json.dumps(payload), content_type='application/json')
        self.assertEqual(resp.json().get('action'), 'error')
        self.product.refresh_from_db()
        self.assertEqual(self.product.name, 'منتج اختبار')

    def test_update_whitelisted_field_works(self):
        client = Client()
        client.force_login(self.admin)
        payload = {
            'message': 'x',
            'pending_action': {
                'type': 'update_product', 'product_id': self.product.id,
                'field_name': 'sale_price', 'new_value': '50',
                'action_title': 'سعر البيع', 'old_value': '42'
            },
            'auth_data': {'username': 'admin', 'password': 'admin1234'}
        }
        resp = client.post('/intelligence/chatbot/api/', data=json.dumps(payload), content_type='application/json')
        self.assertEqual(resp.json().get('action'), 'success')
        self.product.refresh_from_db()
        self.assertEqual(self.product.sale_price, Decimal('50'))

    def test_username_must_match_session_user(self):
        """The endpoint must not act as a password oracle for other accounts."""
        other = User.objects.create_user(username='admin2', password='secret123', role='ADMIN')
        client = Client()
        client.force_login(self.cashier)
        payload = {
            'message': 'x',
            'pending_action': {
                'type': 'update_product', 'product_id': self.product.id,
                'field_name': 'sale_price', 'new_value': '1',
                'action_title': 'سعر البيع', 'old_value': '42'
            },
            'auth_data': {'username': 'admin2', 'password': 'secret123'}
        }
        resp = client.post('/intelligence/chatbot/api/', data=json.dumps(payload), content_type='application/json')
        self.assertEqual(resp.json().get('action'), 'auth_failed')
        self.product.refresh_from_db()
        self.assertEqual(self.product.sale_price, Decimal('42.00'))


class SaleSecurityTests(BaseSetup):
    def test_cashier_price_override_is_ignored(self):
        """Previously a cashier could sell a 42 EGP item for 0.01."""
        sale, created, _ = process_sale(
            cashier=self.cashier,
            items_data=[{'product_id': self.product.id, 'quantity': 1, 'unit_price': 0.01}]
        )
        self.assertTrue(created)
        self.assertEqual(sale.total_amount, Decimal('42.00'))

    def test_admin_price_override_is_allowed(self):
        sale, created, _ = process_sale(
            cashier=self.admin,
            items_data=[{'product_id': self.product.id, 'quantity': 1, 'unit_price': 40}]
        )
        self.assertTrue(created)
        self.assertEqual(sale.total_amount, Decimal('40.00'))

    def test_overselling_is_rejected(self):
        """Previously stock went silently negative."""
        with self.assertRaises(InsufficientStockError):
            process_sale(
                cashier=self.cashier,
                items_data=[{'product_id': self.product.id, 'quantity': 10}]
            )
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.current_quantity, Decimal('5'))

    def test_return_over_sold_quantity_is_rejected(self):
        sale, _, _ = process_sale(
            cashier=self.cashier,
            items_data=[{'product_id': self.product.id, 'quantity': 2}]
        )
        with self.assertRaises(ValueError):
            process_return(
                cashier=self.cashier,
                original_sale_id=sale.id,
                items_to_return=[{'product_id': self.product.id, 'quantity': 5, 'unit_price': 42}]
            )

    def test_return_above_sold_price_is_rejected(self):
        sale, _, _ = process_sale(
            cashier=self.cashier,
            items_data=[{'product_id': self.product.id, 'quantity': 2}]
        )
        with self.assertRaises(ValueError):
            process_return(
                cashier=self.cashier,
                original_sale_id=sale.id,
                items_to_return=[{'product_id': self.product.id, 'quantity': 1, 'unit_price': 999}]
            )

    def test_full_return_marks_sale_refunded(self):
        sale, _, _ = process_sale(
            cashier=self.cashier,
            items_data=[{'product_id': self.product.id, 'quantity': 2}]
        )
        process_return(
            cashier=self.cashier,
            original_sale_id=sale.id,
            items_to_return=[{'product_id': self.product.id, 'quantity': 2, 'unit_price': 42}]
        )
        sale.refresh_from_db()
        self.assertEqual(sale.status, 'REFUNDED')


class ReceiptUploadTests(BaseSetup):
    def test_html_receipt_is_rejected(self):
        """Previously any file (including HTML/JS) could be uploaded as a receipt image."""
        accountant = User.objects.create_user(username='acc', password='acc1234', role='ACCOUNTANT')
        client = Client()
        client.force_login(accountant)
        category = ExpenseCategory.objects.create(name='عام')
        fake_html = io.BytesIO(b'<html><body><script>alert(1)</script></body></html>')
        fake_html.name = 'evil.html'
        resp = client.post(reverse('expenses:expense_create'), {
            'title': 'اختبار', 'category': category.id, 'amount': '10',
            'expense_date': '2026-11-28', 'receipt_image': fake_html
        })
        self.assertEqual(OperatingExpense.objects.filter(title='اختبار').count(), 0)


class LoginThrottleTests(TestCase):
    def test_login_locks_out_after_repeated_failures(self):
        User.objects.create_user(username='victim', password='realpass123', role='CASHIER')
        client = Client()
        for _ in range(5):
            client.post(reverse('accounts:login'), {'username': 'victim', 'password': 'wrong'})
        # 6th attempt, even with the CORRECT password, must be blocked
        resp = client.post(reverse('accounts:login'), {'username': 'victim', 'password': 'realpass123'})
        self.assertContains(resp, 'الحد الأقصى', status_code=200)
