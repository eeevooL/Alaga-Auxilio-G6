from django.core.management.base import BaseCommand

from care.services import mark_overdue_doses


class Command(BaseCommand):
    help = "BR-09: mark today's doses as Missed if they were not logged within 2 hours of the dose time."

    def handle(self, *args, **options):
        marked = mark_overdue_doses()
        self.stdout.write(self.style.SUCCESS(f'Marked {marked} dose(s) as Missed.'))
