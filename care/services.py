from datetime import datetime, timedelta
from math import ceil

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import MedicationLog, MedicationSchedule

OVERDUE_HOURS = 2  # BR-09: a dose not logged within 2 hours becomes Missed


def active_schedules_for(day, profile=None):
    """Dose times that are due on `day` (active medication, inside its start and end dates)."""
    schedules = (
        MedicationSchedule.objects
        .filter(
            medication__is_active=True,
            medication__care_profile__is_active=True,
            medication__start_date__lte=day,
        )
        .filter(Q(medication__end_date__isnull=True) | Q(medication__end_date__gte=day))
        .select_related('medication')
    )
    if profile is not None:
        schedules = schedules.filter(medication__care_profile=profile)
    return schedules


def due_datetime(day, dose_time):
    return timezone.make_aware(datetime.combine(day, dose_time))


def mark_overdue_doses(profile=None, now=None):
    """BR-09 / ISS-02: mark today's unlogged doses as Missed once they are 2 hours late.

    Runs every time Today's Doses is opened, and can also be run from the command line.
    Returns how many doses were marked.
    """
    now = now or timezone.localtime()
    today = now.date()
    pending = active_schedules_for(today, profile).exclude(logs__scheduled_date=today)
    marked = 0
    with transaction.atomic():
        for schedule in pending:
            if now >= due_datetime(today, schedule.dose_time) + timedelta(hours=OVERDUE_HOURS):
                _, created = MedicationLog.objects.get_or_create(
                    schedule=schedule,
                    scheduled_date=today,
                    defaults={'status': MedicationLog.STATUS_MISSED, 'logged_by': None},
                )
                marked += int(created)
    return marked


def minutes_until_reminder_due(schedule, now=None):
    """ISS-01: minutes left before the dose if we are inside its reminder window, else None."""
    if schedule.reminder_minutes is None:
        return None
    now = now or timezone.localtime()
    seconds_left = (due_datetime(now.date(), schedule.dose_time) - now).total_seconds()
    if seconds_left < 0:
        return None
    minutes_left = ceil(seconds_left / 60)
    return minutes_left if minutes_left <= schedule.reminder_minutes else None
