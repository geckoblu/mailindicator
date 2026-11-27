import os
import unittest

from mailindicator.gmailfeedfetcher import GMailFeedFetcher


@unittest.skipUnless(
    os.environ.get('MAILINDICATOR_INTEGRATION') == '1'
    and os.environ.get('MAILINDICATOR_GMAIL_MAILBOX'),
    'Set MAILINDICATOR_INTEGRATION=1 and MAILINDICATOR_GMAIL_MAILBOX '
    'to run Gmail integration tests')
class TestGmailFetcherIntegration(unittest.TestCase):

    def test_fetchmail(self):
        fetcher = GMailFeedFetcher(
            'GMAIL', mailbox=os.environ['MAILINDICATOR_GMAIL_MAILBOX'])
        self.assertIsInstance(fetcher.fetchmail(), list)
