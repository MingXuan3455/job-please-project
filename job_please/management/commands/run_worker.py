import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from job_please.worker import claim, process


class Command(BaseCommand):
    help = "Process Job Please search and ranking requests."

    def handle(self, *args, **options):
        self.stdout.write("Job Please worker started.")
        while True:
            close_old_connections()
            run = claim()
            if run is None:
                time.sleep(1)
            else:
                process(run)
