"""Run the admin portal processing cycle once, or every UDL_POLL_INTERVAL seconds."""

import json
import signal
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from udl_integration.client import UdlClient, UdlConfigurationError
from udl_integration.sync import run_cycle

MIN_INTERVAL = 30  # spec 6: poll no more often than every 30 seconds


class Command(BaseCommand):
    help = "Poll admin portal events and packages, install packages and acknowledge them."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Keep running until interrupted.")
        parser.add_argument("--interval", type=int, default=None, help="Seconds between cycles (minimum 30).")

    def handle(self, *args, loop=False, interval=None, **options):
        if not settings.UDL_INTEGRATION_ENABLED:
            raise CommandError("Set UDL_INTEGRATION_ENABLED=1 to use the admin portal integration.")
        try:
            client = UdlClient()
        except UdlConfigurationError as error:
            raise CommandError(str(error)) from None
        interval = max(MIN_INTERVAL, interval or settings.UDL_POLL_INTERVAL)
        stopping = {"now": False}

        def stop(*_):
            stopping["now"] = True

        if loop:
            signal.signal(signal.SIGINT, stop)
            signal.signal(signal.SIGTERM, stop)
        while True:
            report = run_cycle(client)
            self.stdout.write(json.dumps(report.as_dict(), default=str))
            if not loop:
                if report.errors:
                    self.stderr.write(f"{len(report.errors)} problem(s); see errors above.")
                return
            slept = 0
            while slept < interval and not stopping["now"]:
                time.sleep(1)
                slept += 1
            if stopping["now"]:
                self.stdout.write("Stopped.")
                return
