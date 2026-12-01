from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model

User = get_user_model()


class UserEditPermissionTests(TestCase):
    def setUp(self):
        self.manager = User.objects.create_user('mgr', password='x', role='MANAGER')
        self.cashier = User.objects.create_user('cash', password='x', role='CASHIER')
        self.other = User.objects.create_user('other', password='x', role='INVENTORY')
        self.super = User.objects.create_superuser('root', password='x')
        self.url = reverse('accounts:user_edit', args=[self.other.id])

    def test_cashier_cannot_open_edit(self):
        self.client.login(username='cash', password='x')
        r = self.client.get(self.url)
        self.assertRedirects(r, reverse('core:dashboard'), fetch_redirect_response=False)
        r = self.client.post(self.url, {'role': 'ADMIN', 'is_active': 'on'})
        self.assertRedirects(r, reverse('core:dashboard'), fetch_redirect_response=False)
        self.other.refresh_from_db()
        self.assertEqual(self.other.role, 'INVENTORY')

    def test_manager_can_change_role_and_deactivate(self):
        self.client.login(username='mgr', password='x')
        r = self.client.post(self.url, {
            'role': 'ACCOUNTANT', 'first_name': 'احمد', 'last_name': '',
            'phone': '0100', 'notes': '', 'password': '',
        })  # no is_active -> deactivate
        self.assertRedirects(r, reverse('accounts:users_list'), fetch_redirect_response=False)
        self.other.refresh_from_db()
        self.assertEqual(self.other.role, 'ACCOUNTANT')
        self.assertFalse(self.other.is_active)
        self.assertEqual(self.other.first_name, 'احمد')

    def test_manager_can_reset_password(self):
        self.client.login(username='mgr', password='x')
        self.client.post(self.url, {'role': 'INVENTORY', 'is_active': 'on', 'password': 'newpass123'})
        self.client.logout()
        self.assertTrue(self.client.login(username='other', password='newpass123'))

    def test_invalid_role_rejected(self):
        self.client.login(username='mgr', password='x')
        self.client.post(self.url, {'role': 'HACKER', 'is_active': 'on'})
        self.other.refresh_from_db()
        self.assertEqual(self.other.role, 'INVENTORY')

    def test_cannot_edit_own_role_or_deactivate_self(self):
        self.client.login(username='mgr', password='x')
        url = reverse('accounts:user_edit', args=[self.manager.id])
        self.client.post(url, {'role': 'CASHIER'})  # no is_active
        self.manager.refresh_from_db()
        self.assertEqual(self.manager.role, 'MANAGER')
        self.assertTrue(self.manager.is_active)

    def test_manager_cannot_edit_superuser(self):
        self.client.login(username='mgr', password='x')
        r = self.client.get(reverse('accounts:user_edit', args=[self.super.id]))
        self.assertRedirects(r, reverse('accounts:users_list'), fetch_redirect_response=False)

    def test_superuser_can_edit_superuser(self):
        self.client.login(username='root', password='x')
        r = self.client.get(reverse('accounts:user_edit', args=[self.super.id]))
        self.assertEqual(r.status_code, 200)

    def test_login_required(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 302)
        self.assertIn('login', r['Location'])
