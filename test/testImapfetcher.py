import unittest
from unittest.mock import Mock, patch

from mailindicator import AuthenticationError, ConfigurationError
from mailindicator.imapfetcher import IMAP4Error, ImapFetcher


class TestImapFetcher(unittest.TestCase):

    def testMissingConnectionParametersRaiseConfigurationError(self):
        with self.assertRaisesRegex(ConfigurationError, 'Missing required username'):
            ImapFetcher('TEST', host='imap.example.com', userpassword='secret')

    @patch('mailindicator.imapfetcher.IMAP4')
    def testLoginFailureRaisesAuthenticationError(self, imap_class):
        connection = Mock()
        connection.login.side_effect = IMAP4Error('authentication failed')
        imap_class.return_value = connection
        fetcher = ImapFetcher(
            'TEST',
            host='imap.example.com',
            username='user',
            userpassword='secret')

        with self.assertRaisesRegex(AuthenticationError, 'IMAP authentication failed'):
            fetcher.fetchmail()


if __name__ == '__main__':
    unittest.main()
