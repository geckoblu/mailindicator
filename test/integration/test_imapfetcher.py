import os
import unittest

from mailindicator.imapfetcher import ImapFetcher


_REQUIRED_ENV = (
    'MAILINDICATOR_IMAP_HOST',
    'MAILINDICATOR_IMAP_USERNAME',
    'MAILINDICATOR_IMAP_PASSWORD',
)


@unittest.skipUnless(
    os.environ.get('MAILINDICATOR_INTEGRATION') == '1'
    and all(os.environ.get(name) for name in _REQUIRED_ENV),
    'Set MAILINDICATOR_INTEGRATION=1 and IMAP connection variables '
    'to run IMAP integration tests')
class TestImapFetcherIntegration(unittest.TestCase):

    def test_fetchmail(self):
        kwargs = {
            'host': os.environ['MAILINDICATOR_IMAP_HOST'],
            'username': os.environ['MAILINDICATOR_IMAP_USERNAME'],
            'userpassword': os.environ['MAILINDICATOR_IMAP_PASSWORD'],
            'security': os.environ.get('MAILINDICATOR_IMAP_SECURITY', 'SSL/TLS'),
        }
        port = os.environ.get('MAILINDICATOR_IMAP_PORT')
        if port:
            kwargs['port'] = int(port)

        fetcher = ImapFetcher('IMAP integration test', **kwargs)
        self.assertIsInstance(fetcher.fetchmail(), list)
