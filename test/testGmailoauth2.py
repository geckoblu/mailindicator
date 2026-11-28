import base64
from concurrent.futures import ThreadPoolExecutor
import configparser
import errno
import hashlib
from http.client import HTTPConnection
from io import BytesIO
import json
import os
from queue import Queue
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlparse

from google.auth.exceptions import TransportError
import requests

from mailindicator import AuthenticationError, GmailError
from mailindicator.gmailoauth2 import (
    RESOURCE_ENDPOINT,
    SCOPE,
    TOKEN_ENDPOINT,
    GMailOAuth2,
    _Handler,
    _OAuthHTTPServer,
    _get_unread_messages,
    get_HTTPServer,
    load_refresh_token,
    save_refresh_token,
)
from mailindicator.gmailfeedfetcher import GMailFeedFetcher


def response(status, data):
    result = requests.Response()
    result.status_code = status
    result.reason = 'Error'
    result._content = data if isinstance(data, bytes) else json.dumps(data).encode('utf-8')
    result.headers['Content-Type'] = 'application/json'
    result.url = TOKEN_ENDPOINT
    result.request = requests.Request('POST', TOKEN_ENDPOINT).prepare()
    return result


class TestGmailOAuth2(unittest.TestCase):

    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='refresh')
    @patch('requests.sessions.Session.request')
    @patch('mailindicator.gmailoauth2.requests.get')
    def testReadFeedUsesGmailApiAndFollowsPages(self, get, token_request, _):
        token_request.return_value = response(200, {
            'access_token': 'access', 'token_type': 'Bearer', 'expires_in': 3600})
        get.side_effect = [
            response(200, {'messages': [{'id': 'first'}], 'nextPageToken': 'next'}),
            response(200, {'id': 'first', 'payload': {'headers': []}}),
            response(200, {'messages': [{'id': 'second'}]}),
            response(200, {'id': 'second', 'payload': {'headers': []}}),
        ]

        messages = GMailOAuth2('user@example.com').read_feed()

        self.assertEqual(SCOPE, 'https://www.googleapis.com/auth/gmail.readonly')
        self.assertEqual(
            RESOURCE_ENDPOINT,
            'https://gmail.googleapis.com/gmail/v1/users/me')
        self.assertEqual([message['id'] for message in messages], ['first', 'second'])
        self.assertEqual(
            parse_qs(urlparse(get.call_args_list[0].args[0]).query)['q'],
            ['is:unread in:inbox'])
        self.assertIn('pageToken=next', get.call_args_list[2].args[0])
        self.assertEqual(get.call_count, 4)
        for call in get.call_args_list:
            self.assertEqual(call.kwargs['headers']['Authorization'], 'Bearer access')
        body = token_request.call_args.kwargs['data']
        if isinstance(body, bytes):
            body = body.decode('utf-8')
        self.assertEqual(parse_qs(body)['refresh_token'], ['refresh'])

    def testReadOnlyTokenSurvivesSavingAndReloading(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                save_refresh_token('user@example.com', 'test-token')
                self.assertEqual(load_refresh_token('user@example.com'), 'test-token')

    def testTokenIsPrivateDuringAndAfterWriteWithPermissiveUmask(self):
        script = """
import configparser
import os
import stat
from unittest.mock import patch
from mailindicator.gmailoauth2 import save_refresh_token

os.umask(0)
original = configparser.ConfigParser.write
def checked_write(config, stream, *args, **kwargs):
    assert stat.S_IMODE(os.fstat(stream.fileno()).st_mode) == 0o600
    return original(config, stream, *args, **kwargs)
with patch.object(configparser.ConfigParser, 'write', checked_write):
    save_refresh_token('user@example.com', 'test-token')
"""
        with tempfile.TemporaryDirectory() as state_dir:
            env = os.environ.copy()
            env['XDG_STATE_HOME'] = state_dir
            subprocess.run([sys.executable, '-c', script], env=env, check=True, timeout=10)
            directory = os.path.join(state_dir, 'mailindicator')
            self.assertEqual(stat.S_IMODE(os.stat(directory).st_mode), 0o700)
            self.assertEqual(
                stat.S_IMODE(os.stat(os.path.join(directory, 'refresh_token')).st_mode), 0o600)
            self.assertEqual(
                stat.S_IMODE(os.stat(os.path.join(directory, 'refresh_token.lock')).st_mode),
                0o600)

    def testExistingTokenPermissionsAreRepairedOnRead(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                save_refresh_token('user@example.com', 'test-token')
                directory = os.path.join(state_dir, 'mailindicator')
                tokenpath = os.path.join(directory, 'refresh_token')
                os.chmod(directory, 0o777)
                os.chmod(tokenpath, 0o644)

                self.assertEqual(load_refresh_token('user@example.com'), 'test-token')
                self.assertEqual(stat.S_IMODE(os.stat(directory).st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(os.stat(tokenpath).st_mode), 0o600)

    def testPermissionFailureIsReportedInsteadOfReauthorization(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                save_refresh_token('user@example.com', 'test-token')
                with patch('mailindicator.gmailoauth2.os.fchmod',
                           side_effect=PermissionError('cannot secure storage')):
                    with patch.object(GMailOAuth2, 'request_new_token') as request_new_token:
                        with self.assertRaisesRegex(PermissionError, 'cannot secure storage'):
                            GMailOAuth2('user@example.com').read_feed()
                        request_new_token.assert_not_called()

    def testSymlinkedTokenAndDirectoryAreRejected(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                target = os.path.join(state_dir, 'target')
                with open(target, 'w', encoding='utf-8') as file:
                    file.write('untouched')
                os.chmod(target, 0o644)
                directory = os.path.join(state_dir, 'mailindicator')
                os.mkdir(directory, 0o700)
                os.symlink(target, os.path.join(directory, 'refresh_token'))

                for operation in (lambda: load_refresh_token('user@example.com'),
                                  lambda: save_refresh_token('user@example.com', 'new-token')):
                    with self.assertRaises(OSError):
                        operation()
                with open(target, encoding='utf-8') as file:
                    self.assertEqual(file.read(), 'untouched')
                self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o644)

        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                target = os.path.join(state_dir, 'target')
                os.mkdir(target, 0o755)
                os.symlink(target, os.path.join(state_dir, 'mailindicator'))
                with self.assertRaises(OSError):
                    save_refresh_token('user@example.com', 'new-token')
                self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o755)
                self.assertEqual(os.listdir(target), [])

    def testHardLinksAndNonRegularFilesAreRejected(self):
        for name in ('refresh_token', 'refresh_token.lock'):
            for kind in ('hardlink', 'fifo'):
                with self.subTest(name=name, kind=kind), tempfile.TemporaryDirectory() as state_dir:
                    with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                        directory = os.path.join(state_dir, 'mailindicator')
                        os.mkdir(directory, 0o700)
                        path = os.path.join(directory, name)
                        target = os.path.join(state_dir, 'target')
                        if kind == 'hardlink':
                            with open(target, 'w', encoding='utf-8') as file:
                                file.write('untouched')
                            os.chmod(target, 0o644)
                            os.link(target, path)
                        else:
                            os.mkfifo(path, 0o600)
                        with self.assertRaises(PermissionError):
                            save_refresh_token('user@example.com', 'new-token')
                        if kind == 'hardlink':
                            with open(target, encoding='utf-8') as file:
                                self.assertEqual(file.read(), 'untouched')
                            self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o644)

    def testMalformedTokenFileIsReportedWithoutExposingContent(self):
        for contents in ('secret-without-a-section', '[other]\nvalue = secret', '[tokens]\ninvalid'):
            with self.subTest(contents=contents), tempfile.TemporaryDirectory() as state_dir:
                with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                    directory = os.path.join(state_dir, 'mailindicator')
                    os.mkdir(directory, 0o700)
                    tokenpath = os.path.join(directory, 'refresh_token')
                    with open(tokenpath, 'w', encoding='utf-8') as file:
                        file.write(contents)
                    with patch.object(GMailOAuth2, 'request_new_token') as request_new_token:
                        with self.assertRaises(GmailError) as error:
                            GMailOAuth2('user@example.com').read_feed()
                        self.assertNotIn('secret', str(error.exception))
                        request_new_token.assert_not_called()
                    with self.assertRaises(GmailError):
                        save_refresh_token('user@example.com', 'new-token')
                    with open(tokenpath, encoding='utf-8') as file:
                        self.assertEqual(file.read(), contents)

    def testSavingRemovesLegacyTokenAndPreservesOtherMailboxes(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                directory = os.path.join(state_dir, 'mailindicator')
                os.mkdir(directory, 0o700)
                tokenpath = os.path.join(directory, 'refresh_token')
                with open(tokenpath, 'w', encoding='utf-8') as file:
                    file.write('[tokens]\nuser@example.com = old-token\n'
                               'gmail_readonly_other@example.com = other-token\n')
                save_refresh_token('user@example.com', 'new%token')
                self.assertEqual(load_refresh_token('user@example.com'), 'new%token')
                self.assertEqual(load_refresh_token('other@example.com'), 'other-token')
                with open(tokenpath, encoding='utf-8') as file:
                    self.assertNotIn('old-token', file.read())

    def testFailedAtomicSavePreservesExistingToken(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                save_refresh_token('user@example.com', 'old-token')
                with patch('mailindicator.gmailoauth2.os.replace',
                           side_effect=OSError('replace failed')):
                    with self.assertRaisesRegex(OSError, 'replace failed'):
                        save_refresh_token('user@example.com', 'new-token')
                self.assertEqual(load_refresh_token('user@example.com'), 'old-token')
                self.assertEqual(
                    set(os.listdir(os.path.join(state_dir, 'mailindicator'))),
                    {'refresh_token', 'refresh_token.lock'})

    def testConcurrentSavesPreserveAllMailboxes(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                barrier = threading.Barrier(6)

                def save(index):
                    barrier.wait(timeout=5)
                    save_refresh_token(f'user{index}@example.com', f'token-{index}')

                with ThreadPoolExecutor(max_workers=6) as executor:
                    futures = [executor.submit(save, index) for index in range(6)]
                    for future in futures:
                        future.result(timeout=10)
                for index in range(6):
                    self.assertEqual(
                        load_refresh_token(f'user{index}@example.com'), f'token-{index}')

    def testTokenReadFailureDoesNotOverwriteExistingTokens(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                save_refresh_token('first@example.com', 'existing-token')
                with patch.object(configparser.ConfigParser, 'read_file',
                                  side_effect=PermissionError('read failed')):
                    with self.assertRaises(PermissionError):
                        save_refresh_token('second@example.com', 'new-token')
                self.assertEqual(load_refresh_token('first@example.com'), 'existing-token')

    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='refresh')
    @patch('requests.sessions.Session.request')
    @patch('mailindicator.gmailoauth2.requests.get')
    def testGmailApiErrorIncludesGoogleMessage(self, get, token_request, _):
        token_request.return_value = response(200, {
            'access_token': 'access', 'token_type': 'Bearer', 'expires_in': 3600})
        get.return_value = response(403, {'error': {'message': 'Gmail API is disabled'}})

        with self.assertRaisesRegex(RuntimeError, '403: Gmail API is disabled'):
            GMailOAuth2('user@example.com').read_feed()

    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='refresh')
    @patch('requests.sessions.Session.request')
    @patch('mailindicator.gmailoauth2.requests.get')
    def testUnauthorizedGmailApiResponseRaisesAuthenticationError(
            self, get, token_request, _):
        token_request.return_value = response(200, {
            'access_token': 'access', 'token_type': 'Bearer', 'expires_in': 3600})
        get.return_value = response(401, {'error': {'message': 'Invalid credentials'}})

        with self.assertRaisesRegex(AuthenticationError, '401: Invalid credentials'):
            GMailOAuth2('user@example.com').read_feed()

    @patch('mailindicator.gmailoauth2.GMailOAuth2.request_new_token')
    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='refresh')
    @patch('requests.sessions.Session.request')
    def testOnlyRevokedRefreshTokenStartsAuthorization(
            self, token_request, _, request_new_token):
        token_request.return_value = response(400, {'error': 'invalid_grant'})

        GMailOAuth2('user@example.com').read_feed()

        request_new_token.assert_called_once_with()

    @patch('mailindicator.gmailoauth2.GMailOAuth2.request_new_token')
    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='refresh')
    @patch('requests.sessions.Session.request')
    def testRefreshFailureDoesNotStartAuthorization(
            self, token_request, _, request_new_token):
        for status, body in (
                (503, b'{"error":"temporarily_unavailable"}'),
                (503, b'{"error":"invalid_grant"}'),
                (400, b'{"error":"invalid_client"}'),
                (400, b'not-json')):
            with self.subTest(status=status, response=body):
                token_request.return_value = response(status, body)
                with self.assertRaisesRegex(
                        GmailError, 'token refresh failed.*%s' % status):
                    GMailOAuth2('user@example.com').read_feed()
                request_new_token.assert_not_called()

    @patch('mailindicator.gmailoauth2.save_refresh_token')
    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='old-refresh')
    @patch('requests.sessions.Session.request')
    @patch('mailindicator.gmailoauth2.requests.get')
    def testRotatedRefreshTokenIsSaved(self, get, token_request, _, save_token):
        token_request.return_value = response(200, {
            'access_token': 'access', 'refresh_token': 'new-refresh',
            'token_type': 'Bearer', 'expires_in': 3600})
        get.return_value = response(200, {'messages': []})

        self.assertEqual(GMailOAuth2('user@example.com').read_feed(), [])
        save_token.assert_called_once_with('user@example.com', 'new-refresh')

    def testExistingStoredTokenWorksWithGoogleCredentials(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                save_refresh_token('user@example.com', 'stored-refresh')
                with patch('requests.sessions.Session.request', return_value=response(200, {
                        'access_token': 'access', 'token_type': 'Bearer', 'expires_in': 3600})):
                    with patch('mailindicator.gmailoauth2.requests.get',
                               return_value=response(200, {'messages': []})):
                        self.assertEqual(GMailOAuth2('user@example.com').read_feed(), [])
                self.assertEqual(load_refresh_token('user@example.com'), 'stored-refresh')

    @patch('mailindicator.gmailoauth2.GMailOAuth2.request_new_token')
    @patch('mailindicator.gmailoauth2.load_refresh_token', return_value='refresh')
    @patch('requests.sessions.Session.request')
    def testRefreshTransportFailureDoesNotStartAuthorization(
            self, token_request, _, request_new_token):
        token_request.side_effect = requests.exceptions.Timeout('token request timed out')
        with self.assertRaises(TransportError) as error:
            GMailOAuth2('user@example.com').read_feed()
        self.assertIn('timed out', str(error.exception))
        request_new_token.assert_not_called()

    @patch('mailindicator.gmailoauth2.webbrowser.open')
    @patch('mailindicator.gmailoauth2.requests.get')
    @patch('mailindicator.gmailoauth2.get_HTTPServer')
    def testNewAuthorizationReportsApiError(self, get_server, get, _):
        server = get_server.return_value
        server.server_port = 8088
        get.return_value = response(403, {'error': {'message': 'Gmail API is disabled'}})
        server.handle_request.side_effect = lambda: setattr(
            server, 'credentials', Mock(token='access'))

        with self.assertRaisesRegex(RuntimeError, '403: Gmail API is disabled'):
            GMailOAuth2('user@example.com').request_new_token()
        server.server_close.assert_called_once()

    @patch('mailindicator.gmailoauth2.webbrowser.open', return_value=False)
    @patch('mailindicator.gmailoauth2.get_HTTPServer')
    def testBrowserFailureClosesServer(self, get_server, _):
        with self.assertRaisesRegex(GmailError, 'Could not open browser'):
            GMailOAuth2('user@example.com').request_new_token()
        get_server.return_value.server_close.assert_called_once()

    @patch('mailindicator.gmailoauth2._OAuthHTTPServer')
    def testServerPortErrorsAreExplicit(self, server_class):
        server_class.side_effect = OSError(errno.EADDRINUSE, 'address in use')
        with self.assertRaisesRegex(GmailError, 'no available port'):
            get_HTTPServer()
        self.assertEqual(server_class.call_count, 100)
        server_class.assert_any_call(('127.0.0.1', 8088), _Handler)

        server_class.reset_mock()
        server_class.side_effect = OSError(errno.EACCES, 'permission denied')
        with self.assertRaisesRegex(GmailError, 'Could not start'):
            get_HTTPServer()
        self.assertEqual(server_class.call_count, 1)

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


class TestOAuthCallback(unittest.TestCase):
    def setUp(self):
        self.server = _OAuthHTTPServer(('127.0.0.1', 0), _Handler)
        self.addCleanup(self.server.server_close)
        self.auth_urls = Queue()
        self.patches = [
            patch('mailindicator.gmailoauth2.get_HTTPServer', return_value=self.server),
            patch('mailindicator.gmailoauth2.AUTHORIZATION_TIMEOUT', 2),
            patch('mailindicator.gmailoauth2.webbrowser.open',
                  side_effect=lambda url, **kwargs: self.auth_urls.put(url) or True),
            patch('mailindicator.gmailoauth2._get_unread_messages', return_value=[]),
            patch('mailindicator.gmailoauth2.save_refresh_token'),
        ]
        for patcher in self.patches:
            mock = patcher.start()
            if patcher is self.patches[-1]:
                self.save_token = mock
            self.addCleanup(patcher.stop)

    def request(self, path):
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        try:
            connection.request('GET', path)
            response = connection.getresponse()
            response.read()
            return response.status
        finally:
            connection.close()

    def start_authorization(self, executor):
        future = executor.submit(GMailOAuth2('user@example.com').request_new_token)
        auth_url = self.auth_urls.get(timeout=2)
        query = parse_qs(urlparse(auth_url).query)
        state = query['state'][0]
        self.assertEqual(query['scope'], [SCOPE])
        self.assertEqual(query['access_type'], ['offline'])
        self.assertEqual(query['prompt'], ['consent'])
        self.assertEqual(query['login_hint'], ['user@example.com'])
        self.assertEqual(query['redirect_uri'], [
            f'http://localhost:{self.server.server_port}/login/google'])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertEqual(len(query['code_challenge']), 1)
        self.auth_challenge = query['code_challenge'][0]
        self.assertRegex(self.auth_challenge, r'^[A-Za-z0-9_-]{43}$')
        return future, state

    def test_invalid_requests_do_not_complete_authorization(self):
        token = response(200, {
            'access_token': 'access', 'refresh_token': 'refresh',
            'token_type': 'Bearer', 'expires_in': 3600})
        with patch('requests.sessions.Session.request', return_value=token) as request_token:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future, state = self.start_authorization(executor)
                self.assertEqual(self.request('/favicon.ico'), 404)
                self.assertEqual(self.request('/login/google?code=bad'), 400)
                self.assertEqual(self.request('/login/google?' + urlencode({
                    'state': 'wrong', 'code': 'bad'})), 400)
                self.assertEqual(self.request('/login/google?' + urlencode({
                    'state': 'wrong', 'error': 'access_denied'})), 400)
                self.assertEqual(self.request('/login/google?' + urlencode({
                    'state': 'é', 'code': 'bad'})), 400)
                self.assertEqual(self.request('/login/google?' + urlencode([
                    ('state', state), ('state', state), ('code', 'bad')])), 400)
                self.assertEqual(self.request('/login/google?' + urlencode({
                    'state': state})), 400)
                request_token.assert_not_called()
                self.assertEqual(self.request('/login/google?' + urlencode({
                    'state': state, 'code': 'good'})), 200)
                self.assertEqual(future.result(timeout=2), [])
                self.assertEqual(request_token.call_count, 1)
                body = request_token.call_args.kwargs['data']
                self.assertEqual(body['code'], 'good')
                self.assertEqual(body['grant_type'], 'authorization_code')
                self.assertEqual(
                    body['redirect_uri'],
                    f'http://localhost:{self.server.server_port}/login/google')
                verifier = body['code_verifier']
                self.assertRegex(verifier, r'^[A-Za-z0-9._~-]{43,128}$')
                challenge = base64.urlsafe_b64encode(
                    hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
                self.assertEqual(challenge, self.auth_challenge)
                self.save_token.assert_called_once_with('user@example.com', 'refresh')

    def test_each_authorization_uses_a_new_pkce_verifier(self):
        token = response(200, {
            'access_token': 'access', 'refresh_token': 'refresh',
            'token_type': 'Bearer', 'expires_in': 3600})
        with patch('requests.sessions.Session.request', return_value=token):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future, state = self.start_authorization(executor)
                first_verifier = self.server.flow.code_verifier
                first_challenge = self.auth_challenge
                self.assertEqual(self.request('/login/google?' + urlencode({
                    'state': state, 'code': 'good'})), 200)
                self.assertEqual(future.result(timeout=2), [])

                self.server = _OAuthHTTPServer(('127.0.0.1', 0), _Handler)
                self.addCleanup(self.server.server_close)
                with patch('mailindicator.gmailoauth2.get_HTTPServer', return_value=self.server):
                    future, state = self.start_authorization(executor)
                    self.assertNotEqual(self.server.flow.code_verifier, first_verifier)
                    self.assertNotEqual(self.auth_challenge, first_challenge)
                    self.assertEqual(self.request('/login/google?' + urlencode({
                        'state': state, 'code': 'good'})), 200)
                    self.assertEqual(future.result(timeout=2), [])

    def test_callback_logs_do_not_include_code_or_state(self):
        token = response(200, {
            'access_token': 'sensitive-access', 'refresh_token': 'sensitive-refresh',
            'token_type': 'Bearer', 'expires_in': 3600})
        with patch('requests.sessions.Session.request', return_value=token):
            with self.assertLogs(level='DEBUG') as logs:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    future, state = self.start_authorization(executor)
                    verifier = self.server.flow.code_verifier
                    self.assertEqual(self.request('/login/google?' + urlencode({
                        'state': state, 'code': 'sensitive-code'})), 200)
                    self.assertEqual(future.result(timeout=2), [])
            output = '\n'.join(logs.output)
            self.assertNotIn(state, output)
            self.assertNotIn('sensitive-code', output)
            self.assertNotIn(verifier, output)
            self.assertNotIn('sensitive-access', output)
            self.assertNotIn('sensitive-refresh', output)

    def test_authorization_saves_token_and_fetches_messages(self):
        token = response(200, {
            'access_token': 'access', 'refresh_token': 'refresh',
            'token_type': 'Bearer', 'expires_in': 3600, 'scope': SCOPE})
        details = {'id': 'first', 'payload': {'headers': []}}
        with tempfile.TemporaryDirectory() as state_dir:
            with patch.dict(os.environ, {'XDG_STATE_HOME': state_dir}):
                with patch('requests.sessions.Session.request', return_value=token):
                    with patch('mailindicator.gmailoauth2.requests.get', side_effect=[
                            response(200, {'messages': [{'id': 'first'}]}),
                            response(200, details)]) as get:
                        with patch('mailindicator.gmailoauth2._get_unread_messages',
                                   side_effect=_get_unread_messages):
                            with patch('mailindicator.gmailoauth2.save_refresh_token',
                                       side_effect=save_refresh_token):
                                with ThreadPoolExecutor(max_workers=1) as executor:
                                    future, state = self.start_authorization(executor)
                                    self.assertEqual(self.request(
                                        '/login/google?' + urlencode({
                                            'state': state, 'code': 'good'})), 200)
                                    self.assertEqual(future.result(timeout=2), [details])
                        self.assertEqual(get.call_count, 2)
                self.assertEqual(load_refresh_token('user@example.com'), 'refresh')

    def test_valid_denial_is_reported(self):
        with ThreadPoolExecutor(max_workers=1) as executor:
            future, state = self.start_authorization(executor)
            self.assertEqual(self.request('/login/google?' + urlencode({
                'state': state, 'error': 'access_denied'})), 400)
            with self.assertRaisesRegex(GmailError, 'Google denied authorization'):
                future.result(timeout=2)

    def test_token_exchange_failure_is_reported(self):
        with patch('requests.sessions.Session.request',
                   return_value=response(400, {'error': 'invalid_grant'})):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future, state = self.start_authorization(executor)
                self.assertEqual(self.request('/login/google?' + urlencode({
                    'state': state, 'code': 'good'})), 500)
                with self.assertRaisesRegex(GmailError, 'invalid_grant'):
                    future.result(timeout=2)

    def test_missing_refresh_token_is_not_saved(self):
        token = response(200, {'access_token': 'access', 'token_type': 'Bearer'})
        with patch('requests.sessions.Session.request', return_value=token):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future, state = self.start_authorization(executor)
                self.assertEqual(self.request('/login/google?' + urlencode({
                    'state': state, 'code': 'good'})), 500)
                with self.assertRaisesRegex(GmailError, 'required tokens'):
                    future.result(timeout=2)
                self.save_token.assert_not_called()

    def test_unexpected_exchange_error_is_logged_and_reported(self):
        with patch('requests.sessions.Session.request', side_effect=TypeError('bad response')):
            with self.assertLogs('mailindicator.gmailoauth2', level='ERROR') as logs:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    future, state = self.start_authorization(executor)
                    self.assertEqual(self.request('/login/google?' + urlencode({
                        'state': state, 'code': 'good'})), 500)
                    with self.assertRaisesRegex(GmailError, 'Unexpected error'):
                        future.result(timeout=2)
            self.assertIn('TypeError: bad response', '\n'.join(logs.output))

    def test_authorization_times_out_without_callback(self):
        with patch('mailindicator.gmailoauth2.AUTHORIZATION_TIMEOUT', 0.1):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future, _ = self.start_authorization(executor)
                with self.assertRaisesRegex(GmailError, 'timed out'):
                    future.result(timeout=2)

    def test_incomplete_request_cannot_block_authorization_indefinitely(self):
        with patch('mailindicator.gmailoauth2.AUTHORIZATION_TIMEOUT', 0.2):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future, _ = self.start_authorization(executor)
                with socket.create_connection(
                        ('127.0.0.1', self.server.server_port), timeout=1) as connection:
                    connection.sendall(b'GET /')
                    with self.assertRaisesRegex(GmailError, 'timed out'):
                        future.result(timeout=2)

    def test_slow_request_cannot_extend_callback_deadline(self):
        stopped = threading.Event()
        with patch('mailindicator.gmailoauth2.AUTHORIZATION_TIMEOUT', 0.2):
            with ThreadPoolExecutor(max_workers=2) as executor:
                future, _ = self.start_authorization(executor)
                with socket.create_connection(
                        ('127.0.0.1', self.server.server_port), timeout=1) as connection:
                    connection.sendall(b'GET /')

                    def send_slowly():
                        while not stopped.wait(0.02):
                            try:
                                connection.sendall(b'a')
                            except OSError:
                                return

                    sender = executor.submit(send_slowly)
                    try:
                        with self.assertRaisesRegex(GmailError, 'timed out'):
                            future.result(timeout=1)
                    finally:
                        stopped.set()
                        sender.result(timeout=1)


if __name__ == '__main__':
    unittest.main()
