import json, os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE','market_core.settings')
django.setup()
from django.conf import settings
settings.ALLOWED_HOSTS=['*']
from django.test import Client
from apps.inventory.models import Product, BarcodeEvent, InventoryMovement
from apps.sales.models import Sale
c=Client()
print('login', c.login(username='cashier1',password='cashier123'))
r=c.get('/sales/pos/'); print('pos',r.status_code, len(r.content))
html=r.content.decode()
print('None barcodes in html:', html.count('data-barcode="None"'))
p=Product.objects.filter(barcode__isnull=False,is_active=True).first()
print(p, p.barcode, p.total_stock, p.sale_price)
print('barcode in html', ('data-barcode="%s"'%p.barcode) in html)
def sale(items, **k):
    d=dict(items=items, **k)
    r=c.post('/sales/api/process-sale/', json.dumps(d), content_type='application/json')
    return r.status_code, r.json()
s0=p.total_stock
print(sale([{'product_id':p.id,'quantity':2}]), 'stock', s0, '->', Product.objects.get(id=p.id).total_stock)
print('overstock', sale([{'product_id':p.id,'quantity':10**6}]))
print('neg qty', sale([{'product_id':p.id,'quantity':-5}]))
print('zero qty', sale([{'product_id':p.id,'quantity':0}]))
p2=Product.objects.filter(is_active=True).exclude(id=p.id)[1]
print('neg+pos', sale([{'product_id':p.id,'quantity':1},{'product_id':p2.id,'quantity':-3}]), )
print('discount>sub', sale([{'product_id':p.id,'quantity':1}], discount_amount=999999))
print('neg discount', sale([{'product_id':p.id,'quantity':1}], discount_amount=-5))
print('bad pid', sale([{'product_id':999999,'quantity':1}]))
print('bad qty str', sale([{'product_id':p.id,'quantity':'abc'}]))
print('inactive?')
u=sale([{'product_id':p.id,'quantity':1}],client_uuid='x1'); v=sale([{'product_id':p.id,'quantity':1}],client_uuid='x1'); print(u[1].get('invoice_number'), v)
print('discount nan', sale([{'product_id':p.id,'quantity':1}], discount_amount='NaN'))
print('fractional qty piece', sale([{'product_id':p.id,'quantity':0.5}]))
print('events', BarcodeEvent.objects.count(), 'sales', Sale.objects.count())
for s in Sale.objects.order_by('-id')[:6]: print(s.invoice_number, s.subtotal, s.discount_amount, s.total_amount, s.status)
