from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()
FAMILY, CAREGIVER = 'Remote Family', 'Local Caregiver'


def make_user(email, role, password='pass12345'):
    return User.objects.create_user(email=email, full_name=email.split('@')[0].title(), role=role, password=password)


class RegistrationTests(TestCase):
    data = {'full_name': 'New Person', 'email': 'new@test.com', 'role': FAMILY,
            'password1': 'Str0ngPass!2026', 'password2': 'Str0ngPass!2026'}

    def test_valid_registration_creates_user_with_hashed_password(self):
        r = self.client.post(reverse('register'), self.data)
        self.assertRedirects(r, reverse('login'))
        user = User.objects.get(email='new@test.com')
        self.assertNotEqual(user.password, 'Str0ngPass!2026')
        self.assertTrue(user.check_password('Str0ngPass!2026'))

    def test_invalid_registrations_are_rejected(self):
        make_user('taken@test.com', FAMILY)
        for bad in [{'email': 'TAKEN@test.com'}, {'password1': '123', 'password2': '123'},
                    {'password2': 'different'}, {'role': 'Admin'}, {'full_name': ''}]:
            with self.subTest(bad=bad):
                r = self.client.post(reverse('register'), {**self.data, **bad})
                self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(email='new@test.com').exists())


class LoginLogoutTests(TestCase):
    def setUp(self):
        self.family = make_user('fam@test.com', FAMILY)
        self.caregiver = make_user('cg@test.com', CAREGIVER)

    def login(self, email='fam@test.com', password='pass12345', query=''):
        return self.client.post(reverse('login') + query, {'email': email, 'password': password})

    def test_valid_login_goes_to_the_role_dashboard(self):
        self.assertRedirects(self.login(), reverse('family_dashboard'))
        self.client.logout()
        self.assertRedirects(self.login('cg@test.com'), reverse('caregiver_dashboard'))

    def test_wrong_password_shows_error_and_does_not_log_in(self):
        r = self.login(password='wrong')
        self.assertContains(r, 'Invalid email or password')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_login_does_not_redirect_to_other_websites(self):  # ISS-03
        for evil in ['https://example.com', '//example.com', 'http://evil.test/x', 'javascript:alert(1)']:
            with self.subTest(next=evil):
                r = self.login(query=f'?next={evil}')
                self.assertEqual(r.status_code, 302)
                self.assertEqual(r.url, reverse('family_dashboard'))
                self.client.logout()

    def test_login_follows_safe_next_on_this_site(self):  # ISS-03
        r = self.login(query='?next=/profile/')
        self.assertRedirects(r, '/profile/', fetch_redirect_response=False)

    def test_logout_requires_post_and_ends_session(self):
        self.client.force_login(self.family)
        self.client.get(reverse('logout'))
        self.assertIn('_auth_user_id', self.client.session)  # GET does not log out
        self.client.post(reverse('logout'))
        self.assertNotIn('_auth_user_id', self.client.session)


class DashboardAndProfileTests(TestCase):
    def setUp(self):
        self.family = make_user('fam@test.com', FAMILY)
        self.caregiver = make_user('cg@test.com', CAREGIVER)

    def test_dashboards_require_login(self):
        for name in ['family_dashboard', 'caregiver_dashboard', 'profile', 'dashboard']:
            with self.subTest(name=name):
                r = self.client.get(reverse(name))
                self.assertEqual(r.status_code, 302)
                self.assertIn(reverse('login'), r.url)

    def test_each_role_is_blocked_from_the_other_dashboard(self):
        self.client.force_login(self.caregiver)
        self.assertRedirects(self.client.get(reverse('family_dashboard')), reverse('caregiver_dashboard'))
        self.client.force_login(self.family)
        self.assertRedirects(self.client.get(reverse('caregiver_dashboard')), reverse('family_dashboard'))

    def test_profile_update_valid_and_invalid(self):
        make_user('taken@test.com', CAREGIVER)
        self.client.force_login(self.family)
        r = self.client.post(reverse('profile'), {'full_name': 'Renamed Person', 'email': 'renamed@test.com'})
        self.assertRedirects(r, reverse('profile'))
        self.family.refresh_from_db()
        self.assertEqual((self.family.full_name, self.family.email), ('Renamed Person', 'renamed@test.com'))
        r = self.client.post(reverse('profile'), {'full_name': 'Renamed Person', 'email': 'taken@test.com'})
        self.assertEqual(r.status_code, 200)
        self.family.refresh_from_db()
        self.assertEqual(self.family.email, 'renamed@test.com')

    def test_role_cannot_be_changed_from_profile(self):
        self.client.force_login(self.family)
        self.client.post(reverse('profile'), {'full_name': 'Fam', 'email': 'fam@test.com', 'role': CAREGIVER})
        self.family.refresh_from_db()
        self.assertEqual(self.family.role, FAMILY)


class ErrorPageTests(TestCase):
    def test_unknown_url_shows_custom_404_page(self):
        r = self.client.get('/this/page/does/not/exist/')
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, 'Page not found', status_code=404)
        self.assertNotContains(r, 'Traceback', status_code=404)

    def test_server_error_shows_custom_500_page(self):
        user = make_user('fam@test.com', FAMILY)
        self.client.force_login(user)
        self.client.raise_request_exception = False
        with mock.patch('accounts.views._circle_profiles', side_effect=RuntimeError('boom')):
            r = self.client.get(reverse('family_dashboard'))
        self.assertEqual(r.status_code, 500)
        self.assertContains(r, 'Something went wrong', status_code=500)
        self.assertNotContains(r, 'boom', status_code=500)
        self.assertNotContains(r, 'Traceback', status_code=500)
