import configparser
import errno
from http.server import HTTPServer, BaseHTTPRequestHandler
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.error import HTTPError
import webbrowser

from mailindicator.sanction import Client, transport_headers
from mailindicator import AuthenticationError, GmailError

CLIENT_ID = '389343542305-2o2lhumlbomc29l6u5iucp9aoeue8pmi.apps.googleusercontent.com'
CLIENT_SECRET = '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'
TOKEN_ENDPOINT = 'https://accounts.google.com/o/oauth2/token'
AUTH_ENDPOINT = 'https://accounts.google.com/o/oauth2/auth'
RESOURCE_ENDPOINT = 'https://gmail.googleapis.com/gmail/v1/users/me'
SCOPE = 'https://www.googleapis.com/auth/gmail.readonly'
TOKEN_KEY_PREFIX = 'gmail_readonly_'
REDIRECT_URI = 'http://localhost:%s/login/google'

HTTP_SERVER_START_PORT = 8088
AUTHORIZATION_TIMEOUT = 300
ENCODING_UTF8 = 'utf-8'

logger = logging.getLogger(__name__)


def _gmail_request(client, path):
    try:
        return client.request(path)
    except HTTPError as err:
        try:
            response = json.loads(err.read().decode(ENCODING_UTF8))
            message = response['error']['message']
        except (ValueError, KeyError, TypeError):
            message = err.reason
        error_type = AuthenticationError if err.code == 401 else GmailError
        raise error_type('Gmail API HTTP %s: %s' % (err.code, message)) from err


def _get_unread_messages(client):
    messages = []
    page_token = None

    while True:
        params = {'q': 'is:unread', 'maxResults': 100}
        if page_token:
            params['pageToken'] = page_token
        result = _gmail_request(client, '/messages?' + urlencode(params))

        for message in result.get('messages', []):
            message_id = message['id']
            headers = urlencode([
                ('format', 'metadata'),
                ('metadataHeaders', 'From'),
                ('metadataHeaders', 'Subject'),
                ('metadataHeaders', 'Date'),
            ])
            details = _gmail_request(client, '/messages/%s?%s' % (message_id, headers))
            messages.append(details)

        page_token = result.get('nextPageToken')
        if not page_token:
            return messages


class _OAuthHTTPServer(HTTPServer):
    def __init__(self, server_address, handler_class):
        self.mailbox = None
        self.client = None
        self.auth_error = None
        self.state = None
        self.deadline = None
        super().__init__(server_address, handler_class)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(max(0.1, self.deadline - time.monotonic()))
        return connection, address

    def process_request(self, request, client_address):
        def stop_reading():
            try:
                request.shutdown(socket.SHUT_RDWR)
            except OSError:
                logger.debug('OAuth callback connection already closed')

        timer = threading.Timer(max(0, self.deadline - time.monotonic()), stop_reading)
        timer.daemon = True
        timer.start()
        try:
            super().process_request(request, client_address)
        except ConnectionError:
            logger.debug('OAuth callback connection closed')
            self.shutdown_request(request)
        finally:
            timer.cancel()


def get_HTTPServer():
    for port in range(HTTP_SERVER_START_PORT, HTTP_SERVER_START_PORT + 100):
        try:
            server = _OAuthHTTPServer(('127.0.0.1', port), _Handler)
            logger.debug('OAuth callback server listening on port %s', server.server_port)
            return server
        except OSError as err:
            if err.errno != errno.EADDRINUSE:
                raise GmailError('Could not start OAuth callback server') from err
    raise GmailError('Could not start OAuth callback server: no available port')


def _get_refresh_token_path():
    userhome = os.path.expanduser('~')
    xdg_state_home = os.environ.get('XDG_STATE_HOME') or \
        os.path.join(userhome, '.local', 'state')
    statedir = os.path.join(xdg_state_home, 'mailindicator')
    if not os.path.isdir(statedir):
        os.makedirs(statedir)
    return os.path.join(statedir, 'refresh_token')


def load_refresh_token(mailbox):
    config = configparser.ConfigParser()
    tokenpath = _get_refresh_token_path()
    if os.path.exists(tokenpath):
        try:
            with open(tokenpath, 'r') as configfile:
                config.read_file(configfile)
            tokens = config['tokens']
        except IOError as err:
            sys.stderr.write("WARNING: \"%s\" on opening %s\n" % (err.strerror, tokenpath))
            return None
        except KeyError as kerr:
            sys.stderr.write("WARNING: Missing section %s on config file %s\n" % (kerr, tokenpath))
            return None

        try:
            return tokens[TOKEN_KEY_PREFIX + mailbox]
        except KeyError as kerr:
            # Silently ignore this, this will request another token
            # TODO: log this?
            # sys.stderr.write("WARNING: Missing refresh token for '%s' on config file %s\n" % (mailbox, tokenpath))
            return None

    else:
        return None


def save_refresh_token(mailbox, refresh_token):
    config = configparser.ConfigParser()
    tokenpath = _get_refresh_token_path()

    if os.path.exists(tokenpath):
        with open(tokenpath, 'r') as configfile:
            config.read_file(configfile)

        try:
            config['tokens']
        except KeyError:
            config.add_section('tokens')
    else:
        config.add_section('tokens')

    if config.has_option('tokens', mailbox):
        config.remove_option('tokens', mailbox)
    config.set('tokens', TOKEN_KEY_PREFIX + mailbox, refresh_token)

    with open(tokenpath, 'w') as configfile:
        config.write(configfile)


class GMailOAuth2:

    def __init__(self, mailbox):
        self.mailbox = mailbox

        self.server = None

    def read_feed(self):
        refresh_token = load_refresh_token(self.mailbox)
        if refresh_token:
            rc = Client(
                token_endpoint=TOKEN_ENDPOINT,
                client_id=CLIENT_ID,
                client_secret=CLIENT_SECRET,
                resource_endpoint=RESOURCE_ENDPOINT,
                token_transport=transport_headers)

            try:
                rc.request_token(
                    grant_type='refresh_token',
                    refresh_token=refresh_token)
            except HTTPError as err:
                try:
                    response = json.loads(err.read().decode(ENCODING_UTF8))
                except (ValueError, UnicodeDecodeError):
                    response = None
                if (err.code == 400 and isinstance(response, dict)
                        and response.get('error') == 'invalid_grant'):
                    return self.request_new_token()
                raise GmailError(
                    'Gmail token refresh failed (HTTP %s: %s)' %
                    (err.code, err.reason)) from err

            return _get_unread_messages(rc)

        else:
            data = self.request_new_token()
            return data

    def request_new_token(self):

        server = get_HTTPServer()
        try:
            server.mailbox = self.mailbox
            server.client = None
            server.auth_error = None
            server.state = secrets.token_urlsafe(32)
            server.deadline = time.monotonic() + AUTHORIZATION_TIMEOUT

            redirect_uri = REDIRECT_URI % server.server_port
            client = Client(
                auth_endpoint=AUTH_ENDPOINT,
                client_id=CLIENT_ID)

            auth_uri = client.auth_uri(
                login_hint=self.mailbox,
                scope=SCOPE,
                redirect_uri=redirect_uri,
                state=server.state,
                access_type='offline',
                prompt='consent')

            try:
                opened = webbrowser.open(auth_uri, new=2)
            except webbrowser.Error as err:
                raise GmailError('Could not open browser for Gmail authorization') from err
            if not opened:
                raise GmailError('Could not open browser for Gmail authorization')

            while server.client is None and server.auth_error is None:
                server.timeout = server.deadline - time.monotonic()
                if server.timeout <= 0:
                    raise GmailError('Gmail authorization timed out')
                server.handle_request()
        finally:
            server.server_close()

        if server.auth_error:
            raise GmailError('Gmail authorization failed: %s' % server.auth_error) \
                from server.auth_error
        return _get_unread_messages(server.client)


class _Handler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):  # pylint: disable=redefined-builtin,unused-argument
        logger.debug('OAuth callback HTTP request')

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == '/login/google':
            self.handle_google_login(parse_qs(url.query, keep_blank_values=True))
        else:
            self.respond(404, 'Not found')

    def respond(self, status, message):
        self.send_response(status)
        self.send_header('Content-type', 'text/plain; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(message.encode(ENCODING_UTF8))

    def handle_google_login(self, data):
        states = data.get('state', [])
        if (len(states) != 1 or not secrets.compare_digest(
                states[0].encode(ENCODING_UTF8),
                self.server.state.encode(ENCODING_UTF8))):
            self.respond(400, 'Invalid authorization state')
            return

        errors = data.get('error', [])
        codes = data.get('code', [])
        if len(errors) == 1 and errors[0] and not codes:
            self.server.auth_error = GmailError('Google denied authorization')
            self.respond(400, 'Authorization denied')
            return
        if len(codes) != 1 or not codes[0] or errors:
            self.respond(400, 'Invalid authorization response')
            return

        try:
            c = Client(token_endpoint=TOKEN_ENDPOINT,
                resource_endpoint=RESOURCE_ENDPOINT,
                client_id=CLIENT_ID,
                client_secret=CLIENT_SECRET,
                token_transport=transport_headers)

            redirect_uri = REDIRECT_URI % self.server.server_port

            c.request_token(code=codes[0],
                redirect_uri=redirect_uri)
            if not c.access_token or not c.refresh_token:
                raise GmailError('Google did not provide the required tokens')
            save_refresh_token(self.server.mailbox, c.refresh_token)
        except (OSError, ValueError, configparser.Error, GmailError) as err:
            self.server.auth_error = err
            self.respond(500, 'Authorization failed; check the application logs')
            return
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception('Unexpected error processing Gmail authorization')
            self.server.auth_error = GmailError('Unexpected error exchanging authorization code')
            self.respond(500, 'Authorization failed; check the application logs')
            return

        self.server.client = c
        self.respond(200, 'Authentication succeeded')
