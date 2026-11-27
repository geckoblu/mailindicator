import os
import shutil
import socketserver
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, call, patch

from mailindicator import AuthenticationError, ConfigurationError
from mailindicator.imapfetcher import IMAP4Abort, IMAP4Error, ImapFetcher


class TestImapFetcher(unittest.TestCase):

    def setUp(self):
        self.fetcher = ImapFetcher(
            'TEST', host='imap.example.com', username='user', userpassword='secret')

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
        connection.logout.assert_called_once_with()

    def testPortFromConfigurationIsConvertedAndValidated(self):
        for value in ('993', 993):
            with self.subTest(port=value):
                fetcher = ImapFetcher(
                    'TEST', host='imap.example.com', username='user',
                    userpassword='secret', port=value)
                self.assertEqual(fetcher.port, 993)
        for value in ('bad', 0, 65536):
            with self.subTest(port=value):
                with self.assertRaisesRegex(ConfigurationError, 'Invalid IMAP port'):
                    ImapFetcher('TEST', host='imap.example.com', username='user',
                                userpassword='secret', port=value)

    @patch('mailindicator.imapfetcher.IMAP4_SSL')
    def testDecodedFoldedHeadersAndMissingFields(self, imap_class):
        connection = imap_class.return_value
        connection.select.return_value = ('OK', [b'2'])
        connection.uid.side_effect = [
            ('OK', [b'1 2']),
            ('OK', [(b'1 (BODY[HEADER] {150}',
                     b'From: =?UTF-8?B?Sm9zw6k=?= <user@example.com>\r\n'
                     b'Subject: =?UTF-8?B?Q2Fmw6k=?=\r\n'
                     b' =?UTF-8?Q?_ma=C3=B1ana?=\r\n'
                     b'Date: Fri, 27 Nov 2026 12:00:00 +0100\r\n\r\n'), b')']),
            ('OK', [(b'2 (BODY[HEADER] {20}', b'Subject: Bad \xff raw\r\n\r\n'), b')']),
        ]
        fetcher = ImapFetcher(
            'TEST', host='imap.example.com', username='user',
            userpassword='secret', security='SSL/TLS', port='993')

        mails = fetcher.fetchmail()

        imap_class.assert_called_once()
        self.assertEqual(imap_class.call_args.args, ('imap.example.com', 993))
        context = imap_class.call_args.kwargs['ssl_context']
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        connection.select.assert_called_once_with(readonly=True)
        self.assertEqual([mail.id for mail in mails], [b'1', b'2'])
        self.assertEqual(mails[0].mfrom, 'José <user@example.com>')
        self.assertEqual(mails[0].subject, 'Café mañana')
        self.assertEqual(mails[0].date, 'Fri, 27 Nov 2026 12:00:00 +0100')
        self.assertEqual(mails[1].subject, 'Bad \ufffd raw')
        self.assertEqual(mails[1].mfrom, '')
        self.assertEqual(mails[1].date, '')
        connection.logout.assert_called_once_with()

    @patch('mailindicator.imapfetcher.IMAP4')
    def testStarttlsFailureClosesConnection(self, imap_class):
        connection = imap_class.return_value
        connection.starttls.side_effect = IMAP4Error('TLS failed')
        fetcher = ImapFetcher(
            'TEST', host='imap.example.com', username='user',
            userpassword='secret', security='STARTTLS')
        with self.assertRaisesRegex(IMAP4Error, 'TLS failed'):
            fetcher.fetchmail()
        connection.login.assert_not_called()
        connection.logout.assert_called_once_with()

    @patch('mailindicator.imapfetcher.IMAP4')
    def testStarttlsVerifiesCertificatesAndHostnamesBeforeLogin(self, imap_class):
        connection = imap_class.return_value
        connection.select.return_value = ('OK', [b'0'])
        connection.uid.return_value = ('OK', [b''])
        fetcher = ImapFetcher(
            'TEST', host='imap.example.com', username='user',
            userpassword='secret', security='STARTTLS')

        self.assertEqual(fetcher.fetchmail(), [])

        context = connection.starttls.call_args.kwargs['ssl_context']
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertLess(
            connection.mock_calls.index(call.starttls(ssl_context=context)),
            connection.mock_calls.index(call.login('user', 'secret')))

    @patch('mailindicator.imapfetcher.IMAP4')
    def testStarttlsCertificateFailureDoesNotAuthenticate(self, imap_class):
        connection = imap_class.return_value
        connection.starttls.side_effect = ssl.SSLCertVerificationError('untrusted certificate')
        fetcher = ImapFetcher(
            'TEST', host='imap.example.com', username='user',
            userpassword='secret', security='STARTTLS')

        with self.assertRaises(ssl.SSLCertVerificationError):
            fetcher.fetchmail()
        connection.login.assert_not_called()
        connection.logout.assert_called_once_with()

    @patch('mailindicator.imapfetcher.IMAP4')
    @patch('mailindicator.imapfetcher.IMAP4_SSL')
    def testSslCertificateFailureDoesNotFallBackToPlaintext(self, imap_ssl, imap):
        imap_ssl.side_effect = ssl.SSLCertVerificationError('untrusted certificate')
        fetcher = ImapFetcher(
            'TEST', host='imap.example.com', username='user',
            userpassword='secret', security='SSL/TLS')

        with self.assertRaises(ssl.SSLCertVerificationError):
            fetcher.fetchmail()
        imap.assert_not_called()

    @patch('mailindicator.imapfetcher.IMAP4')
    def testConnectionAbortDuringLoginIsNotMisreportedAsBadCredentials(self, imap_class):
        connection = imap_class.return_value
        connection.login.side_effect = IMAP4Abort('connection lost')
        with self.assertRaisesRegex(IMAP4Abort, 'connection lost'):
            self.fetcher.fetchmail()
        connection.logout.assert_called_once_with()

    @patch('mailindicator.imapfetcher.IMAP4')
    def testFailedImapResponsesAreNotReportedAsEmptyMailboxes(self, imap_class):
        cases = [
            (('NO', [b'denied']), [], 'selection failed'),
            (('OK', [b'1']), [('NO', [None])], 'search failed'),
            (('OK', [b'1']), [('OK', [None])], 'search failed'),
            (('OK', [b'1']), [('OK', [b'1']), ('NO', [None])], 'header fetch failed'),
            (('OK', [b'1']), [('OK', [b'1']), ('OK', [None])], 'did not return message headers'),
        ]
        for select_result, uid_results, message in cases:
            with self.subTest(message=message):
                connection = Mock()
                connection.select.return_value = select_result
                connection.uid.side_effect = uid_results
                imap_class.return_value = connection
                with self.assertRaisesRegex(IMAP4Error, message):
                    self.fetcher.fetchmail()
                connection.logout.assert_called_once_with()

    @patch('mailindicator.imapfetcher.IMAP4')
    def testLogoutFailureClosesSocketAndPreservesFetchError(self, imap_class):
        connection = imap_class.return_value
        connection.select.side_effect = OSError('fetch error')
        connection.logout.side_effect = IMAP4Error('logout error')

        with self.assertLogs('mailindicator.imapfetcher', level='WARNING'):
            with self.assertRaisesRegex(OSError, 'fetch error'):
                self.fetcher.fetchmail()
        connection.shutdown.assert_called_once_with()

    @patch('mailindicator.imapfetcher.IMAP4')
    def testLogoutFailureAfterSuccessfulFetchIsReported(self, imap_class):
        connection = imap_class.return_value
        connection.select.return_value = ('OK', [b'0'])
        connection.uid.return_value = ('OK', [b''])
        connection.logout.side_effect = IMAP4Error('logout error')

        with self.assertRaisesRegex(IMAP4Error, 'logout error'):
            self.fetcher.fetchmail()
        connection.shutdown.assert_called_once_with()

    def testRealImapProtocolFetchesHeadersAndLogsOut(self):
        headers = (
            b'From: =?UTF-8?B?Sm9zw6k=?= <user@example.com>\r\n'
            b'Subject: Test message\r\n\r\n')
        commands = []

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.connection.settimeout(2)
                self.wfile.write(b'* OK Test IMAP server\r\n')
                while True:
                    line = self.rfile.readline()
                    if not line:
                        return
                    tag, command = line.strip().split(b' ', 1)
                    commands.append(command)
                    if command == b'CAPABILITY':
                        response = b'* CAPABILITY IMAP4rev1\r\n' + tag + b' OK capability\r\n'
                    elif command.startswith(b'LOGIN '):
                        response = tag + b' OK logged in\r\n'
                    elif command.startswith(b'EXAMINE '):
                        response = b'* 1 EXISTS\r\n' + tag + b' OK selected\r\n'
                    elif command == b'UID SEARCH UNSEEN':
                        response = b'* SEARCH 42\r\n' + tag + b' OK search\r\n'
                    elif command.startswith(b'UID FETCH 42 '):
                        response = (
                            b'* 1 FETCH (BODY[HEADER] {' + str(len(headers)).encode('ascii') +
                            b'}\r\n' + headers + b')\r\n' + tag + b' OK fetch\r\n')
                    elif command == b'LOGOUT':
                        self.wfile.write(b'* BYE closing\r\n' + tag + b' OK logout\r\n')
                        return
                    else:
                        response = tag + b' BAD unsupported\r\n'
                    self.wfile.write(response)

        with socketserver.TCPServer(('127.0.0.1', 0), Handler) as server:
            server.timeout = 2
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            try:
                fetcher = ImapFetcher(
                    'TEST', host='127.0.0.1', port=server.server_address[1],
                    username='user', userpassword='secret')
                mails = fetcher.fetchmail()
            finally:
                thread.join(timeout=3)
            self.assertFalse(thread.is_alive())

        self.assertEqual(len(mails), 1)
        self.assertEqual(mails[0].id, b'42')
        self.assertEqual(mails[0].mfrom, 'José <user@example.com>')
        self.assertEqual(mails[0].subject, 'Test message')
        self.assertEqual(mails[0].date, '')
        self.assertEqual(commands[-1], b'LOGOUT')

    @unittest.skipUnless(shutil.which('openssl'), 'openssl is required for local TLS tests')
    def testTlsRejectsUntrustedCertificatesAndWrongHostnames(self):
        with tempfile.TemporaryDirectory() as tempdir:
            certificate = os.path.join(tempdir, 'cert.pem')
            private_key = os.path.join(tempdir, 'key.pem')
            subprocess.run([
                'openssl', 'req', '-x509', '-newkey', 'ec',
                '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes',
                '-keyout', private_key, '-out', certificate, '-days', '1',
                '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
            ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server_context.load_cert_chain(certificate, private_key)

            class Handler(socketserver.BaseRequestHandler):
                def handle(self):
                    connection = self.request
                    connection.settimeout(3)
                    reader = None
                    try:
                        if self.server.security == 'SSL/TLS':
                            connection = server_context.wrap_socket(connection, server_side=True)
                        connection.sendall(b'* OK Test IMAP server\r\n')
                        reader = connection.makefile('rb')
                        while True:
                            line = reader.readline()
                            if not line:
                                return
                            tag, command = line.strip().split(b' ', 1)
                            self.server.commands.append(command)
                            if command == b'CAPABILITY':
                                response = (b'* CAPABILITY IMAP4rev1 STARTTLS\r\n' +
                                            tag + b' OK capability\r\n')
                            elif command == b'STARTTLS':
                                connection.sendall(tag + b' OK begin TLS\r\n')
                                reader.close()
                                reader = None
                                connection = server_context.wrap_socket(
                                    connection, server_side=True)
                                reader = connection.makefile('rb')
                                continue
                            elif command.startswith(b'LOGIN '):
                                response = tag + b' OK logged in\r\n'
                            elif command.startswith(b'EXAMINE '):
                                response = b'* 0 EXISTS\r\n' + tag + b' OK selected\r\n'
                            elif command == b'UID SEARCH UNSEEN':
                                response = b'* SEARCH\r\n' + tag + b' OK search\r\n'
                            elif command == b'LOGOUT':
                                connection.sendall(b'* BYE closing\r\n' + tag + b' OK logout\r\n')
                                return
                            else:
                                response = tag + b' BAD unsupported\r\n'
                            connection.sendall(response)
                    except (ssl.SSLError, ConnectionError):
                        pass
                    finally:
                        if reader:
                            reader.close()
                        connection.close()

            for security in ('SSL/TLS', 'STARTTLS'):
                for host, trusted, succeeds in (
                        ('localhost', True, True),
                        ('localhost', False, False),
                        ('127.0.0.1', True, False)):
                    with self.subTest(security=security, host=host, trusted=trusted):
                        with socketserver.TCPServer(('127.0.0.1', 0), Handler) as server:
                            server.security = security
                            server.commands = []
                            server.timeout = 3
                            thread = threading.Thread(target=server.handle_request, daemon=True)
                            thread.start()
                            cert_file = certificate if trusted else os.path.join(tempdir, 'missing')
                            with patch.dict(os.environ, {
                                    'SSL_CERT_FILE': cert_file, 'SSL_CERT_DIR': tempdir}):
                                with patch('mailindicator.imapfetcher.logger.warning'):
                                    fetcher = ImapFetcher(
                                        'TEST', host=host, port=server.server_address[1],
                                        username='user', userpassword='secret', security=security)
                                    try:
                                        if succeeds:
                                            self.assertEqual(fetcher.fetchmail(), [])
                                        else:
                                            with self.assertRaises(ssl.SSLCertVerificationError):
                                                fetcher.fetchmail()
                                    finally:
                                        thread.join(timeout=4)
                            self.assertFalse(thread.is_alive())
                            login_sent = any(cmd.startswith(b'LOGIN ') for cmd in server.commands)
                            self.assertEqual(login_sent, succeeds)


if __name__ == '__main__':
    unittest.main()
