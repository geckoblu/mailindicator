import unittest
from unittest.mock import Mock, patch

from mailindicator import AuthenticationError
from mailindicator.mailboxmonitor import MailboxMonitor


class TestMailboxMonitorErrors(unittest.TestCase):

    @patch('mailindicator.mailboxmonitor.network_available', return_value=True)
    def test_errors_are_logged_and_shown_in_icon(self, _):
        cases = [
            (RuntimeError('Gmail API HTTP 403: API disabled'),
             'Exception Gmail API HTTP 403: API disabled'),
            (AuthenticationError(), 'Login failed, wrong user or password.'),
        ]
        for exception, message in cases:
            with self.subTest(message=message):
                icon = Mock()
                monitor = MailboxMonitor(icon, 'GMAIL', 60, Mock(side_effect=exception))
                with patch('mailindicator.mailboxmonitor.GLib.idle_add') as idle_add:
                    with self.assertLogs(
                            'mailindicator.mailboxmonitor', level='ERROR') as logs:
                        monitor._update()
                    icon.set_error.assert_not_called()
                    callback, *args = idle_add.call_args.args
                    self.assertFalse(callback(*args))
                self.assertIn(
                    'MailboxMonitor GMAIL: ' + message,
                    '\n'.join(logs.output))
                icon.set_error.assert_called_once_with('GMAIL', message)


if __name__ == '__main__':
    unittest.main()
