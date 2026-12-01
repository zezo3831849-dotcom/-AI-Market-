"""يستخرج نتائج المحاكاة (من قاعدة البيانات الحالية) في ملف sim_results.json.
يستخدم دوال النظام نفسها (التقرير المالي، تقرير اهتمام الأسعار، توصيات الذكاء) + تحليلات إضافية من البيانات."""
import json
from datetime import timedelta
from decimal import Decimal

import pandas as pd
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.core.financial_services import get_financial_summary
from apps.expenses.models import OperatingExpense
from apps.intelligence.models import AIRecommendation
from apps.inventory.models import Product, ProductBatch, InventoryMovement
from apps.inventory.price_tracking import interest_report
from apps.sales.models import SaleItem, Sale, Return


def f(x):
    return float(x) if x is not None else 0.0


class Command(BaseCommand):
    help = 'يكتب sim_results.json من القاعدة الحالية'

    def handle(self, *a, **o):
        try:
            meta = json.load(open('sim_meta.json', encoding='utf-8'))
        except Exception:
            meta = {}
        today = timezone.now().date()
        fin = {k: (f(v) if isinstance(v, Decimal) else v) for k, v in get_financial_summary().items()}

        si = pd.DataFrame(list(SaleItem.objects.filter(sale__status='COMPLETED').values(
            'product__code', 'product__name', 'product__category__name', 'quantity', 'unit_price', 'unit_cost', 'total_price',
            'total_cost', 'gross_profit', 'sale__created_at', 'sale_id')))
        for c in ('quantity', 'unit_price', 'unit_cost', 'total_price', 'total_cost', 'gross_profit'):
            si[c] = si[c].astype(float)
        si['day'] = pd.to_datetime(si['sale__created_at']).dt.tz_convert(timezone.get_current_timezone()).dt.date
        si['month'] = pd.to_datetime(si['day']).dt.to_period('M').astype(str)

        # قائمة الأسعار الأصلية للمقارنة (لقياس حجم الخصم)
        base_price = {p.code: f(p.sale_price) for p in Product.objects.all()}
        si['list_price'] = si['product__code'].map(base_price)
        si['discount_value'] = (si['list_price'] - si['unit_price']).clip(lower=0) * si['quantity']

        prods = Product.objects.select_related('category').all()
        stock = {p.code: f(p.total_stock) for p in prods}
        stock_value = {}
        for b in ProductBatch.objects.filter(current_quantity__gt=0).select_related('product'):
            stock_value[b.product.code] = stock_value.get(b.product.code, 0) + f(b.current_quantity) * f(b.cost_price)

        per = si.groupby('product__code').agg(units=('quantity', 'sum'), revenue=('total_price', 'sum'), cogs=('total_cost', 'sum'),
                                              profit=('gross_profit', 'sum'), discount=('discount_value', 'sum')).reset_index()
        per = per.set_index('product__code')
        waste = {}
        for m in InventoryMovement.objects.filter(movement_type='WASTE').select_related('batch', 'product'):
            c = m.product.code
            waste[c] = waste.get(c, 0) + f(m.quantity) * f(m.batch.cost_price if m.batch else m.product.default_cost_price)
        rows = []
        for p in prods:
            c = p.code
            r = per.loc[c] if c in per.index else None
            units = f(r['units']) if r is not None else 0.0
            rev = f(r['revenue']) if r is not None else 0.0
            prof = f(r['profit']) if r is not None else 0.0
            received = f(sum(b.initial_quantity for b in p.batches.all()))
            wc = waste.get(c, 0.0)
            rows.append(dict(code=c, name=p.name.replace(' [محاكاة]', ''), category=p.category.name.replace('[محاكاة] ', ''),
                             units=units, revenue=rev, gross_profit=prof, waste_cost=wc, net_after_waste=prof - wc,
                             discount_given=f(r['discount']) if r is not None else 0.0,
                             received_units=received, sell_through=(units / received if received else 0.0),
                             stock_now=stock.get(c, 0.0), stock_value=stock_value.get(c, 0.0),
                             list_price=f(p.sale_price), default_cost=f(p.default_cost_price),
                             margin_list_pct=f(p.gross_margin_percentage)))
        prod_df = pd.DataFrame(rows).sort_values('revenue', ascending=False)

        daily = si.groupby('day').agg(revenue=('total_price', 'sum'), profit=('gross_profit', 'sum'), units=('quantity', 'sum'),
                                      invoices=('sale_id', 'nunique')).reset_index()
        daily['day'] = daily['day'].astype(str)
        monthly = si.groupby('month').agg(revenue=('total_price', 'sum'), cogs=('total_cost', 'sum'), profit=('gross_profit', 'sum'),
                                          discount=('discount_value', 'sum')).reset_index()
        exp = pd.DataFrame(list(OperatingExpense.objects.values('expense_date', 'amount', 'category__name', 'title')))
        exp['amount'] = exp['amount'].astype(float)
        exp['month'] = pd.to_datetime(exp['expense_date']).dt.to_period('M').astype(str)
        exp_month = exp.groupby('month')['amount'].sum().to_dict()
        exp_cat = exp.groupby('category__name')['amount'].sum().to_dict()
        waste_total = sum(waste.values())
        monthly['expenses'] = monthly['month'].map(exp_month).fillna(0.0)
        monthly['net'] = monthly['profit'] - monthly['expenses']

        # أداء الأسبوع/الفئة/الموسم
        cat = si.groupby('product__category__name').agg(revenue=('total_price', 'sum'), profit=('gross_profit', 'sum')).reset_index()
        cat['product__category__name'] = cat['product__category__name'].str.replace('[محاكاة] ', '', regex=False)
        # عروض: ما قبل/أثناء/بعد
        offers_eff = []
        for off in meta.get('offers', []):
            code = off['code']
            d = si[si['product__code'] == code].groupby('day')['quantity'].sum()
            d.index = pd.to_datetime(d.index)
            s, e = pd.to_datetime(off['day_from']), pd.to_datetime(off['day_to'])
            span = (e - s).days + 1
            pre = d[(d.index >= s - pd.Timedelta(days=span)) & (d.index < s)].sum() / span
            dur = d[(d.index >= s) & (d.index <= e)].sum() / span
            post = d[(d.index > e) & (d.index <= e + pd.Timedelta(days=span))].sum() / span
            sub = si[(si['product__code'] == code) & (pd.to_datetime(si['day']) >= s) & (pd.to_datetime(si['day']) <= e)]
            sub_pre = si[(si['product__code'] == code) & (pd.to_datetime(si['day']) >= s - pd.Timedelta(days=span)) & (pd.to_datetime(si['day']) < s)]
            offers_eff.append(dict(off, name=meta['info'][code]['name'], pre_per_day=float(pre), during_per_day=float(dur), post_per_day=float(post),
                                   profit_during=float(sub['gross_profit'].sum()), profit_pre_same_len=float(sub_pre['gross_profit'].sum())))
        # مواسم: متوسط الوحدات اليومية لمنتجات الموسم داخل وخارج الموسم
        seasons = {}
        for name, codes, s, e in [('العودة للمدارس', ['SIM-027', 'SIM-029', 'SIM-032', 'SIM-033', 'SIM-034'], '2026-09-10', '2026-10-05'),
                                  ('المولد النبوي', ['SIM-030'], '2026-08-18', '2026-08-28'),
                                  ('الصيف (مشروبات وآيس كريم)', ['SIM-006', 'SIM-007', 'SIM-008', 'SIM-035'], '2026-08-01', '2026-09-20'),
                                  ('الشتاء (مشروبات ساخنة ودجاج ومكسرات)', ['SIM-009', 'SIM-010', 'SIM-037', 'SIM-039'], '2026-10-25', '2026-11-29')]:
            sub = si[si['product__code'].isin(codes)]
            sub = sub.assign(d=pd.to_datetime(sub['day']))
            ins = sub[(sub['d'] >= s) & (sub['d'] <= e)]
            out = sub[(sub['d'] < s) | (sub['d'] > e)]
            ndin = (pd.to_datetime(e) - pd.to_datetime(s)).days + 1
            ndout = max(1, meta.get('days', 120) - ndin)
            seasons[name] = dict(in_units_per_day=float(ins['quantity'].sum() / ndin), out_units_per_day=float(out['quantity'].sum() / ndout),
                                 in_profit=float(ins['gross_profit'].sum()))
        # الجمعة البيضاء
        bf = si[(pd.to_datetime(si['day']) >= '2026-11-25')]
        normal = si[(pd.to_datetime(si['day']) >= '2026-11-04') & (pd.to_datetime(si['day']) < '2026-11-25')]
        black_friday = dict(rev_per_day_bf=float(bf['total_price'].sum() / max(1, bf['day'].nunique())),
                            rev_per_day_before=float(normal['total_price'].sum() / max(1, normal['day'].nunique())))

        # الدفعات / الصلاحية
        expiry = []
        for b in ProductBatch.objects.filter(expiry_date__isnull=False, current_quantity__gt=0, expiry_date__lte=today + timedelta(days=60)).select_related('product').order_by('expiry_date'):
            expiry.append(dict(name=b.product.name.replace(' [محاكاة]', ''), batch=b.batch_number, qty=f(b.current_quantity),
                               expiry=str(b.expiry_date), days_left=(b.expiry_date - today).days, value=f(b.current_quantity) * f(b.cost_price)))
        # FIFO vs FEFO: دفعات اتباعت منها بعد ما دفعة أقدم صلاحية كانت لسه موجودة
        near = ProductBatch.objects.filter(batch_number='DEAL-NEAR-EXP').first()
        fifo_case = None
        if near:
            fifo_case = dict(initial=f(near.initial_quantity), wasted_remaining=0.0)
            m = InventoryMovement.objects.filter(batch=near, movement_type='WASTE').first()
            fifo_case['wasted_remaining'] = f(m.quantity) if m else 0.0
            fifo_case['sold'] = fifo_case['initial'] - fifo_case['wasted_remaining'] - f(near.current_quantity)

        # توصيات الذكاء
        recs = [dict(type=r.recommendation_type, type_label=r.get_recommendation_type_display(), product=r.product.name.replace(' [محاكاة]', '') if r.product else None,
                     title=r.title, description=r.description, action=r.suggested_action, rationale=r.rationale, evidence=r.data_evidence,
                     confidence=r.confidence_level) for r in AIRecommendation.objects.all().order_by('recommendation_type', '-confidence_level')]
        interest = [dict(name=r['product'].name.replace(' [محاكاة]', ''), views=r['views'], sold=r['sold'], conv=r['conv'], cat_conv=r['cat_conv'], flag=bool(r['flag']))
                    for r in interest_report(days=7, min_views=10, conv_factor=0.5)]
        interest14 = [dict(name=r['product'].name.replace(' [محاكاة]', ''), views=r['views'], sold=r['sold'], conv=r['conv'], cat_conv=r['cat_conv'], flag=bool(r['flag']))
                      for r in interest_report(days=30, min_views=10, conv_factor=0.5)]

        out = dict(meta=meta, financial_summary=fin, waste_total=waste_total, expenses_by_cat=exp_cat,
                   net_after_waste=fin['net_operating_profit'] - waste_total,
                   products=prod_df.to_dict('records'), daily=daily.to_dict('records'), monthly=monthly.to_dict('records'), categories=cat.to_dict('records'),
                   offers=offers_eff, seasons=seasons, black_friday=black_friday, expiring=expiry, fifo_case=fifo_case,
                   recommendations=recs, interest_7d=interest, interest_30d=interest14,
                   returns=dict(count=Return.objects.count(), amount=f(sum(r.total_refund_amount for r in Return.objects.all()))),
                   stock_value_total=sum(stock_value.values()))
        with open('sim_results.json', 'w', encoding='utf-8') as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1, default=str)
        self.stdout.write(self.style.SUCCESS('تم كتابة sim_results.json'))
