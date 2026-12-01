"""Run the admin portal processing cycle once, or every UDL_POLL_INTERVAL seconds.

Each cycle first asks the portal for a consumer key it holds for this app (udl_integration/handoff.py)
and then reads the key afresh, so a key sent from the portal's Distribution page is used at once. While
this app has no key, or the portal refuses it, the loop asks again every few seconds.
"""

import json
import signal
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from udl_integration import handoff
from udl_integration.client import UdlClient, UdlConfigurationError, UdlError
from udl_integration.sync import run_cycle

MIN_INTERVAL = 30  # spec 6: poll no more often than every 30 seconds
KEY_WAIT = 3  # seconds between asks for a key while this app has none, or the portal refused it


class Command(BaseCommand):
    help = "Collect the consumer key the portal sends, poll events and packages, install packages and acknowledge them."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Keep running until interrupted.")
        parser.add_argument("--interval", type=int, default=None, help="Seconds between cycles (minimum 30).")

    def handle(self, *args, loop=False, interval=None, **options):
        if not settings.UDL_INTEGRATION_ENABLED:
            raise CommandError("Set UDL_INTEGRATION_ENABLED=1 to use the admin portal integration.")
        interval = max(MIN_INTERVAL, interval or settings.UDL_POLL_INTERVAL)
        stopping = {"now": False}
        self._last = ""

        def stop(*_):
            stopping["now"] = True

        if loop:
            signal.signal(signal.SIGINT, stop)
            signal.signal(signal.SIGTERM, stop)
        while True:
            self._collect()
            try:
                client = UdlClient()  # afresh each cycle: a key collected just now is used at once
            except UdlConfigurationError as error:
                if not loop:
                    raise CommandError(str(error)) from None
                self._say(json.dumps({"waiting": str(error)}))
                wait = KEY_WAIT
            else:
                report = run_cycle(client)
                if report.skipped is None:
                    handoff.note(client.config.token, refused=report.refused)
                self.stdout.write(json.dumps(report.as_dict(), default=str))
                self._last = ""
                if not loop:
                    if report.errors:
                        self.stderr.write(f"{len(report.errors)} problem(s); see errors above.")
                    return
                wait = KEY_WAIT if report.refused else interval
            slept = 0
            while slept < wait and not stopping["now"]:
                time.sleep(1)
                slept += 1
            if stopping["now"]:
                self.stdout.write("Stopped.")
                return

    def _collect(self) -> None:
        try:
            row = handoff.collect()
        except UdlError as error:
            self._say(json.dumps({"keyCollection": str(error)}))
            return
        if row is not None:
            self.stdout.write(json.dumps({"collected": {"consumer": row.consumer, "fingerprint": row.fingerprint}}))

    def _say(self, line: str) -> None:
        """Write a waiting or problem line once, not every few seconds."""
        if line != self._last:
            self.stdout.write(line)
            self._last = line
