"""Regression tests for return/refund hardening."""
from decimal import Decimal
from django.urls import reverse
from apps.sales.services import process_sale, process_return
from .tests_security import BaseSetup


class ReturnHardeningTests(BaseSetup):
    def _sale(self):
        sale, _, _ = process_sale(cashier=self.admin, items_data=[{'product_id': self.product.id, 'quantity': 2}])
        return sale

    def test_cashier_cannot_create_return(self):
        sale = self._sale()
        self.client.login(username='cashier1', password='cashier123')
        r = self.client.post(reverse('sales:return_create'), {
            'sale_id': sale.id, 'product_id': self.product.id, 'quantity': '1', 'unit_price': '42'})
        self.assertEqual(r.status_code, 302)
        from apps.sales.models import Return
        self.assertEqual(Return.objects.count(), 0)

    def test_admin_return_requires_sale(self):
        self.client.login(username='admin', password='admin1234')
        self.client.post(reverse('sales:return_create'), {
            'product_id': self.product.id, 'quantity': '1', 'unit_price': '9999'})
        from apps.sales.models import Return
        self.assertEqual(Return.objects.count(), 0)

    def test_cannot_return_more_than_sold_across_returns(self):
        sale = self._sale()
        item = lambda q: [{'product_id': self.product.id, 'quantity': q, 'unit_price': Decimal('42')}]
        process_return(cashier=self.admin, original_sale_id=sale.id, items_to_return=item(2), reason='x')
        with self.assertRaises(ValueError):
            process_return(cashier=self.admin, original_sale_id=sale.id, items_to_return=item(1), reason='x')
