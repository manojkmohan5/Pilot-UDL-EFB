"""Test runner: run the test suite with reading open by default.

Most tests exercise content (parsing, navigation, search, diffs) and call the
API without signing in. Access control has its own tests
(documents/test_access.py), which turn ``EFB_READING_REQUIRES_SIGN_IN`` back on
with ``override_settings``. The deployed default stays on (config/settings.py),
and config/tests.py checks that default.
"""

from django.test import override_settings
from django.test.runner import DiscoverRunner


class EfbTestRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._open_reading = override_settings(EFB_READING_REQUIRES_SIGN_IN=False)
        self._open_reading.enable()

    def teardown_test_environment(self, **kwargs):
        self._open_reading.disable()
        super().teardown_test_environment(**kwargs)
