from io import BytesIO
import os
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from mailindicator import AuthenticationError
from mailindicator.gmailoauth2 import (
    RESOURCE_ENDPOINT,
    SCOPE,
    GMailOAuth2,
    load_refresh_token,
    save_refresh_token,
)
from mailindicator.gmailfeedfetcher import GMailFeedFetcher


class TestGmailOAuth2(unittest.TestCase):

    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='refresh')
    @patch('mailindicator.gmailoauth2.Client')
    def testReadFeedUsesGmailApiAndFollowsPages(self, client_class, _):
        client = client_class.return_value
        client.request.side_effect = [
            {'messages': [{'id': 'first'}], 'nextPageToken': 'next'},
            {'id': 'first', 'payload': {'headers': []}},
            {'messages': [{'id': 'second'}]},
            {'id': 'second', 'payload': {'headers': []}},
        ]

        messages = GMailOAuth2('user@example.com').read_feed()

        self.assertEqual(SCOPE, 'https://www.googleapis.com/auth/gmail.readonly')
        self.assertEqual(
            RESOURCE_ENDPOINT,
            'https://gmail.googleapis.com/gmail/v1/users/me')
        self.assertEqual([message['id'] for message in messages], ['first', 'second'])
        self.assertIn('q=is%3Aunread', client.request.call_args_list[0].args[0])
        self.assertIn('pageToken=next', client.request.call_args_list[2].args[0])
        self.assertEqual(client.request.call_count, 4)

    def testReadOnlyTokenSurvivesSavingAndReloading(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                save_refresh_token('user@example.com', 'test-token')
                self.assertEqual(load_refresh_token('user@example.com'), 'test-token')

    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='refresh')
    @patch('mailindicator.gmailoauth2.Client')
    def testGmailApiErrorIncludesGoogleMessage(self, client_class, _):
        client_class.return_value.request.side_effect = HTTPError(
            'https://gmail.googleapis.com/', 403, 'Forbidden', {},
            BytesIO(b'{"error":{"message":"Gmail API is disabled"}}'))

        with self.assertRaisesRegex(RuntimeError, '403: Gmail API is disabled'):
            GMailOAuth2('user@example.com').read_feed()

    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='refresh')
    @patch('mailindicator.gmailoauth2.Client')
    def testUnauthorizedGmailApiResponseRaisesAuthenticationError(
            self, client_class, _):
        client_class.return_value.request.side_effect = HTTPError(
            'https://gmail.googleapis.com/', 401, 'Unauthorized', {},
            BytesIO(b'{"error":{"message":"Invalid credentials"}}'))

        with self.assertRaisesRegex(AuthenticationError, '401: Invalid credentials'):
            GMailOAuth2('user@example.com').read_feed()

    @patch('mailindicator.gmailoauth2.webbrowser.open')
    @patch('mailindicator.gmailoauth2.Client')
    @patch('mailindicator.gmailoauth2.get_HTTPServer')
    def testNewAuthorizationReportsApiError(self, get_server, client_class, _):
        server = get_server.return_value
        server.server_port = 8088
        client = Mock()
        client.request.side_effect = HTTPError(
            'https://gmail.googleapis.com/', 403, 'Forbidden', {},
            BytesIO(b'{"error":{"message":"Gmail API is disabled"}}'))
        server.handle_request.side_effect = lambda: setattr(server, 'client', client)

        with self.assertRaisesRegex(RuntimeError, '403: Gmail API is disabled'):
            GMailOAuth2('user@example.com').request_new_token()
        server.server_close.assert_called_once()

    @patch('mailindicator.gmailfeedfetcher.GMailOAuth2')
    def testFetcherBuildsMailFromGmailApiHeaders(self, oauth_class):
        oauth_class.return_value.read_feed.return_value = [{
            'id': 'message-id',
            'payload': {
                'headers': [
                    {'name': 'From', 'value': 'Sender <sender@example.com>'},
                    {'name': 'Subject', 'value': '=?UTF-8?B?Q2Fmw6k=?='},
                    {'name': 'Date', 'value': 'Fri, 27 Nov 2026 12:00:00 +0100'},
                ],
            },
        }]

        mails = GMailFeedFetcher('GMAIL', mailbox='user@example.com').fetchmail()

        self.assertEqual(len(mails), 1)
        self.assertEqual(mails[0].id, 'message-id')
        self.assertEqual(mails[0].mfrom, 'Sender <sender@example.com>')
        self.assertEqual(mails[0].subject, 'Café')
        self.assertEqual(mails[0].date, 'Fri, 27 Nov 2026 12:00:00 +0100')


if __name__ == '__main__':
    unittest.main()
