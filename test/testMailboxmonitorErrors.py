from contextlib import redirect_stderr
from io import StringIO
import unittest
from unittest.mock import Mock, patch

from mailindicator import AuthenticationError
from mailindicator.mailboxmonitor import MailboxMonitor


class TestMailboxMonitorErrors(unittest.TestCase):

    @patch('mailindicator.mailboxmonitor.network_available', return_value=True)
    def test_errors_are_printed_and_shown_in_icon(self, _):
        cases = [
            (RuntimeError('Gmail API HTTP 403: API disabled'),
             'Exception Gmail API HTTP 403: API disabled'),
            (AuthenticationError(), 'Login failed, wrong user or password.'),
        ]
        for exception, message in cases:
            with self.subTest(message=message):
                icon = Mock()
                monitor = MailboxMonitor(icon, 'GMAIL', 60, Mock(side_effect=exception))
                stderr = StringIO()
                with redirect_stderr(stderr):
                    monitor.refresh()
                self.assertIn('MailboxMonitor GMAIL: ' + message, stderr.getvalue())
                icon.set_error.assert_called_once_with('GMAIL', message)


if __name__ == '__main__':
    unittest.main()
