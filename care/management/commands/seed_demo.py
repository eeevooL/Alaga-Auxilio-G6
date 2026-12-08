"""Create the demo test accounts and sample care data (safe to run more than once).

    python manage.py seed_demo
    python manage.py seed_demo --reset-passwords   # also reset the two demo passwords

Existing accounts and records are kept, never duplicated.
"""
from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from care.models import CareCircleMember, CareProfile, Medication, MedicationLog, MedicationSchedule

User = get_user_model()

# Emails are stored in lowercase because the login page lowercases what you type,
# so "Family@alaga.com" and "family@alaga.com" both log in to the same account.
DEMO_ACCOUNTS = [
    ('family@alaga.com', 'Famil1234', 'Demo Family Member', 'Remote Family'),
    ('caregiver@alaga.com', 'Caregiver1234', 'Demo Caregiver', 'Local Caregiver'),
]

# (name, dosage, [(dose time, reminder minutes), ...])
DEMO_MEDICATIONS = [
    ('Amlodipine', '5 mg', [(time(7, 0), 10)]),
    ('Metformin', '500 mg', [(time(8, 0), 15), (time(18, 0), 15)]),
    ('Vitamin D3', '1000 IU', [(time(12, 0), 0)]),
]


class Command(BaseCommand):
    help = 'Create demo accounts (one per role) and sample care data.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reset-passwords', action='store_true',
            help='Set the demo accounts back to their documented passwords.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        users = {}
        for email, password, name, role in DEMO_ACCOUNTS:
            user = User.objects.filter(email__iexact=email).first()
            if user is None:
                user = User.objects.create_user(email=email, full_name=name, role=role, password=password)
                self.stdout.write(f'Created account {email} ({role}).')
            else:
                if user.role != role:
                    self.stderr.write(f'{email} exists with role "{user.role}", expected "{role}". Left unchanged.')
                if options['reset_passwords']:
                    user.set_password(password)
                    user.save(update_fields=['password'])
                    self.stdout.write(f'Reset password for {email}.')
                else:
                    self.stdout.write(f'Account {email} already exists.')
            users[role] = user

        family, caregiver = users['Remote Family'], users['Local Caregiver']
        today = timezone.localdate()

        profile, created = CareProfile.objects.get_or_create(
            created_by=family, full_name='Lola Maria Santos',
            defaults={
                'birth_date': today.replace(year=today.year - 79, day=min(today.day, 28)),
                'blood_type': 'O+',
                'conditions': 'Hypertension, type 2 diabetes',
                'allergies': 'Penicillin',
                'insurance_info': 'PhilHealth (sample data)',
                'emergency_medical_notes': 'Takes blood pressure and diabetes medicine daily. Call family first.',
            },
        )
        self.stdout.write(f'{"Created" if created else "Found"} care profile {profile.full_name}.')

        for user in (family, caregiver):
            CareCircleMember.objects.get_or_create(care_profile=profile, user=user)

        schedules = []
        for name, dosage, doses in DEMO_MEDICATIONS:
            medication, _ = Medication.objects.get_or_create(
                care_profile=profile, medication_name=name, dosage=dosage,
                defaults={'start_date': today - timedelta(days=14)},
            )
            for dose_time, reminder in doses:
                schedule, _ = MedicationSchedule.objects.get_or_create(
                    medication=medication, dose_time=dose_time, defaults={'reminder_minutes': reminder},
                )
                schedules.append(schedule)

        # Five days of past history. Today is left empty so the caregiver can log doses live.
        logs_added = 0
        for day_offset in range(1, 6):
            day = today - timedelta(days=day_offset)
            for index, schedule in enumerate(schedules):
                missed = (day_offset + index) % 4 == 0
                _, was_created = MedicationLog.objects.get_or_create(
                    schedule=schedule, scheduled_date=day,
                    defaults={
                        'status': 'Missed' if missed else 'Given',
                        # Some missed doses are system-marked (no user), like the automatic check does.
                        'logged_by': None if missed and day_offset % 2 == 0 else caregiver,
                    },
                )
                logs_added += was_created
        self.stdout.write(f'Added {logs_added} past dose log(s).')
        self.stdout.write(self.style.SUCCESS('Demo data is ready.'))
