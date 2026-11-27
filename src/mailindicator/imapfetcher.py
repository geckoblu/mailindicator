"""-"""
from email import policy
from email.parser import BytesHeaderParser
from imaplib import IMAP4, IMAP4_SSL
import logging
import ssl
import sys

from mailindicator import AuthenticationError, ConfigurationError, Mail

IMAP4Error = IMAP4.error
IMAP4Abort = IMAP4.abort
logger = logging.getLogger(__name__)


class ImapFetcher:
    """Fetch mails from IMAP"""

    def __init__(self, label, **kwargs):

        try:
            self.username = kwargs['username']
        except KeyError as err:
            raise ConfigurationError(
                'Missing required username for : %s' % label) from err

        try:
            self.passwd = kwargs['userpassword']
        except KeyError as err:
            raise ConfigurationError(
                'Missing required userpassword for : %s' % label) from err

        try:
            self.host = kwargs['host']
        except KeyError as err:
            raise ConfigurationError(
                'Missing required host for : %s' % label) from err

        self.security = None
        if 'security' in kwargs:
            security = kwargs['security'].upper()
            if security == 'NONE':
                self.security = None
            elif security == 'STARTTLS':
                self.security = 'STARTTLS'
            elif security == 'SSL/TLS':
                self.security = 'SSL/TLS'
            else:
                raise ConfigurationError(
                    'Wrong security parameter %s for : %s' % (security, label))

        if 'port' in kwargs:
            try:
                self.port = int(kwargs['port'])
            except (TypeError, ValueError) as err:
                raise ConfigurationError('Invalid IMAP port for : %s' % label) from err
            if not 1 <= self.port <= 65535:
                raise ConfigurationError('Invalid IMAP port for : %s' % label)
        else:
            if self.security == 'SSL/TLS':
                self.port = 993
            else:
                self.port = 143

    def fetchmail(self):
        """Fetch mails from IMAP"""
        mails = []

        if self.security == 'SSL/TLS':
            imap = IMAP4_SSL(
                self.host, self.port, ssl_context=ssl.create_default_context())
        else:
            imap = IMAP4(self.host, self.port)

        try:
            if self.security == 'STARTTLS':
                imap.starttls(ssl_context=ssl.create_default_context())

            try:
                imap.login(self.username, self.passwd)
            except IMAP4Abort:
                raise
            except IMAP4Error as err:
                raise AuthenticationError('IMAP authentication failed') from err

            status, _ = imap.select(readonly=True)
            if status != 'OK':
                raise IMAP4Error('IMAP mailbox selection failed')

            status, uids = imap.uid('SEARCH', 'UNSEEN')
            if status != 'OK' or not uids or not isinstance(uids[0], bytes):
                raise IMAP4Error('IMAP unread message search failed')

            for uid in uids[0].split():
                status, data = imap.uid(
                    'FETCH', uid, '(BODY[HEADER.FIELDS (DATE SUBJECT FROM)])')
                if status != 'OK':
                    raise IMAP4Error('IMAP header fetch failed for UID %s' % uid.decode('ascii'))
                message = self._message_from_data(data)
                mail = Mail(uid, str(message.get('From', '')),
                            str(message.get('Subject', '')), str(message.get('Date', '')))
                mails.append(mail)
        finally:
            active_error = sys.exc_info()[0] is not None
            try:
                imap.logout()
            except (IMAP4Error, OSError):
                try:
                    imap.shutdown()
                except OSError:
                    logger.warning('IMAP socket shutdown failed', exc_info=True)
                if not active_error:
                    raise
                logger.warning('IMAP logout failed while handling another error', exc_info=True)

        return mails

    def _message_from_data(self, data):
        for item in data or ():
            if (isinstance(item, tuple) and len(item) >= 2
                    and isinstance(item[1], bytes)):
                return BytesHeaderParser(policy=policy.default).parsebytes(item[1])
        raise IMAP4Error('IMAP server did not return message headers')
