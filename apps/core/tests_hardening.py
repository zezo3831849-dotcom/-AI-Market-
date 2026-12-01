import json
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, Client, override_settings

User = get_user_model()


class HardeningTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(username='boss', password='Str0ng-Pass-12', role='ADMIN',
                                              is_staff=True, is_superuser=True)
        self.manager = User.objects.create_user(username='mgr', password='Str0ng-Pass-12', role='MANAGER', is_staff=True)
        self.cashier = User.objects.create_user(username='cash', password='Str0ng-Pass-12', role='CASHIER')
        self.acct = User.objects.create_user(username='acc', password='Str0ng-Pass-12', role='ACCOUNTANT')

    # settings
    def test_debug_and_secret_not_default(self):
        self.assertFalse(settings.DEBUG)
        self.assertNotIn('insecure', settings.SECRET_KEY)
        self.assertNotIn('*', settings.ALLOWED_HOSTS)

    def test_cookie_flags(self):
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, 'Lax')
        self.assertEqual(settings.X_FRAME_OPTIONS, 'DENY')

    # headers
    def test_security_headers_present(self):
        r = self.client.get('/accounts/login/')
        self.assertIn("frame-ancestors 'none'", r['Content-Security-Policy'])
        self.assertEqual(r['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(r['X-Frame-Options'], 'DENY')
        self.assertIn('Referrer-Policy', r)
        self.assertEqual(r['Cache-Control'], 'no-store')

    def test_no_cors_headers(self):
        r = self.client.get('/accounts/login/', HTTP_ORIGIN='https://evil.example')
        self.assertNotIn('Access-Control-Allow-Origin', r)

    def test_unknown_host_rejected(self):
        r = self.client.get('/accounts/login/', HTTP_HOST='evil.example')
        self.assertEqual(r.status_code, 400)

    # auth
    def test_passwords_are_hashed(self):
        self.assertTrue(self.cashier.password.startswith('pbkdf2_'))
        self.assertNotIn('Str0ng', self.cashier.password)

    def test_login_open_redirect_blocked(self):
        r = self.client.post('/accounts/login/?next=https://evil.example/x', {'username': 'cash', 'password': 'Str0ng-Pass-12'})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn('evil.example', r['Location'])

    def test_login_safe_next_allowed(self):
        r = self.client.post('/accounts/login/?next=/sales/pos/', {'username': 'cash', 'password': 'Str0ng-Pass-12'})
        self.assertEqual(r['Location'], '/sales/pos/')

    def test_logout_requires_post(self):
        self.client.login(username='cash', password='Str0ng-Pass-12')
        self.assertEqual(self.client.get('/accounts/logout/').status_code, 405)
        self.assertIn(self.client.post('/accounts/logout/').status_code, (302,))

    def test_weak_password_rejected_on_user_create(self):
        self.client.login(username='mgr', password='Str0ng-Pass-12')
        r = self.client.post('/accounts/users/add/', {'username': 'new1', 'password': '123', 'role': 'CASHIER'})
        self.assertFalse(User.objects.filter(username='new1').exists())

    def test_manager_cannot_create_or_promote_admin(self):
        self.client.login(username='mgr', password='Str0ng-Pass-12')
        self.client.post('/accounts/users/add/', {'username': 'sneaky', 'password': 'Str0ng-Pass-99', 'role': 'ADMIN'})
        self.assertFalse(User.objects.filter(username='sneaky').exists())

    def test_ip_lockout_across_usernames(self):
        for i in range(6):
            self.client.post('/accounts/login/', {'username': f'ghost{i}', 'password': 'x'})
        r = self.client.post('/accounts/login/', {'username': 'cash', 'password': 'Str0ng-Pass-12'})
        self.assertNotIn('_auth_user_id', self.client.session)

    # admin lock
    def test_admin_blocked_for_non_superuser(self):
        self.client.login(username='mgr', password='Str0ng-Pass-12')
        self.assertEqual(self.client.get('/' + settings.ADMIN_URL).status_code, 403)

    def test_admin_open_for_superuser(self):
        self.client.login(username='boss', password='Str0ng-Pass-12')
        self.assertEqual(self.client.get('/' + settings.ADMIN_URL).status_code, 200)

    def test_admin_login_throttled(self):
        url = '/' + settings.ADMIN_URL + 'login/'
        for _ in range(6):
            self.client.post(url, {'username': 'boss', 'password': 'bad'})
        self.assertEqual(self.client.post(url, {'username': 'boss', 'password': 'Str0ng-Pass-12'}).status_code, 403)

    # media
    def test_media_requires_login_and_role(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'expenses').mkdir()
            (Path(d) / 'expenses' / 'a.png').write_bytes(b'x')
            with override_settings(MEDIA_ROOT=d):
                self.assertEqual(Client().get('/media/expenses/a.png').status_code, 302)
                self.client.login(username='cash', password='Str0ng-Pass-12')
                self.assertEqual(self.client.get('/media/expenses/a.png').status_code, 404)
                self.client.login(username='acc', password='Str0ng-Pass-12')
                self.assertEqual(self.client.get('/media/expenses/a.png').status_code, 200)
                self.assertEqual(self.client.get('/media/../../etc/passwd').status_code, 404)

    # XSS
    def test_dashboard_json_is_script_safe(self):
        from apps.core.views import _js
        out = _js(['</script><script>alert(1)</script>'])
        self.assertNotIn('<', out)
        self.assertEqual(json.loads(out), ['</script><script>alert(1)</script>'])

    def test_template_autoescape(self):
        from django.template import Template, Context
        out = Template('{{ x }}').render(Context({'x': '<script>alert(1)</script>'}))
        self.assertNotIn('<script>', out)

    # rate limit
    def test_sale_api_rate_limited(self):
        self.client.login(username='cash', password='Str0ng-Pass-12')
        codes = [self.client.post('/sales/api/process-sale/', data=json.dumps({'items': []}),
                                  content_type='application/json').status_code for _ in range(125)]
        self.assertIn(429, codes)

    # csrf
    def test_csrf_enforced(self):
        c = Client(enforce_csrf_checks=True)
        c.login(username='cash', password='Str0ng-Pass-12')
        r = c.post('/sales/api/process-sale/', data=json.dumps({'items': []}), content_type='application/json')
        self.assertEqual(r.status_code, 403)

    # anonymous access
    def test_anonymous_redirected_everywhere(self):
        from django.urls import get_resolver, URLPattern, URLResolver
        urls = []

        def walk(patterns, prefix=''):
            for p in patterns:
                if isinstance(p, URLResolver):
                    walk(p.url_patterns, prefix + str(p.pattern))
                elif isinstance(p, URLPattern):
                    route = prefix + str(p.pattern)
                    if '<' not in route and '(' not in route:
                        urls.append('/' + route)
        walk(get_resolver().url_patterns)
        public = ('/accounts/login/', '/favicon.ico', '/accounts/logout/')
        checked = 0
        for url in urls:
            if url.startswith('/' + settings.ADMIN_URL) or url in public or url.startswith('/static'):
                continue
            r = Client().get(url)
            self.assertIn(r.status_code, (302, 401, 403, 405), url)
            if r.status_code == 302:
                self.assertIn('login', r['Location'], url)
            checked += 1
        self.assertGreater(checked, 20)
