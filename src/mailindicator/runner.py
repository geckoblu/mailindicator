"""-"""
import argparse
import logging

import gi

gi.require_version('Gtk', '3.0')
# pylint: disable=wrong-import-position
from gi.repository import Gtk

from mailindicator import config
from mailindicator.mailboxmonitor import MailboxMonitor
from mailindicator.statusicon import StatusIcon
# pylint: enable=wrong-import-position


def _parse_cmdline():

    parser = argparse.ArgumentParser(description='Monitors mailboxes for new mail.')
    parser.add_argument('-d', '--debug',
                        action='store_true',
                        help='show some debug messages in console')
    parser.add_argument('-q', '--quiet',
                        action='store_true',
                        help='suppress non-error messages in console')
    parser.add_argument('-f', '--file',
                        type=argparse.FileType('r'),
                        help='use the given config file instead of the default one')

    return parser.parse_args()


def main():
    """Main function"""

    args = _parse_cmdline()

    if args.debug:
        log_level = logging.DEBUG
    elif args.quiet:
        log_level = logging.ERROR
    else:
        log_level = logging.INFO
    logging.basicConfig(
        level=log_level,
        format='%(levelname)s:%(name)s: %(message)s')
    logger = logging.getLogger(__name__)

    if args.file:
        settings = config.load(args.file)
    else:
        settings = config.load()

    logger.info("Mailindicator started.")

    mailboxes = settings.mailboxes
    monitors = []

    if len(mailboxes) > 0:
        status_icon = StatusIcon()

        try:
            for mailbox in mailboxes:
                mb_monitor = MailboxMonitor(status_icon,
                                            mailbox.label,
                                            mailbox.sleep_time,
                                            mailbox.fetcher.fetchmail)
                mb_monitor.start()
                monitors.append(mb_monitor)

            status_icon.set_monitors(monitors)
            Gtk.main()
        finally:
            for monitor in monitors:
                monitor.stop()
    else:
        logger.info("No mailboxe configured. Exit.")
