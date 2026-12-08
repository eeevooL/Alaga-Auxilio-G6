from datetime import date, datetime, time, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import CareCircleMember, CareProfile, Medication, MedicationLog, MedicationSchedule

User = get_user_model()
FAMILY, CAREGIVER = 'Remote Family', 'Local Caregiver'


def make_user(email, role, name=None):
    return User.objects.create_user(
        email=email, full_name=name or email.split('@')[0], role=role, password='pass12345'
    )


class CareTestBase(TestCase):
    def setUp(self):
        self.family = make_user('family@test.com', FAMILY)
        self.other_family = make_user('other@test.com', FAMILY)
        self.caregiver = make_user('cg@test.com', CAREGIVER)
        self.outsider = make_user('out@test.com', CAREGIVER)
        self.profile = CareProfile.objects.create(
            created_by=self.family, full_name='Maria Santos', birth_date=date(1945, 5, 1))
        CareCircleMember.objects.create(care_profile=self.profile, user=self.family)
        CareCircleMember.objects.create(care_profile=self.profile, user=self.caregiver)
        self.today = timezone.localdate()
        self.med = Medication.objects.create(
            care_profile=self.profile, medication_name='Metformin', dosage='500 mg',
            start_date=self.today - timedelta(days=3))
        self.sched = MedicationSchedule.objects.create(medication=self.med, dose_time=time(8, 0))

    def login(self, user):
        self.client.force_login(user)

    def add_log(self, status='Given', day=None, by=None):
        return MedicationLog.objects.create(
            schedule=self.sched, scheduled_date=day or self.today, status=status,
            logged_by=by if by is not None else self.caregiver)


# ---------------------------------------------------------------------------
# Login required, role checks, and blocked access to other people's records
# ---------------------------------------------------------------------------

class LoginRequiredTests(CareTestBase):
    def protected_urls(self):
        p, m, s = self.profile.pk, self.med.pk, self.sched.pk
        return [
            reverse('care_profile_list'), reverse('care_profile_create'),
            reverse('care_profile_detail', args=[p]), reverse('care_profile_update', args=[p]),
            reverse('medication_list', args=[p]), reverse('medication_create', args=[p]),
            reverse('medication_detail', args=[m]), reverse('medication_update', args=[m]),
            reverse('medication_delete', args=[m]), reverse('schedule_delete', args=[s]),
            reverse('dose_today', args=[p]),
        ]

    def test_every_page_redirects_anonymous_users_to_login(self):
        for url in self.protected_urls():
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 302)
                self.assertIn(reverse('login'), r.url)

    def test_every_change_action_rejects_anonymous_posts(self):
        posts = [
            (reverse('care_member_add', args=[self.profile.pk]), {'email': 'out@test.com'}),
            (reverse('schedule_add', args=[self.med.pk]), {'dose_time': '12:00'}),
            (reverse('schedule_update', args=[self.sched.pk]), {'reminder_minutes': '5'}),
            (reverse('dose_log_create', args=[self.sched.pk]), {'status': 'Given'}),
            (reverse('medication_delete', args=[self.med.pk]), {}),
        ]
        for url, data in posts:
            with self.subTest(url=url):
                r = self.client.post(url, data)
                self.assertEqual(r.status_code, 302)
                self.assertIn(reverse('login'), r.url)
        self.assertEqual(MedicationLog.objects.count(), 0)
        self.assertTrue(Medication.objects.filter(pk=self.med.pk).exists())


class AccessControlTests(CareTestBase):
    def test_non_member_gets_404_on_profile_medication_and_doses(self):
        self.login(self.outsider)
        for url in [
            reverse('care_profile_detail', args=[self.profile.pk]),
            reverse('medication_list', args=[self.profile.pk]),
            reverse('dose_today', args=[self.profile.pk]),
            reverse('medication_detail', args=[self.med.pk]),
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_other_family_cannot_view_edit_or_delete_my_records(self):
        self.login(self.other_family)
        self.assertEqual(self.client.get(reverse('medication_detail', args=[self.med.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('medication_update', args=[self.med.pk]), {
            'medication_name': 'Hacked', 'dosage': '1', 'start_date': str(self.today)}).status_code, 404)
        self.assertEqual(self.client.post(reverse('medication_delete', args=[self.med.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('schedule_add', args=[self.med.pk]), {'dose_time': '09:00'}).status_code, 404)
        self.assertEqual(self.client.get(reverse('care_profile_update', args=[self.profile.pk])).status_code, 404)
        self.med.refresh_from_db()
        self.assertEqual(self.med.medication_name, 'Metformin')

    def test_removed_member_loses_access(self):
        CareCircleMember.objects.filter(user=self.caregiver).update(status='Removed')
        self.login(self.caregiver)
        self.assertEqual(self.client.get(reverse('care_profile_detail', args=[self.profile.pk])).status_code, 404)

    def test_profile_list_only_shows_my_circle(self):
        self.login(self.outsider)
        self.assertNotContains(self.client.get(reverse('care_profile_list')), 'Maria Santos')
        self.login(self.caregiver)
        self.assertContains(self.client.get(reverse('care_profile_list')), 'Maria Santos')

    def test_caregiver_cannot_manage_medications_by_url(self):
        self.login(self.caregiver)
        r = self.client.post(reverse('medication_create', args=[self.profile.pk]), {
            'medication_name': 'Sneaky', 'dosage': '1', 'start_date': str(self.today)})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Medication.objects.filter(medication_name='Sneaky').exists())
        self.client.post(reverse('schedule_add', args=[self.med.pk]), {'dose_time': '12:00'})
        self.assertEqual(self.med.schedules.count(), 1)
        self.client.post(reverse('schedule_update', args=[self.sched.pk]), {'reminder_minutes': '30'})
        self.sched.refresh_from_db()
        self.assertIsNone(self.sched.reminder_minutes)
        self.client.post(reverse('medication_update', args=[self.med.pk]), {
            'medication_name': 'Changed', 'dosage': '1', 'start_date': str(self.today)})
        self.med.refresh_from_db()
        self.assertEqual(self.med.medication_name, 'Metformin')
        self.client.post(reverse('medication_delete', args=[self.med.pk]))
        self.assertTrue(Medication.objects.filter(pk=self.med.pk).exists())

    def test_caregiver_does_not_see_manage_buttons(self):
        self.login(self.caregiver)
        self.assertNotContains(self.client.get(reverse('medication_list', args=[self.profile.pk])), 'Add Medication')
        self.assertNotContains(self.client.get(reverse('care_profile_list')), 'Add Medication')
        self.assertNotContains(self.client.get(reverse('care_profile_detail', args=[self.profile.pk])), 'Add Medication')

    def test_family_cannot_log_doses(self):  # BR-06
        self.login(self.family)
        self.client.post(reverse('dose_log_create', args=[self.sched.pk]), {'status': 'Given'})
        self.assertEqual(MedicationLog.objects.count(), 0)

    def test_non_creator_cannot_edit_profile_or_circle(self):
        CareCircleMember.objects.create(care_profile=self.profile, user=self.other_family)
        self.login(self.other_family)
        self.assertEqual(self.client.get(reverse('care_profile_update', args=[self.profile.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('care_member_add', args=[self.profile.pk]), {'email': 'out@test.com'}).status_code, 404)

    def test_outsider_caregiver_cannot_log_or_change_logs(self):
        log = self.add_log('Missed')
        self.login(self.outsider)
        self.assertEqual(self.client.post(reverse('dose_log_create', args=[self.sched.pk]), {'status': 'Given'}).status_code, 404)
        self.assertEqual(self.client.post(reverse('dose_log_update', args=[log.pk]), {'status': 'Given'}).status_code, 404)
        log.refresh_from_db()
        self.assertEqual(log.status, 'Missed')

    def test_invalid_ids_return_404_not_a_crash(self):
        self.login(self.family)
        for url in ['/care/profiles/99999/', '/care/medications/99999/', '/care/medications/99999/edit/',
                    '/care/schedules/99999/delete/', '/care/profiles/abc/']:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)


class CsrfAndMethodTests(CareTestBase):
    def test_post_without_csrf_token_is_rejected(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.caregiver)
        r = client.post(reverse('dose_log_create', args=[self.sched.pk]), {'status': 'Given'})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(MedicationLog.objects.count(), 0)

    def test_change_urls_do_not_accept_get(self):
        self.login(self.family)
        self.assertEqual(self.client.get(reverse('schedule_add', args=[self.med.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse('schedule_update', args=[self.sched.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse('care_member_add', args=[self.profile.pk])).status_code, 405)
        self.login(self.caregiver)
        self.assertEqual(self.client.get(reverse('dose_log_create', args=[self.sched.pk])).status_code, 405)


# ---------------------------------------------------------------------------
# Care profile and care circle
# ---------------------------------------------------------------------------

class CareCircleTests(CareTestBase):
    def create(self, **overrides):
        data = {'full_name': 'Jose Reyes', 'birth_date': '1940-01-02', 'blood_type': 'O+'}
        data.update(overrides)
        return self.client.post(reverse('care_profile_create'), data)

    def test_valid_profile_is_saved_and_creator_joins_circle(self):
        self.login(self.family)
        r = self.create()
        p = CareProfile.objects.get(full_name='Jose Reyes')
        self.assertRedirects(r, reverse('care_profile_detail', args=[p.pk]))  # redirect after POST
        self.assertTrue(CareCircleMember.objects.filter(care_profile=p, user=self.family, status='Active').exists())

    def test_invalid_profiles_are_not_saved(self):
        self.login(self.family)
        future = (self.today + timedelta(days=5)).isoformat()
        for bad in [{'birth_date': future}, {'birth_date': '1700-01-01'}, {'full_name': 'J'},
                    {'full_name': 'Maria Santos'}, {'conditions': 'x' * 1001}, {'blood_type': 'Z+'}]:
            with self.subTest(bad=bad):
                r = self.create(**bad)
                self.assertEqual(r.status_code, 200)
        self.assertFalse(CareProfile.objects.filter(full_name='Jose Reyes').exists())
        self.assertEqual(CareProfile.objects.count(), 1)

    def test_caregiver_cannot_create_profile(self):
        self.login(self.caregiver)
        self.create()
        self.assertFalse(CareProfile.objects.filter(full_name='Jose Reyes').exists())

    def test_add_member_reactivates_removed_member_without_duplicates(self):
        self.login(self.family)
        self.client.post(reverse('care_member_add', args=[self.profile.pk]), {'email': 'OUT@test.com'})
        m = CareCircleMember.objects.get(care_profile=self.profile, user=self.outsider)
        self.assertEqual(m.status, 'Active')
        self.client.post(reverse('care_member_remove', args=[self.profile.pk, m.pk]))
        m.refresh_from_db()
        self.assertEqual(m.status, 'Removed')
        self.client.post(reverse('care_member_add', args=[self.profile.pk]), {'email': 'out@test.com'})
        self.assertEqual(CareCircleMember.objects.filter(care_profile=self.profile, user=self.outsider).count(), 1)

    def test_add_unknown_or_duplicate_member_shows_error(self):
        self.login(self.family)
        r = self.client.post(reverse('care_member_add', args=[self.profile.pk]), {'email': 'nobody@test.com'})
        self.assertContains(r, 'No Alaga account')
        r = self.client.post(reverse('care_member_add', args=[self.profile.pk]), {'email': 'cg@test.com'})
        self.assertContains(r, 'already in this care circle')
        r = self.client.post(reverse('care_member_add', args=[self.profile.pk]), {'email': 'not-an-email'})
        self.assertEqual(r.status_code, 200)

    def test_remove_member_asks_for_confirmation_first(self):
        self.login(self.family)
        m = CareCircleMember.objects.get(care_profile=self.profile, user=self.caregiver)
        r = self.client.get(reverse('care_member_remove', args=[self.profile.pk, m.pk]))
        self.assertContains(r, 'Remove from care circle')
        m.refresh_from_db()
        self.assertEqual(m.status, 'Active')  # GET never changes data

    def test_creator_cannot_be_removed(self):
        self.login(self.family)
        m = CareCircleMember.objects.get(care_profile=self.profile, user=self.family)
        self.client.post(reverse('care_member_remove', args=[self.profile.pk, m.pk]))
        m.refresh_from_db()
        self.assertEqual(m.status, 'Active')

    def test_database_blocks_duplicate_membership(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CareCircleMember.objects.create(care_profile=self.profile, user=self.caregiver)


# ---------------------------------------------------------------------------
# Medications and dose times
# ---------------------------------------------------------------------------

class MedicationTests(CareTestBase):
    def add_med(self, **overrides):
        data = {'medication_name': 'Losartan', 'dosage': '50 mg', 'start_date': str(self.today)}
        data.update(overrides)
        return self.client.post(reverse('medication_create', args=[self.profile.pk]), data)

    def test_family_creates_medication_then_dose_time(self):
        self.login(self.family)
        r = self.add_med()
        med = Medication.objects.get(medication_name='Losartan')
        self.assertRedirects(r, reverse('medication_detail', args=[med.pk]))
        r = self.client.post(reverse('schedule_add', args=[med.pk]), {'dose_time': '20:00', 'reminder_minutes': '30'})
        self.assertRedirects(r, reverse('medication_detail', args=[med.pk]))
        self.assertEqual(med.schedules.get().reminder_minutes, 30)

    def test_invalid_medications_are_rejected(self):
        self.login(self.family)
        yesterday = str(self.today - timedelta(days=1))
        for bad in [
            {'end_date': str(self.today - timedelta(days=5)), 'start_date': str(self.today)},   # BR-10
            {'end_date': yesterday},                                                           # already finished
            {'start_date': str(self.today + timedelta(days=500))},                              # too far ahead
            {'medication_name': ' '}, {'dosage': ''}, {'medication_name': 'metformin', 'dosage': '500 MG'},  # duplicate
        ]:
            with self.subTest(bad=bad):
                self.assertEqual(self.add_med(**bad).status_code, 200)
        self.assertEqual(Medication.objects.count(), 1)

    def test_reminder_must_be_0_to_120(self):  # BR-11
        self.login(self.family)
        for bad in ['121', '-5', 'abc']:
            self.client.post(reverse('schedule_add', args=[self.med.pk]), {'dose_time': '12:00', 'reminder_minutes': bad})
        self.assertEqual(self.med.schedules.count(), 1)
        self.client.post(reverse('schedule_update', args=[self.sched.pk]), {'reminder_minutes': '-5'})
        self.sched.refresh_from_db()
        self.assertIsNone(self.sched.reminder_minutes)
        self.client.post(reverse('schedule_update', args=[self.sched.pk]), {'reminder_minutes': '0'})
        self.sched.refresh_from_db()
        self.assertEqual(self.sched.reminder_minutes, 0)

    def test_duplicate_dose_time_is_rejected(self):
        self.login(self.family)
        r = self.client.post(reverse('schedule_add', args=[self.med.pk]), {'dose_time': '08:00'})
        self.assertContains(r, 'already has a dose at that time')
        self.assertEqual(self.med.schedules.count(), 1)

    def test_delete_asks_for_confirmation_and_get_does_not_delete(self):
        self.login(self.family)
        r = self.client.get(reverse('medication_delete', args=[self.med.pk]))
        self.assertContains(r, 'Delete medication')
        self.assertTrue(Medication.objects.filter(pk=self.med.pk).exists())

    def test_confirmed_delete_removes_medication_without_logs(self):
        self.login(self.family)
        r = self.client.post(reverse('medication_delete', args=[self.med.pk]))
        self.assertRedirects(r, reverse('medication_list', args=[self.profile.pk]))
        self.assertFalse(Medication.objects.filter(pk=self.med.pk).exists())

    def test_delete_with_logs_sets_inactive_and_keeps_history(self):  # BR-10
        self.add_log()
        self.login(self.family)
        self.client.post(reverse('medication_delete', args=[self.med.pk]))
        self.med.refresh_from_db()
        self.assertFalse(self.med.is_active)
        self.assertEqual(MedicationLog.objects.count(), 1)

    def test_dose_time_with_logs_cannot_be_removed(self):
        self.add_log()
        self.login(self.family)
        self.assertContains(self.client.get(reverse('schedule_delete', args=[self.sched.pk])), 'cannot be removed')
        self.client.post(reverse('schedule_delete', args=[self.sched.pk]))
        self.assertTrue(MedicationSchedule.objects.filter(pk=self.sched.pk).exists())

    def test_database_constraints(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Medication.objects.create(care_profile=self.profile, medication_name='Bad', dosage='1',
                                      start_date=self.today, end_date=self.today - timedelta(days=1))
        with self.assertRaises(IntegrityError), transaction.atomic():
            MedicationSchedule.objects.create(medication=self.med, dose_time=time(8, 0))
        with self.assertRaises(IntegrityError), transaction.atomic():
            MedicationSchedule.objects.create(medication=self.med, dose_time=time(9, 0), reminder_minutes=500)


# ---------------------------------------------------------------------------
# Dose logging
# ---------------------------------------------------------------------------

class DoseLogTests(CareTestBase):
    def setUp(self):
        super().setUp()
        # Late dose time so the automatic Missed marking never fires during these
        # tests, whatever time of day they run.
        self.sched.dose_time = time(23, 59)
        self.sched.save()

    def log(self, status='Given', day=None, sched=None):
        data = {'status': status}
        if day is not None:
            data['scheduled_date'] = str(day)
        return self.client.post(reverse('dose_log_create', args=[(sched or self.sched).pk]), data, follow=True)

    def test_caregiver_logs_dose_and_is_redirected(self):
        self.login(self.caregiver)
        r = self.client.post(reverse('dose_log_create', args=[self.sched.pk]), {'status': 'Given', 'scheduled_date': str(self.today)})
        self.assertRedirects(r, reverse('dose_today', args=[self.profile.pk]))
        log = MedicationLog.objects.get()
        self.assertEqual((log.status, log.logged_by), ('Given', self.caregiver))

    def test_invalid_logs_are_rejected(self):
        self.login(self.caregiver)
        self.log('Given', self.today + timedelta(days=1))           # BR-08
        self.log('Maybe', self.today)                                # not Given/Missed
        self.log('Given', self.med.start_date - timedelta(days=1))   # before start
        self.log('Given', 'not-a-date')
        self.assertEqual(MedicationLog.objects.count(), 0)

    def test_one_log_per_dose_per_date(self):  # BR-07
        self.login(self.caregiver)
        self.log('Given', self.today)
        r = self.log('Missed', self.today)
        self.assertContains(r, 'already has a log')
        self.assertEqual(MedicationLog.objects.count(), 1)

    def test_inactive_medication_cannot_be_logged(self):
        self.med.is_active = False
        self.med.save()
        self.login(self.caregiver)
        self.log('Given', self.today)
        self.assertEqual(MedicationLog.objects.count(), 0)

    def test_only_todays_log_can_be_changed(self):
        today_log = self.add_log('Missed', by=self.caregiver)
        old = MedicationLog.objects.create(schedule=self.sched, scheduled_date=self.today - timedelta(days=1), status='Missed')
        self.login(self.caregiver)
        self.client.post(reverse('dose_log_update', args=[today_log.pk]), {'status': 'Given'})
        self.client.post(reverse('dose_log_update', args=[old.pk]), {'status': 'Given'})
        self.client.post(reverse('dose_log_update', args=[today_log.pk]), {'status': 'Bogus'})
        today_log.refresh_from_db(); old.refresh_from_db()
        self.assertEqual(today_log.status, 'Given')
        self.assertEqual(old.status, 'Missed')

    def test_family_sees_history_and_missed_warning_but_no_log_buttons(self):
        self.add_log('Missed')
        self.login(self.family)
        r = self.client.get(reverse('dose_today', args=[self.profile.pk]))
        self.assertContains(r, 'needs attention')
        self.assertContains(r, 'Metformin')
        self.assertNotContains(r, 'name="status" value="Given"')


# ---------------------------------------------------------------------------
# PD2 outstanding issues ISS-01 (reminders) and ISS-02 (missed doses)
# ---------------------------------------------------------------------------

class ReminderAndMissedDoseTests(CareTestBase):
    def at(self, hour, minute=0):
        return timezone.make_aware(datetime.combine(self.today, time(hour, minute)))

    def test_reminder_window_logic(self):  # ISS-01
        self.sched.reminder_minutes = 15
        self.sched.save()
        self.assertEqual(services.minutes_until_reminder_due(self.sched, now=self.at(7, 50)), 10)
        self.assertEqual(services.minutes_until_reminder_due(self.sched, now=self.at(7, 45)), 15)
        self.assertEqual(services.minutes_until_reminder_due(self.sched, now=self.at(8, 0)), 0)
        self.assertIsNone(services.minutes_until_reminder_due(self.sched, now=self.at(7, 30)))
        self.assertIsNone(services.minutes_until_reminder_due(self.sched, now=self.at(8, 5)))
        self.sched.reminder_minutes = None
        self.assertIsNone(services.minutes_until_reminder_due(self.sched, now=self.at(7, 55)))

    def _fixed_now(self, now):
        real = timezone.localtime
        return mock.patch('django.utils.timezone.localtime',
                          side_effect=lambda value=None, tz=None: now if value is None else real(value, tz))

    def test_reminder_banner_shows_on_todays_doses(self):  # ISS-01
        self.sched.reminder_minutes = 15
        self.sched.save()
        self.login(self.caregiver)
        with self._fixed_now(self.at(7, 50)):
            r = self.client.get(reverse('dose_today', args=[self.profile.pk]))
        self.assertContains(r, 'Reminder: Metformin')
        self.assertContains(r, 'due in 10 minutes')
        with self._fixed_now(self.at(7, 0)):
            r = self.client.get(reverse('dose_today', args=[self.profile.pk]))
        self.assertNotContains(r, 'Reminder: Metformin')

    def test_overdue_doses_are_marked_missed(self):  # ISS-02
        self.assertEqual(services.mark_overdue_doses(now=self.at(9, 59)), 0)
        self.assertEqual(services.mark_overdue_doses(now=self.at(10, 0)), 1)
        log = MedicationLog.objects.get()
        self.assertEqual((log.status, log.logged_by), ('Missed', None))
        self.assertEqual(services.mark_overdue_doses(now=self.at(11, 0)), 0)  # never twice

    def test_opening_todays_doses_marks_overdue_doses_without_any_command(self):  # ISS-02
        self.login(self.caregiver)
        with self._fixed_now(self.at(11, 30)):
            r = self.client.get(reverse('dose_today', args=[self.profile.pk]))
        self.assertContains(r, 'System (auto)')
        self.assertEqual(MedicationLog.objects.get().status, 'Missed')

    def test_a_logged_dose_is_not_overwritten_by_auto_missed(self):
        self.add_log('Given')
        services.mark_overdue_doses(now=self.at(23, 0))
        self.assertEqual(MedicationLog.objects.get().status, 'Given')

    def test_management_command_still_works(self):
        with self._fixed_now(self.at(15, 0)):
            call_command('mark_missed_doses')
        self.assertEqual(MedicationLog.objects.get().status, 'Missed')


# ---------------------------------------------------------------------------
# Demo data for the deployed site
# ---------------------------------------------------------------------------

class SeedDemoTests(TestCase):
    def test_seed_creates_one_account_per_role_and_sample_care_data(self):
        call_command('seed_demo')
        family = User.objects.get(email__iexact='family@alaga.com')
        caregiver = User.objects.get(email__iexact='caregiver@alaga.com')
        self.assertEqual((family.role, caregiver.role), (FAMILY, CAREGIVER))
        self.assertTrue(family.check_password('Famil1234'))
        self.assertTrue(caregiver.check_password('Caregiver1234'))
        profile = CareProfile.objects.get(full_name='Lola Maria Santos')
        self.assertEqual(profile.members.filter(status='Active').count(), 2)
        self.assertEqual(Medication.objects.filter(care_profile=profile).count(), 3)
        self.assertEqual(MedicationSchedule.objects.count(), 4)
        self.assertEqual(MedicationLog.objects.count(), 20)

    def test_seed_can_be_run_twice_without_duplicates_or_password_changes(self):
        call_command('seed_demo')
        user = User.objects.get(email__iexact='family@alaga.com')
        user.set_password('MyOwnPassword9')
        user.save()
        call_command('seed_demo')
        self.assertEqual(User.objects.count(), 2)
        self.assertEqual(CareProfile.objects.count(), 1)
        self.assertEqual(MedicationLog.objects.count(), 20)
        user.refresh_from_db()
        self.assertTrue(user.check_password('MyOwnPassword9'))
        call_command('seed_demo', '--reset-passwords')
        user.refresh_from_db()
        self.assertTrue(user.check_password('Famil1234'))

    def test_demo_accounts_can_log_in_with_the_documented_details(self):
        call_command('seed_demo')
        for typed, dashboard in [('Family@alaga.com', 'family_dashboard'), ('Caregiver@alaga.com', 'caregiver_dashboard')]:
            password = 'Famil1234' if typed.startswith('Family') else 'Caregiver1234'
            r = self.client.post(reverse('login'), {'email': typed, 'password': password})
            self.assertRedirects(r, reverse(dashboard))
        profile = CareProfile.objects.get()
        r = self.client.get(reverse('dose_today', args=[profile.pk]))
        self.assertContains(r, 'Metformin')
