# -*- coding: utf-8 -*-
"""
تغيير كلمات المرور الافتراضية قبل ما تفتح Market Manager على لينك عام.

    python shared_access.py                  # يغيّر أي حساب لسه على كلمة المرور الافتراضية
    python shared_access.py --show           # يعرض حالة الحسابات من غير ما يغيّر حاجة
    python shared_access.py --restore-defaults   # يرجّع كلمات المرور الافتراضية (بعد ما تخلص المشاركة)

كلمات المرور الجديدة بتتكتب في ملف SHARED-PASSWORDS.txt في فولدر المشروع.
"""

import os
import secrets
import string
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'market_core.settings')

# (اسم المستخدم, كلمة المرور الافتراضية, الوصف)
DEFAULTS = [
    ('admin', 'admin1234', 'مدير عام'),
    ('cashier1', 'cashier123', 'كاشير'),
    ('accountant', 'acc1234', 'محاسب'),
]

OUT_FILE = os.path.join(BASE_DIR, 'SHARED-PASSWORDS.txt')
ALPHABET = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'


def make_password(length=14):
    """كلمة مرور عشوائية قوية (حروف كبيرة وصغيرة وأرقام)."""
    while True:
        pwd = ''.join(secrets.choice(ALPHABET) for _ in range(length))
        if (any(c.islower() for c in pwd) and any(c.isupper() for c in pwd)
                and any(c.isdigit() for c in pwd)):
            return pwd


def main():
    args = [a.lower() for a in sys.argv[1:]]
    show_only = '--show' in args
    restore = '--restore-defaults' in args

    try:
        import django
        django.setup()
        from django.contrib.auth import get_user_model
    except Exception as exc:  # noqa: BLE001
        print('  [مشكلة] مقدرتش أحمّل المشروع: %s' % exc)
        print('  [Problem] Could not load the Django project: %s' % exc)
        return 1

    User = get_user_model()

    if show_only:
        print()
        print('  حالة الحسابات:')
        for username, default_pwd, role in DEFAULTS:
            user = User.objects.filter(username=username).first()
            if user is None:
                print('    %-12s : الحساب غير موجود' % username)
            elif user.check_password(default_pwd):
                print('    %-12s : لسه على كلمة المرور الافتراضية (!)' % username)
            else:
                print('    %-12s : كلمة المرور متغيرة' % username)
        print()
        return 0

    changed = []
    already = []
    missing = []

    for username, default_pwd, role in DEFAULTS:
        user = User.objects.filter(username=username).first()
        if user is None:
            missing.append(username)
            continue
        if restore:
            user.set_password(default_pwd)
            user.save(update_fields=['password'])
            changed.append((username, default_pwd, role, True))
            continue
        if user.check_password(default_pwd):
            new_pwd = make_password()
            user.set_password(new_pwd)
            user.save(update_fields=['password'])
            changed.append((username, new_pwd, role, False))
        else:
            already.append(username)

    print()
    if not changed:
        print('  كل كلمات المرور متغيرة بالفعل، مفيش حاجة محتاجة تغيير.')
        if already:
            print('  الحسابات: %s' % ', '.join(already))
        print()
        return 0

    if restore:
        print('  رجّعت كلمات المرور الافتراضية (اللي في الـREADME):')
    else:
        print('  كلمات المرور الجديدة (احفظها، مش هتظهر تاني):')
    print()
    for username, pwd, role, is_default in changed:
        print('    %-12s : %s      (%s)' % (username, pwd, role))
    print()

    if already:
        print('  حسابات كانت متغيرة من قبل وسيبتها زي ما هي: %s' % ', '.join(already))
    if missing:
        print('  حسابات مش موجودة في قاعدة البيانات: %s' % ', '.join(missing))
    print()

    if restore:
        try:
            if os.path.exists(OUT_FILE):
                os.remove(OUT_FILE)
        except OSError:
            pass
        print('  ملاحظة: دي كلمات المرور الافتراضية المعروفة، فمتشاركش اللينك وهي شغالة.')
        print()
        return 0

    lines = []
    lines.append('Market Manager - كلمات المرور الجديدة للمشاركة')
    lines.append('=' * 50)
    lines.append('')
    lines.append('اتغيرت بتاريخ: %s' % datetime.now().strftime('%Y-%m-%d %H:%M'))
    lines.append('')
    lines.append('ابعت كلمة المرور للشخص اللي هيدخل معاك في رسالة خاصة،')
    lines.append('ولما تخلص المشاركة امسح الملف ده.')
    lines.append('')
    lines.append('%-12s | %-16s | %s' % ('اسم المستخدم', 'كلمة المرور', 'الدور'))
    lines.append('-' * 50)
    for username, pwd, role, _ in changed:
        lines.append('%-12s | %-16s | %s' % (username, pwd, role))
    lines.append('')
    lines.append('عنوان الدخول: نفس لينك المشاركة + /accounts/login/')
    lines.append('')
    lines.append('لو عايز ترجع كلمات المرور الافتراضية بعد ما تخلص:')
    lines.append('    python shared_access.py --restore-defaults')
    lines.append('')

    try:
        with open(OUT_FILE, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(lines))
        print('  اتحفظت في الملف: SHARED-PASSWORDS.txt')
    except OSError as exc:
        print('  [تحذير] مقدرتش أكتب ملف كلمات المرور: %s' % exc)
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
