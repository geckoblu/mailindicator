import argparse
import unittest
from unittest.mock import Mock, patch

from mailindicator import runner
from mailindicator.statusicon import StatusIcon


class TestRunner(unittest.TestCase):

    @patch('mailindicator.statusicon.Gtk.main_quit')
    def test_quit_stops_gtk_main_loop(self, main_quit):
        StatusIcon.__new__(StatusIcon)._quit(None)
        main_quit.assert_called_once_with()

    @patch('mailindicator.runner.Gtk.main', side_effect=RuntimeError('main loop failed'))
    @patch('mailindicator.runner.MailboxMonitor')
    @patch('mailindicator.runner.StatusIcon')
    @patch('mailindicator.runner.config.load')
    @patch('mailindicator.runner._parse_cmdline')
    @patch('mailindicator.runner.logging.basicConfig')
    def test_monitors_stop_when_main_loop_exits(
            self, _configure_logging, parse_cmdline, _, status_icon, monitor_class, main):
        parse_cmdline.return_value = argparse.Namespace(debug=False, quiet=False, file=None)
        mailbox = Mock(label='TEST', sleep_time=60)
        with patch.object(runner.config, 'mailboxes', [mailbox]):
            with self.assertRaisesRegex(RuntimeError, 'main loop failed'):
                runner.main()

        monitor = monitor_class.return_value
        monitor.start.assert_called_once_with()
        status_icon.return_value.set_monitors.assert_called_once_with([monitor])
        main.assert_called_once_with()
        monitor.stop.assert_called_once_with()
