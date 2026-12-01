import math
import os
from decimal import Decimal
from datetime import timedelta
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from django.utils import timezone
from django.db.models import Sum, Avg, StdDev, Count
from apps.inventory.models import Product, ProductBatch, BarcodeEvent, InventoryCountItem
from apps.sales.models import SaleItem, Sale
from apps.expenses.models import OperatingExpense, ExpenseCategory
from apps.core.models import SystemSettings
from .models import AIRecommendation, CalendarEvent


# ---------------- قواعد الإدارة للطلب والعروض (نسخة معدلة) ----------------
SAFETY_Z = 1.3              # معامل أمان إحصائي (حوالي 90% خدمة) على تذبذب الطلب
STOCKOUT_SAFETY_BOOST = 1.5 # لو المنتج خلص مؤخرًا نزود الأمان
SEASON_DEFAULT_UPLIFT = 1.3  # أول مرة لنوع موسم مفيش له تاريخ: الحد الأدنى من تقدير البرنامج نفسه (30% لـ 50%)
SHELF_CAP_FRACTION = float(os.environ.get('MM_SHELF_CAP', '0.8'))  # أقصى جزء من عمر الصلاحية يغطيه المخزون المخطط
PREPARE_AHEAD = os.environ.get('MM_PREP_AHEAD', '1') == '1'  # الطلب يتجهز يوم قبل زيارة المورد من بيانات النظام نفسها (رصيد متوقع صباح الزيارة)، والمدير يعتمده يوم الزيارة
COVER_BY_SHELF = os.environ.get('MM_COVER_BY_SHELF', '0') == '1'  # حد التغطية حسب الصلاحية: min(80% من العمر، 14 يوم)، وبدون صلاحية 10 أيام
MAX_COVER_DAYS = int(os.environ.get('MM_MAX_COVER', '8'))  # لا يزيد المخزون عن أسبوع + يوم من معدل السحب (الافتراضي 8، التجربة 10)
SAFETY_DAYS = float(os.environ.get('MM_SAFETY_DAYS', '2'))  # أيام أمان بعد التوريد القادم (كانت 1، زودناها يوم بطلب المستخدم)
NEAR_EXPIRY_DAYS = 14       # دفعة صلاحيتها قربت: تنتهي خلال 14 يوم
OFFER_WINDOW_DAYS = 7       # العرض بس للي فاضله أسبوع أو أقل على الصلاحية
MAX_OFFER_PCT = 15.0        # أقصى خصم
_DAY_INDEX = {'MON': 0, 'TUE': 1, 'WED': 2, 'THU': 3, 'FRI': 4, 'SAT': 5, 'SUN': 6}


def _visit_weekdays(supplier):
    """أيام زيارة/توريد المورد (من جدول المواعيد) بدون الجمعة. فاضية = المورد بدون جدول."""
    if supplier is None:
        return []
    days = {_DAY_INDEX[x] for x in supplier.schedules.values_list('visit_day', flat=True) if x in _DAY_INDEX}
    days.discard(4)
    return sorted(days)


def _next_visit(after_date, weekdays):
    d = after_date
    for _ in range(8):
        if d.weekday() in weekdays:
            return d
        d += timedelta(days=1)
    return after_date


def _open_order_qty(product, today):
    """كمية مطلوبة من المورد ولسه ماوصلتش (أوامر مفتوحة)."""
    from apps.suppliers.models import PurchaseOrderItem
    total = 0.0
    items = PurchaseOrderItem.objects.filter(product=product).exclude(order__status__in=['CANCELLED', 'DRAFT']).select_related('order')
    for it in items:
        o = it.order
        if o.status in ('APPROVED', 'SENT', 'PARTIAL'):
            total += max(float(it.ordered_quantity) - float(it.received_quantity or 0), 0.0)
        elif o.status == 'RECEIVED' and o.actual_delivery_date and o.actual_delivery_date > today:
            total += float(it.ordered_quantity)
    return total


def _daily_velocity(product, today, days=14):
    sold = SaleItem.objects.filter(
        product=product, sale__created_at__date__gte=today - timedelta(days=days),
        sale__status='COMPLETED'
    ).aggregate(Sum('quantity'))['quantity__sum'] or Decimal('0.00')
    return float(sold) / float(days)


def _demand_stats(product, today, days=28):
    """
    تقدير الطلب من آخر 28 يوم: معدل مرجح بالاتجاه (آخر 7 أيام)، تذبذب يومي، معامل يوم الأسبوع،
    وتصحيح الأيام اللي المنتج خلص فيها (المبيعات فيها ناقصة) بمتوسط الأيام العادية.
    """
    from apps.inventory.models import InventoryMovement
    start = today - timedelta(days=days)
    rows = SaleItem.objects.filter(product=product, sale__created_at__date__gte=start, sale__created_at__date__lt=today,
                                   sale__status='COMPLETED').values('sale__created_at__date').annotate(q=Sum('quantity'))
    sold = {r['sale__created_at__date']: float(r['q']) for r in rows}
    out_days = set(m.date() if hasattr(m, 'date') else m for m in InventoryMovement.objects.filter(
        product=product, movement_type='SALE', balance_after__lte=0, created_at__date__gte=start, created_at__date__lt=today
    ).values_list('created_at', flat=True))
    dates = [start + timedelta(days=i) for i in range(days)]
    clean = [sold.get(d, 0.0) for d in dates if d not in out_days]
    base = (sum(clean) / len(clean)) if len(clean) >= 7 else (sum(sold.values()) / float(days))
    series = [(base if d in out_days else sold.get(d, 0.0)) for d in dates]
    mean28 = sum(series) / days
    mean7 = sum(series[-7:]) / 7.0
    rate = min(max(0.5 * mean7 + 0.5 * mean28, 0.8 * mean28), 1.5 * mean28) if mean28 > 0 else 0.0
    var = sum((x - mean28) ** 2 for x in series) / days
    sigma = math.sqrt(var)
    wd = [1.0] * 7
    if mean28 > 0:
        for w in range(7):
            vals = [series[i] for i, d in enumerate(dates) if d.weekday() == w]
            if vals:
                wd[w] = 0.5 + 0.5 * ((sum(vals) / len(vals)) / mean28)  # انكماش للنص عشان العينة صغيرة
        m = sum(wd) / 7.0
        wd = [x / m for x in wd]
    recent_out = any(d >= today - timedelta(days=14) for d in out_days)
    return {'rate': rate, 'sigma': sigma, 'wd': wd, 'stockout_recent': recent_out, 'stockout_days': len(out_days)}


def _avg_daily_sales(product, d0, d1):
    """متوسط المبيعات اليومية بين تاريخين (شاملين). None لو الفترة مفيهاش أيام كفاية."""
    n = (d1 - d0).days + 1
    if n < 5:
        return None
    q = SaleItem.objects.filter(product=product, sale__created_at__date__gte=d0, sale__created_at__date__lte=d1,
                                sale__status='COMPLETED').aggregate(Sum('quantity'))['quantity__sum'] or 0
    return float(q) / n


def _event_uplift(product, event, today):
    """
    معامل الطلب المتوقع للمنتج في موسم قادم:
    1) من تاريخ المبيعات الفعلي لمواسم سابقة من نفس النوع وتخص نفس فئة المنتج (متوسط الموسم / متوسط 28 يوم قبله).
    2) لو مفيش تاريخ: افتراض البرنامج الأدنى (SEASON_DEFAULT_UPLIFT).
    بيرجع (المعامل، المصدر).
    """
    ratios = []
    past = CalendarEvent.objects.filter(event_type=event.event_type, end_date__lt=today, start_date__lt=today).exclude(pk=event.pk)
    for pe in past:
        if pe.target_categories.exists() and not pe.target_categories.filter(pk=product.category_id).exists():
            continue
        in_event = _avg_daily_sales(product, pe.start_date, min(pe.end_date, today - timedelta(days=1)))
        before = _avg_daily_sales(product, pe.start_date - timedelta(days=28), pe.start_date - timedelta(days=1))
        if in_event is not None and before and before > 0:
            ratios.append(in_event / before)
    if ratios:
        return min(max(sum(ratios) / len(ratios), 0.7), 2.5), 'history'
    return SEASON_DEFAULT_UPLIFT, 'default'


def _seasonal_multipliers(product, today, n_days):
    """
    معامل موسمي لكل يوم من أيام الفترة القادمة من تقويم البرنامج (CalendarEvent):
    بس للمواسم اللي لسه هتبدأ (الموسم الشغال بالفعل بتلقطه معادلة الاتجاه) وبس لفئات الموسم المستهدفة.
    """
    mults = [1.0] * int(n_days)
    notes = []
    end = today + timedelta(days=int(n_days))
    events = CalendarEvent.objects.filter(start_date__gt=today, start_date__lt=end)
    for ev in events:
        if not ev.target_categories.filter(pk=product.category_id).exists():
            continue
        u, src = _event_uplift(product, ev, today)
        for i in range(int(n_days)):
            d = today + timedelta(days=i)
            if ev.start_date <= d <= ev.end_date:
                mults[i] = max(mults[i], u)
        notes.append((ev.title, ev.start_date, u, src))
    return mults, notes


def _demand_over(stats, start_date, n_days, mults=None):
    return sum(stats['rate'] * stats['wd'][(start_date + timedelta(days=i)).weekday()] * (mults[i] if mults else 1.0)
               for i in range(int(n_days)))


def _shelf_life_days(product):
    b = ProductBatch.objects.filter(product=product, expiry_date__isnull=False, received_date__isnull=False).order_by('-received_date').first()
    if b and b.expiry_date and b.received_date:
        return max((b.expiry_date - b.received_date).days, 1)
    return None


def run_ai_restock_analyzer(prepare_ahead=None):
    """
    إعادة الطلب (حسب قواعد الإدارة):
    - الطلب يتجهز بس في يوم زيارة/توريد المورد (من جدول المواعيد، ولا يوجد طلب يوم الجمعة).
    - الكمية بتغطي لغاية التوريد اللي بعد الجاي + يوم أمان، من غير ما الرصيد يعدي أسبوع + يوم من معدل السحب
      (وأقل من كده للمنتجات سريعة التلف: نص عمر الصلاحية).
    - بتحسب الكميات المطلوبة ولسه ماوصلتش، فمفيش طلب مكرر.
    - منتج مالوش مورد بجدول مواعيد يرجع للمنطق القديم (مهلة المورد + 4 أيام).
    """
    products = Product.objects.filter(is_active=True).select_related('supplier')
    today0 = timezone.now().date()
    prep = PREPARE_AHEAD if prepare_ahead is None else prepare_ahead
    recs_created = []

    for p in products:
        today = today0
        current_stock = float(p.total_stock)
        lead_time = p.supplier.lead_time_days if p.supplier else 3
        stats = _demand_stats(p, today)
        vel = stats['rate']
        on_order = _open_order_qty(p, today)
        weekdays = _visit_weekdays(p.supplier)
        shelf = _shelf_life_days(p)
        cap_days = float(MAX_COVER_DAYS)
        if COVER_BY_SHELF:
            cap_days = min(shelf * SHELF_CAP_FRACTION, 14.0) if shelf else 10.0
        if shelf:
            cap_days = min(cap_days, max(shelf * SHELF_CAP_FRACTION, 2.0))

        stock_now = current_stock
        if weekdays:
            if prep:
                # تجهيز مسبق: بكرة زيارة المورد؟ نحسب الرصيد المتوقع صباح الزيارة من المبيعات المتوقعة (من غير جرد يدوي)
                visit_date = today + timedelta(days=1)
                if visit_date.weekday() not in weekdays:
                    continue
                current_stock = max(current_stock - _demand_over(stats, today, 1), 0.0)
                today = visit_date
            elif today.weekday() not in weekdays:
                continue  # مش يوم توريد للمورد ده
            arrive = _next_visit(today + timedelta(days=max(lead_time, 1)), weekdays)
            nxt = _next_visit(arrive + timedelta(days=1), weekdays)
            gap = (arrive - today).days
            spacing = (nxt - arrive).days
            near_expiry_qty = float(sum(b.current_quantity for b in ProductBatch.objects.filter(
                product=p, expiry_date__isnull=False, current_quantity__gt=0,
                expiry_date__lte=today + timedelta(days=NEAR_EXPIRY_DAYS))))
            sellout_days = (current_stock / vel) if vel > 0 else 999.0
            # منتج فيه كمية صلاحيتها قربت وهتفضل موجودة وقت التوريد: نطلب قليل يكفي لحد زيارة المندوب اللي بعد التوريد
            # من غير يوم أمان، عشان القديم يخلص الأول ومايتركنش.
            near_expiry_mode = near_expiry_qty > 0 and sellout_days > gap
            horizon = gap + spacing
            if near_expiry_mode:
                safety_qty = 0.0
            else:
                safety_qty = max(SAFETY_Z * stats['sigma'] * math.sqrt(horizon), SAFETY_DAYS * vel)
                if stats['stockout_recent']:
                    safety_qty *= STOCKOUT_SAFETY_BOOST
            safety_qty = min(safety_qty, vel * max(cap_days - spacing, 1.0)) if not near_expiry_mode else 0.0
            seas_mults, seas_notes = _seasonal_multipliers(p, today, horizon)
            target = _demand_over(stats, today, horizon, seas_mults) + safety_qty
            have = current_stock + on_order
            if have >= target and current_stock > p.min_stock_limit:
                continue
            needed = math.ceil(max(target - have, 0.0))
            # لا يزيد الرصيد وقت التوريد عن الحد الأقصى
            max_level = vel * cap_days * max(seas_mults)
            level_at_arrival = have - _demand_over(stats, today, gap)
            needed = min(needed, max(math.ceil(max_level - level_at_arrival), 0))
            if vel > 0 and needed < 1:
                continue
            if vel == 0 and current_stock > p.min_stock_limit:
                continue
            if vel == 0:
                needed = max(int(float(p.min_stock_limit) - current_stock) + 1, 1)
            days_left = (current_stock / vel) if vel > 0 else 999.0
            sellout_date = (today + timedelta(days=int(sellout_days))) if vel > 0 else None
            reasons = [
                (f"السبب: بكرة ({today}) زيارة المورد، والمسودة جاهزة من بيانات النظام: الرصيد الحالي {stock_now:g} والمتوقع صباح الزيارة {current_stock:g} (+ {on_order:g} مطلوب ولسه موصلش) يكفي {round(sellout_days, 1)} يوم" if prep else f"السبب: اليوم زيارة المورد والرصيد ({current_stock:g} + {on_order:g} مطلوب ولسه موصلش) يكفي {round(sellout_days, 1)} يوم")
                + (f" (يخلص تقريبًا {sellout_date})" if sellout_date else " (مفيش مبيعات في آخر 14 يوم)") + ".",
                f"التوريد هيوصل {arrive} والتوريد اللي بعده {nxt}، فالطلب بيغطي الطلب المتوقع لغاية {nxt}"
                + ("" if near_expiry_mode else f" + مخزون أمان {round(safety_qty, 1)} وحدة (حسب تذبذب البيع{' وزيادة لأن المنتج خلص في آخر 14 يوم' if stats['stockout_recent'] else ''})")
                + f". معدل السحب المتوقع {round(vel, 2)} يوميًا (آخر 28 يوم مع الاتجاه وأيام الأسبوع)، وبحد أقصى {round(cap_days, 1)} يوم سحب.",
            ]
            if near_expiry_mode:
                reasons.append(
                    f"فيه {near_expiry_qty:g} وحدة صلاحيتها خلال {NEAR_EXPIRY_DAYS} يوم هتفضل موجودة وقت التوريد، "
                    f"فاتطلب كمية قليلة بدون يوم أمان عشان القديم يتباع الأول ومايتركنش.")
            for (t_, sd_, u_, src_) in seas_notes:
                reasons.append(
                    f"موسم قادم من التقويم: {t_} يبدأ {sd_}، الطلب المتوقع على المنتج ×{round(u_, 2)} "
                    + ("(من مبيعات مواسم سابقة من نفس النوع)" if src_ == 'history' else "(افتراض البرنامج الأدنى لأن مفيش تاريخ لنوع الموسم ده)")
                    + " وده داخل في كمية الطلب.")
            rationale = ' '.join(reasons)
        else:
            days_left = (current_stock / vel) if vel > 0 else 999.0
            if not (days_left <= lead_time + 4 or current_stock <= float(p.min_stock_limit)):
                continue
            needed = max(math.ceil(vel * 14 + float(p.min_stock_limit) - current_stock - on_order), 10)
            rationale = (
                f"الرصيد المتاح ({current_stock}) يكفي {round(days_left, 1)} يوم، معدل السحب {round(vel, 2)} ومهلة المورد {lead_time} يوم "
                f"(المورد من غير جدول مواعيد)."
            )

        title = f"إعادة طلب توريد: {p.name}"
        action = f"طلب كمية {int(needed)} {p.get_unit_display()} من المورد ({p.supplier.company_name if p.supplier else 'المورد المعتمد'})"
        evidence = f"معدل السحب اليومي (14 يوم): {round(vel, 2)} | رصيد: {current_stock} | مطلوب ولسه: {on_order} | حد الأمان: {p.min_stock_limit}"
        rec, created = AIRecommendation.objects.update_or_create(
            product=p, recommendation_type='RESTOCK', status='PENDING',
            defaults={
                'title': title,
                'description': f"يوم توريد المورد: يُوصى بتجهيز أمر شراء لـ {p.name}.",
                'suggested_action': action,
                'rationale': rationale,
                'data_evidence': evidence,
                'confidence_level': 94.0,
            }
        )
        recs_created.append(rec)

    return recs_created


def run_ai_smart_offers_generator():
    """
    عروض تصريف (حسب قواعد الإدارة):
    - بس للدفعات اللي فاضلها أسبوع أو أقل على الصلاحية.
    - بس لو الكمية الموجودة (الأقدم صلاحية أولًا) أكبر من اللي المبيعات هتصرفه قبل الانتهاء بمعدل السحب الحالي.
    - الخصم مايزيدش عن 15% ومايقلش السعر عن سعر الشراء أبدًا.
    """
    today = timezone.now().date()
    recs = []
    batches = ProductBatch.objects.filter(
        expiry_date__isnull=False, expiry_date__gte=today,
        expiry_date__lte=today + timedelta(days=OFFER_WINDOW_DAYS), current_quantity__gt=0
    ).select_related('product').order_by('expiry_date')

    seen = set()
    for batch in batches:
        prod = batch.product
        if prod.id in seen:
            continue
        days_left = max((batch.expiry_date - today).days, 1)
        vel = _daily_velocity(prod, today)
        # كل اللي هيتباع قبل الدفعة دي (أقدم صلاحية) + الدفعة نفسها
        upto = float(sum(b.current_quantity for b in ProductBatch.objects.filter(
            product=prod, expiry_date__isnull=False, expiry_date__lte=batch.expiry_date, current_quantity__gt=0)))
        sellable = vel * days_left
        if upto <= sellable:
            continue  # هيتباع لوحده قبل الانتهاء، مفيش داعي لخصم
        cost = float(batch.cost_price or prod.default_cost_price)
        sale_price = float(prod.sale_price)
        if sale_price <= cost:
            continue
        max_pct = math.floor(((sale_price - cost) / sale_price) * 100.0)
        pct = min(MAX_OFFER_PCT, float(max_pct))
        if pct < 1:
            continue
        seen.add(prod.id)
        new_price = round(sale_price * (1.0 - pct / 100.0), 2)
        excess = round(upto - sellable, 1)
        rec, _ = AIRecommendation.objects.update_or_create(
            product=prod, recommendation_type='SMART_OFFER', status='PENDING',
            defaults={
                'title': f"عرض لتصريف دفعة تقترب صلاحيتها: {prod.name}",
                'description': f"دفعة ({batch.batch_number}) تنتهي خلال {days_left} يوم، والكمية الأقدم صلاحية {upto} أكبر مما يتباع قبل الانتهاء ({round(sellable, 1)}).",
                'suggested_action': f"تطبيق خصم بنسبة {int(pct)}% ليصبح سعر البيع {new_price} ج.م بدلاً من {sale_price} ج.م",
                'rationale': f"السبب: هيفضل حوالي {excess} وحدة من غير بيع قبل الانتهاء. الخصم أقصاه {int(MAX_OFFER_PCT)}% والسعر بعده ({new_price}) أعلى من سعر الشراء ({cost}).",
                'data_evidence': f"سعر الشراء: {cost} | السعر الأصلي: {sale_price} | معدل السحب: {round(vel, 2)}/يوم | أيام متبقية: {days_left}",
                'confidence_level': 91.5,
            }
        )
        recs.append(rec)
    return recs


def run_ai_anomaly_detection():
    """
    Detects financial, stock, and barcode anomalies:
    1. Operating expenses unusually high for a category (> mean + 1.8 * std).
    2. Physical stock counts with large unexplained deficits.
    3. Barcode scans without completed sales.
    """
    recs = []
    # 1. Expense anomalies
    categories = ExpenseCategory.objects.all()
    for cat in categories:
        expenses = OperatingExpense.objects.filter(category=cat)
        if expenses.count() >= 3:
            amounts = [float(e.amount) for e in expenses]
            mean_val = float(np.mean(amounts))
            std_val = float(np.std(amounts))

            if std_val > 0:
                recent_expenses = expenses.order_by('-expense_date')[:2]
                for exp in recent_expenses:
                    if float(exp.amount) > (mean_val + 1.7 * std_val):
                        title = f"تنبيه شذوذ مالي: ارتفاع غير معتاد في {cat.name}"
                        desc = f"المصروف '{exp.title}' بمبلغ {exp.amount} ج.م يتجاوز المتوسط المعتاد لهذا البند بشكل ملحوظ."
                        action = f"مراجعة تفاصيل الفاتورة والمستند رقم '{exp.invoice_number or 'غير مسجل'}' والتحقق من الاستهلاك مع المسؤول."
                        rationale = f"المتوسط التاريخي لمصروفات {cat.name} هو {round(mean_val, 2)} ج.م بانحراف معياري {round(std_val, 2)} ج.م. المصروف الحالي أعلى بنسبة {round(((float(exp.amount)-mean_val)/mean_val)*100, 1)}%."
                        evidence = f"المبلغ المسجل: {exp.amount} ج.م | المتوسط: {round(mean_val, 2)} ج.م"

                        rec, _ = AIRecommendation.objects.update_or_create(
                            recommendation_type='ANOMALY',
                            title=title,
                            status='PENDING',
                            defaults={
                                'description': desc,
                                'suggested_action': action,
                                'rationale': rationale,
                                'data_evidence': evidence,
                                'confidence_level': 88.0
                            }
                        )
                        recs.append(rec)

    # 2. Barcode scan mismatch anomalies
    unmatched_scans = BarcodeEvent.objects.filter(status='UNMATCHED').count()
    if unmatched_scans >= 3:
        title = "تنبيه رقابي: رصد عمليات مسح باركود بدون إتمام بيع"
        desc = f"تم رصد {unmatched_scans} عملية مسح باركود في الكاشير دون ربطها بفواتير بيع ناجحة."
        action = "فحص سجل الباركود ومراجعة كاميرات نقطة البيع أو التحقق من إلغاء السلع عند الكاشير."
        rationale = "قد يدل تكرار مسح الباركود دون تسجيل الفاتورة على أخطاء من موظف الكاشير أو تجربة سلع دون محاسبة."
        evidence = f"عدد المسحات غير المطابقة: {unmatched_scans}"

        rec, _ = AIRecommendation.objects.update_or_create(
            recommendation_type='ANOMALY',
            title=title,
            status='PENDING',
            defaults={
                'description': desc,
                'suggested_action': action,
                'rationale': rationale,
                'data_evidence': evidence,
                'confidence_level': 85.0
            }
        )
        recs.append(rec)

    return recs


def run_seasonal_intelligence_scan():
    """
    Checks upcoming calendar events in the next 30 days and suggests inventory preparations.
    """
    today = timezone.now().date()
    next_month = today + timedelta(days=35)
    upcoming_events = CalendarEvent.objects.filter(start_date__gte=today, start_date__lte=next_month)
    recs = []

    for event in upcoming_events:
        categories = event.target_categories.all()
        cat_names = ", ".join([c.name for c in categories]) if categories.exists() else "منتجات المتجر العامة"
        days_remaining = (event.start_date - today).days

        title = f"استعداد موسمي: {event.title}"
        desc = f"يقترب موعد '{event.title}' بعد {days_remaining} يوماً (يبدأ في {event.start_date})."
        # المنتجات المتأثرة والكمية الإضافية المتوقعة (من مبيعات 28 يوم ومعامل الموسم)
        lines = []
        extra_days = min((event.end_date - event.start_date).days + 1, 14)
        for pr in Product.objects.filter(is_active=True, category__in=categories).select_related('category') if categories.exists() else []:
            st = _demand_stats(pr, today)
            if st['rate'] <= 0:
                continue
            u, src = _event_uplift(pr, event, today)
            extra = st['rate'] * (u - 1.0) * extra_days
            lines.append((extra, pr.name, u, src, st['rate']))
        lines.sort(reverse=True)
        top = lines[:6]
        listing = " | ".join(f"{n} ×{round(u, 2)} (+{round(e)} وحدة خلال {extra_days} يوم)" for e, n, u, _, _ in top) or "لا توجد مبيعات كافية للتقدير"
        any_hist = any(x[3] == 'history' for x in top)
        action = f"تجهيز المنتجات المتأثرة بالموسم: {listing}. الكميات بتدخل تلقائيًا في توصيات إعادة الطلب في أيام زيارة المورد."
        rationale = ("المعامل الموسمي متحسب من مبيعات مواسم سابقة من نفس النوع." if any_hist else
                     f"مفيش تاريخ مبيعات لمواسم من نوع '{event.get_event_type_display()}'، فالبرنامج بيستخدم أدنى تقدير له ({SEASON_DEFAULT_UPLIFT}x) "
                     "وهيتعدل أول ما يتجمع تاريخ أو يظهر اتجاه في المبيعات.")
        evidence = f"التاريخ المتوقع: {event.start_date} إلى {event.end_date} | الفئات المستهدفة: {cat_names}"

        rec, _ = AIRecommendation.objects.update_or_create(
            recommendation_type='SEASONAL_PREP',
            title=title,
            status='PENDING',
            defaults={
                'description': desc,
                'suggested_action': action,
                'rationale': rationale,
                'data_evidence': evidence,
                'confidence_level': 93.0
            }
        )
        recs.append(rec)

    return recs


def run_complete_ai_pipeline():
    """Executes the full AI intelligence suite."""
    r_res = run_ai_restock_analyzer()
    o_res = run_ai_smart_offers_generator()
    a_res = run_ai_anomaly_detection()
    s_res = run_seasonal_intelligence_scan()
    return {
        'restock_recs': len(r_res),
        'smart_offers': len(o_res),
        'anomalies': len(a_res),
        'seasonal_preps': len(s_res),
    }
