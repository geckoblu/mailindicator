from mailindicator.mailboxmonitor import MailboxMonitor
import unittest
from unittest.mock import Mock, patch


class TestMailboxmonitor(unittest.TestCase):

    @patch('mailindicator.mailboxmonitor.network_available', return_value=True)
    def testRefreshReportsFetchedMails(self, _):
        status_icon = Mock()
        mails = [Mock()]
        fetchmail = Mock(return_value=mails)

        monitor = MailboxMonitor(status_icon, 'TEST', 30, fetchmail)
        monitor.refresh()

        fetchmail.assert_called_once_with()
        status_icon.set_mails.assert_called_once_with('TEST', mails)


if __name__ == "__main__":
    # import sys;sys.argv = ['', 'Test.testName']
    unittest.main()
