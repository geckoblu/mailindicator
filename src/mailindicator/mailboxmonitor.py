"""-"""
import logging
import threading
from gi.repository import GLib

from mailindicator import AuthenticationError
from mailindicator.network import network_available

logger = logging.getLogger(__name__)


class MailboxMonitor(threading.Thread):
    """Thread to monitor mailbox status."""

    def __init__(self, status_icon, label, sleep_time, fetchmail):
        super().__init__(daemon=True)
        self.status_icon = status_icon
        self.label = label
        self.sleep_time = sleep_time
        self.fetchmail = fetchmail
        self._refresh_requested = threading.Event()
        self._stopped = threading.Event()

    def run(self):
        """Overrides threading.Thread.run."""
        while not self._stopped.is_set():
            self._update()
            if self._stopped.is_set():
                break
            self._refresh_requested.wait(self.sleep_time)
            self._refresh_requested.clear()

    def refresh(self):
        """Request a refresh without blocking the caller."""
        if not self._stopped.is_set():
            self._refresh_requested.set()

    def stop(self):
        """Stop scheduling refreshes and wake the worker."""
        self._stopped.set()
        self._refresh_requested.set()

    def _deliver(self, callback, *args):
        if not self._stopped.is_set():
            callback(*args)
        return False

    def _update(self):
        """Fetch mail on the worker thread and schedule UI updates."""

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

                GLib.idle_add(self._deliver, self.status_icon.set_mails, self.label, mails)
            except AuthenticationError:
                message = 'Login failed, wrong user or password.'
                logger.error('MailboxMonitor %s: %s', self.label, message)
                GLib.idle_add(self._deliver, self.status_icon.set_error, self.label, message)
            except Exception as ex:
                message = 'Exception %s' % str(ex)
                logger.error('MailboxMonitor %s: %s', self.label, message)
                logger.debug('MailboxMonitor %s: fetch traceback', self.label,
                             exc_info=True)
                GLib.idle_add(self._deliver, self.status_icon.set_error, self.label, message)
        else:
            logger.info('MailboxMonitor %s: Network not available', self.label)
