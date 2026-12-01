from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.http import HttpResponseNotAllowed
from django.utils.http import url_has_allowed_host_and_scheme
import logging
security_log = logging.getLogger('security')
from .models import User
from apps.core.models import AuditLog
from apps.core.security import is_throttled, record_failed_attempt, clear_attempts, client_ip


def login_view(request):
    if request.user.is_authenticated:
        return redirect('core:dashboard')

    if request.method == 'POST':
        u = request.POST.get('username')
        p = request.POST.get('password')
        if is_throttled('login', request, u) or is_throttled('login-ip', request, ''):
            security_log.warning('login throttled ip=%s user=%s', client_ip(request), (u or '')[:40])
            messages.error(request, 'تم تجاوز الحد الأقصى للمحاولات. يرجى الانتظار 10 دقائق ثم المحاولة مجدداً.')
            return render(request, 'accounts/login.html')
        user = authenticate(request, username=u, password=p)
        if user is not None:
            clear_attempts('login', request, u)
            login(request, user)
            AuditLog.objects.create(
                user=user,
                action='CREATE',
                target_model='UserSession',
                description=f"تسجيل دخول ناجح للمستخدم {user.username} بدور {user.get_role_display()}"
            )
            messages.success(request, f'مرحباً بك مجدداً، {user.get_full_name() or user.username}!')
            next_url = request.GET.get('next') or request.POST.get('next')
            if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
                return redirect(next_url)
            return redirect('core:dashboard')
        else:
            record_failed_attempt('login', request, u)
            # per-IP counter (any username) so one IP cannot try many usernames
            for _ in range(1):
                from django.core.cache import cache as _c
                k = 'throttle:login-ip:' + client_ip(request) + ':'
                _c.add(k, 0, 600)
                try:
                    _c.incr(k)
                except ValueError:
                    _c.set(k, 1, 600)
            security_log.warning('login failed ip=%s user=%s', client_ip(request), (u or '')[:40])
            messages.error(request, 'اسم المستخدم أو كلمة المرور غير صحيحة.')

    return render(request, 'accounts/login.html')


def logout_view(request):
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if request.user.is_authenticated:
        AuditLog.objects.create(
            user=request.user,
            action='DELETE',
            target_model='UserSession',
            description=f"تسجيل خروج للمستخدم {request.user.username}"
        )
    logout(request)
    messages.info(request, 'تم تسجيل الخروج بنجاح.')
    return redirect('accounts:login')


@login_required
def users_list_view(request):
    if not request.user.is_admin_or_manager:
        messages.error(request, 'غير مصرح لك باستعراض قائمة المستخدمين.')
        return redirect('core:dashboard')
    users = User.objects.all().order_by('-date_joined')
    return render(request, 'accounts/users_list.html', {'users': users})


@login_required
def user_create_view(request):
    if not request.user.is_admin_or_manager:
        messages.error(request, 'إضافة المستخدمين متاحة للمدير فقط.')
        return redirect('core:dashboard')

    if request.method == 'POST':
        username = request.POST.get('username')
        first_name = request.POST.get('first_name', '')
        last_name = request.POST.get('last_name', '')
        phone = request.POST.get('phone', '')
        role = request.POST.get('role', 'CASHIER')
        password = request.POST.get('password')

        pw_error = None
        if not username or not password:
            pw_error = 'اسم المستخدم وكلمة المرور مطلوبين.'
        elif role not in dict(User.ROLE_CHOICES):
            pw_error = 'الدور الوظيفي غير صحيح.'
        elif role == 'ADMIN' and not request.user.is_superuser:
            pw_error = 'إنشاء حساب بدور ADMIN متاح للـ Superuser فقط.'
        else:
            try:
                validate_password(password, user=User(username=username, first_name=first_name, last_name=last_name))
            except ValidationError as exc:
                pw_error = ' '.join(exc.messages)
        if pw_error:
            messages.error(request, pw_error)
        elif User.objects.filter(username=username).exists():
            messages.error(request, 'اسم المستخدم موجود مسبقاً.')
        else:
            user = User.objects.create_user(
                username=username,
                password=password,
                first_name=first_name,
                last_name=last_name,
                phone=phone,
                role=role
            )
            AuditLog.objects.create(
                user=request.user,
                action='CREATE',
                target_model='User',
                target_id=str(user.id),
                description=f"إنشاء حساب مستخدم جديد {user.username} بدور {user.get_role_display()}"
            )
            messages.success(request, f'تم إنشاء حساب المستخدم {username} بنجاح.')
            return redirect('accounts:users_list')

    return render(request, 'accounts/user_form.html')


@login_required
def user_edit_view(request, user_id):
    """المدير فقط يعدل صلاحيات (دور) أي مستخدم مسجل، ويفعل/يعطل حسابه."""
    if not request.user.is_admin_or_manager:
        messages.error(request, 'تعديل المستخدمين متاح للمدير فقط.')
        return redirect('core:dashboard')

    target = get_object_or_404(User, id=user_id)
    if target.is_superuser and not request.user.is_superuser:
        messages.error(request, 'لا يمكن تعديل حساب Superuser إلا بواسطة Superuser.')
        return redirect('accounts:users_list')

    if request.method == 'POST':
        role = request.POST.get('role', target.role)
        if (role == 'ADMIN' and target.role != 'ADMIN') and not request.user.is_superuser:
            messages.error(request, 'ترقية مستخدم إلى ADMIN متاحة للـ Superuser فقط.')
            return render(request, 'accounts/user_edit.html', {'target': target, 'roles': User.ROLE_CHOICES})
        if role not in dict(User.ROLE_CHOICES):
            messages.error(request, 'الدور الوظيفي غير صحيح.')
            return render(request, 'accounts/user_edit.html', {'target': target, 'roles': User.ROLE_CHOICES})

        is_self = target.id == request.user.id
        wants_active = 'is_active' in request.POST
        if is_self and (role != target.role or not wants_active):
            messages.error(request, 'لا يمكنك تغيير دورك أو تعطيل حسابك بنفسك.')
            return render(request, 'accounts/user_edit.html', {'target': target, 'roles': User.ROLE_CHOICES})

        changes = []
        if role != target.role:
            changes.append(f"الدور من {target.get_role_display()} إلى {dict(User.ROLE_CHOICES)[role]}")
            target.role = role
        if wants_active != target.is_active:
            changes.append('تفعيل الحساب' if wants_active else 'تعطيل الحساب')
            target.is_active = wants_active

        target.first_name = request.POST.get('first_name', target.first_name)
        target.last_name = request.POST.get('last_name', target.last_name)
        target.phone = request.POST.get('phone', target.phone)
        target.notes = request.POST.get('notes', target.notes)

        new_password = request.POST.get('password', '').strip()
        if new_password:
            try:
                validate_password(new_password, user=target)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
                return render(request, 'accounts/user_edit.html', {'target': target, 'roles': User.ROLE_CHOICES})
            target.set_password(new_password)
            changes.append('تغيير كلمة المرور')

        target.save()
        AuditLog.objects.create(
            user=request.user,
            action='UPDATE',
            target_model='User',
            target_id=str(target.id),
            description=f"تعديل صلاحيات/بيانات المستخدم {target.username}: " + ('، '.join(changes) if changes else 'بيانات شخصية فقط')
        )
        messages.success(request, f'تم حفظ تعديلات المستخدم {target.username} بنجاح.')
        return redirect('accounts:users_list')

    return render(request, 'accounts/user_edit.html', {'target': target, 'roles': User.ROLE_CHOICES})
