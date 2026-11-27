"""-"""
import logging
import threading
from gi.repository import GObject

from mailindicator import AuthenticationError
from mailindicator.network import network_available

logger = logging.getLogger(__name__)


class MailboxMonitor(threading.Thread):
    """Thread to monitor mailbox status."""

    def __init__(self, status_icon, label, sleep_time, fetchmail):
        threading.Thread.__init__(self)
        self.status_icon = status_icon
        self.label = label
        self.sleep_time = sleep_time * 1000  # Convert seconds in milliseconds
        self.fetchmail = fetchmail

    def run(self):
        """Overrides threading.Thread.run."""
        self._update()

    def _update(self):
        self.refresh()
        GObject.timeout_add(self.sleep_time, self._update)

    def refresh(self):
        """Refresh mailbox status."""

        logger.info('MailboxMonitor %s: refresh.', self.label)

        if network_available():
            # pylint: disable=broad-except
            try:
                mails = self.fetchmail()

                if len(mails) > 0:
                    logger.debug('MailboxMonitor %s: %s Mail found',
                                 self.label, len(mails))
                else:
                    logger.debug('MailboxMonitor %s: No Mail found', self.label)

                self.status_icon.set_mails(self.label, mails)
            except AuthenticationError:
                message = 'Login failed, wrong user or password.'
                logger.error('MailboxMonitor %s: %s', self.label, message)
                self.status_icon.set_error(self.label, message)
            except Exception as ex:
                message = 'Exception %s' % str(ex)
                logger.error('MailboxMonitor %s: %s', self.label, message)
                logger.debug('MailboxMonitor %s: fetch traceback', self.label,
                             exc_info=True)
                self.status_icon.set_error(self.label, message)
        else:
            logger.info('MailboxMonitor %s: Network not available', self.label)
