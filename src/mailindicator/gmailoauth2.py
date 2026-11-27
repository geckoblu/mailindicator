"""Authorize Gmail access and retrieve unread message metadata."""

import configparser
from contextlib import contextmanager
import errno
import fcntl
from http.server import HTTPServer, BaseHTTPRequestHandler
import json
import logging
import os
import secrets
import socket
import stat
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
        raise error_type(f'Gmail API HTTP {err.code!s}: {message!s}') from err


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
            details = _gmail_request(client, f'/messages/{message_id!s}?{headers}')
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
    """Create a loopback callback server on an available port."""
    for port in range(HTTP_SERVER_START_PORT, HTTP_SERVER_START_PORT + 100):
        try:
            server = _OAuthHTTPServer(('127.0.0.1', port), _Handler)
            logger.debug('OAuth callback server listening on port %s', server.server_port)
            return server
        except OSError as err:
            if err.errno != errno.EADDRINUSE:
                raise GmailError('Could not start OAuth callback server') from err
    raise GmailError('Could not start OAuth callback server: no available port')


def _open_private_file(directory_fd, name, flags):
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600,
                 dir_fd=directory_fd)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1):
            raise PermissionError(f'Unsafe refresh token storage file: {name}')
        os.fchmod(fd, 0o600)
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def _token_store():
    userhome = os.path.expanduser('~')
    xdg_state_home = os.environ.get('XDG_STATE_HOME') or \
        os.path.join(userhome, '.local', 'state')
    statedir = os.path.join(xdg_state_home, 'mailindicator')
    os.makedirs(statedir, mode=0o700, exist_ok=True)
    directory_fd = os.open(statedir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(directory_fd).st_uid != os.geteuid():
            raise PermissionError('Refresh token directory is not owned by the current user')
        os.fchmod(directory_fd, 0o700)
        lock_fd = _open_private_file(directory_fd, 'refresh_token.lock',
                                     os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            yield directory_fd
        finally:
            os.close(lock_fd)
    finally:
        os.close(directory_fd)


def _read_token_config(directory_fd):
    config = configparser.ConfigParser(interpolation=None)
    try:
        fd = _open_private_file(directory_fd, 'refresh_token', os.O_RDONLY)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'r', encoding=ENCODING_UTF8) as configfile:
        try:
            config.read_file(configfile)
        except (configparser.Error, UnicodeDecodeError):
            raise GmailError('Invalid refresh token file') from None
    if not config.has_section('tokens'):
        raise GmailError('Missing tokens section in refresh token file')
    return config


def load_refresh_token(mailbox):
    """Return the stored refresh token for a mailbox, or None if absent."""
    with _token_store() as directory_fd:
        config = _read_token_config(directory_fd)
        if config is None:
            return None
        return config['tokens'].get(TOKEN_KEY_PREFIX + mailbox)


def save_refresh_token(mailbox, refresh_token):
    """Save a mailbox's refresh token atomically in private storage."""
    with _token_store() as directory_fd:
        config = _read_token_config(directory_fd)
        if config is None:
            config = configparser.ConfigParser(interpolation=None)
            config.add_section('tokens')
        config.remove_option('tokens', mailbox)
        config.set('tokens', TOKEN_KEY_PREFIX + mailbox, refresh_token)

        temp_name = f'.refresh_token.{secrets.token_hex(16)}.tmp'
        fd = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory_fd)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, 'w', encoding=ENCODING_UTF8) as configfile:
                fd = None
                config.write(configfile)
                configfile.flush()
                os.fsync(configfile.fileno())
            os.replace(temp_name, 'refresh_token',
                       src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
            os.fsync(directory_fd)
        finally:
            if fd is not None:
                os.close(fd)
            try:
                os.unlink(temp_name, dir_fd=directory_fd)
            except FileNotFoundError:
                pass


class GMailOAuth2:
    """Authorize a mailbox and retrieve its unread Gmail messages."""

    def __init__(self, mailbox):
        self.mailbox = mailbox

        self.server = None

    def read_feed(self):
        """Return unread message metadata, authorizing if necessary."""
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
                    f'Gmail token refresh failed (HTTP {err.code!s}: {err.reason!s})') from err

            return _get_unread_messages(rc)

        else:
            data = self.request_new_token()
            return data

    def request_new_token(self):
        """Authorize in the browser, save the refresh token, and retrieve messages."""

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
            raise GmailError(f'Gmail authorization failed: {server.auth_error!s}') \
                from server.auth_error
        return _get_unread_messages(server.client)


class _Handler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):  # pylint: disable=redefined-builtin,unused-argument
        logger.debug('OAuth callback HTTP request')

    def do_GET(self):
        """Route OAuth callback requests and reject other paths."""
        url = urlparse(self.path)
        if url.path == '/login/google':
            self.handle_google_login(parse_qs(url.query, keep_blank_values=True))
        else:
            self.respond(404, 'Not found')

    def respond(self, status, message):
        """Send a non-cacheable plaintext callback response."""
        self.send_response(status)
        self.send_header('Content-type', 'text/plain; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(message.encode(ENCODING_UTF8))

    def handle_google_login(self, data):
        """Validate the callback and exchange its authorization code for tokens."""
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
