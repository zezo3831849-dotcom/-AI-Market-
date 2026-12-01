"""Regression tests: cashier access limits and discount cap."""
from django.urls import reverse
from apps.sales.services import process_sale
from .tests_security import BaseSetup


class CashierAccessTests(BaseSetup):
    def test_cashier_cannot_open_other_invoice_or_manager_logs(self):
        sale, _, _ = process_sale(cashier=self.admin, items_data=[{'product_id': self.product.id, 'quantity': 1}])
        self.client.login(username='cashier1', password='cashier123')
        r = self.client.get(reverse('sales:invoice_detail', args=[sale.id]))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(reverse('sales:returns_list')).status_code, 302)
        self.assertEqual(self.client.get(reverse('sales:sync_history')).status_code, 302)
        r = self.client.get(reverse('sales:invoices_list'))
        self.assertNotContains(r, sale.invoice_number)

    def test_admin_can_open_invoice(self):
        sale, _, _ = process_sale(cashier=self.admin, items_data=[{'product_id': self.product.id, 'quantity': 1}])
        self.client.login(username='admin', password='admin1234')
        self.assertEqual(self.client.get(reverse('sales:invoice_detail', args=[sale.id])).status_code, 200)
        self.assertEqual(self.client.get(reverse('sales:returns_list')).status_code, 200)

    def test_cashier_discount_cap(self):
        from django.contrib.auth import get_user_model
        cashier = get_user_model().objects.get(username='cashier1')
        with self.assertRaises(ValueError):
            process_sale(cashier=cashier, items_data=[{'product_id': self.product.id, 'quantity': 1}], discount_amount=40)
        sale, _, _ = process_sale(cashier=cashier, items_data=[{'product_id': self.product.id, 'quantity': 1}], discount_amount=1)
        self.assertEqual(sale.cashier_id, cashier.id)
        self.client.login(username='cashier1', password='cashier123')
        self.assertEqual(self.client.get(reverse('sales:invoice_detail', args=[sale.id])).status_code, 200)
