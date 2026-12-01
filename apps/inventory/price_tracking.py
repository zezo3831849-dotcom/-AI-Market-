from datetime import timedelta
from decimal import Decimal
from django.db.models import Sum, Count, Q
from django.utils import timezone
from .models import Product, PriceScan


def find_product(code):
    code = (code or '').strip()
    if not code:
        return None
    return Product.objects.filter(is_active=True).filter(Q(barcode=code) | Q(code=code)).first()


def record_scan(code, device_id='PRICE-01', source='PRICE_CHECK', now=None):
    """Store the raw scan. A scan of the same product on the same device within
    DEDUPE_SECONDS of the last COUNTED view is a duplicate (not a new view)."""
    now = now or timezone.now()
    code = (code or '').strip()[:100]
    device_id = (device_id or 'PRICE-01').strip()[:80] or 'PRICE-01'
    product = find_product(code)
    dup = False
    if product:
        last = (PriceScan.objects.filter(product=product, device_id=device_id, is_duplicate=False)
                .order_by('-created_at').first())
        if last and 0 <= (now - last.created_at).total_seconds() < PriceScan.DEDUPE_SECONDS:
            dup = True
    scan = PriceScan.objects.create(product=product, code=code, device_id=device_id,
                                    source=source, is_duplicate=dup, created_at=now)
    return scan, product


def interest_report(days=7, min_views=10, now=None, conv_factor=0.5):
    from apps.sales.models import SaleItem
    now = now or timezone.now()
    since = now - timedelta(days=days)
    views = {r['product']: r['n'] for r in PriceScan.objects.filter(
        created_at__gte=since, is_duplicate=False, product__isnull=False)
        .values('product').annotate(n=Count('id'))}
    raw = {r['product']: r['n'] for r in PriceScan.objects.filter(
        created_at__gte=since, product__isnull=False).values('product').annotate(n=Count('id'))}
    sold = {r['product']: (r['q'] or Decimal(0)) for r in SaleItem.objects.filter(
        sale__status='COMPLETED', sale__created_at__gte=since)
        .values('product').annotate(q=Sum('quantity'))}
    products = Product.objects.filter(id__in=views.keys()).select_related('category')
    rows, cat_tot = [], {}
    for p in products:
        v = views[p.id]; s = float(sold.get(p.id, 0))
        t = cat_tot.setdefault(p.category_id, [0, 0.0]); t[0] += v; t[1] += s
        rows.append({'product': p, 'views': v, 'raw': raw.get(p.id, 0), 'sold': s,
                     'conv': s / v if v else 0})
    for r in rows:
        v, s = cat_tot[r['product'].category_id]
        r['cat_conv'] = s / v if v else 0
        r['flag'] = r['views'] >= min_views and r['conv'] < conv_factor * r['cat_conv'] if r['cat_conv'] > 0 else (r['views'] >= min_views and r['sold'] == 0)
    rows.sort(key=lambda r: (not r['flag'], -r['views']))
    return rows
