import os
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from gi.repository import GLib

from mailindicator.mailboxmonitor import MailboxMonitor
from mailindicator.localmailboxfetcher import LocalMailboxFetcher
from testconstants import MBOX


class TestMailboxmonitor(unittest.TestCase):

    def tearDown(self):
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)

    def wait_for_ui(self, condition, timeout=2):
        context = GLib.MainContext.default()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            if condition():
                return
            time.sleep(0.005)
        self.fail('Timed out waiting for UI update')

    def test_periodic_fetch_runs_in_worker_and_updates_ui_on_main_thread(self):
        fetch_threads = []
        ui_threads = []
        second_fetch = threading.Event()
        mails = [Mock()]

        def fetchmail():
            fetch_threads.append(threading.get_ident())
            if len(fetch_threads) >= 2:
                second_fetch.set()
            return mails

        icon = Mock()
        icon.set_mails.side_effect = lambda *args: ui_threads.append(threading.get_ident())
        monitor = MailboxMonitor(icon, 'TEST', 0.05, fetchmail)
        monitor.start()
        try:
            self.assertTrue(second_fetch.wait(2))
            icon.set_mails.assert_not_called()
            self.wait_for_ui(lambda: icon.set_mails.call_count >= 2)
            self.assertTrue(all(thread_id != threading.get_ident()
                                for thread_id in fetch_threads))
            self.assertTrue(all(thread_id == threading.get_ident()
                                for thread_id in ui_threads))
            icon.set_mails.assert_any_call('TEST', mails)
        finally:
            monitor.stop()
            monitor.join(timeout=2)
        self.assertFalse(monitor.is_alive())

    def test_manual_refresh_is_nonblocking_and_coalesced_during_fetch(self):
        started = threading.Event()
        release = threading.Event()
        second_fetch = threading.Event()
        calls = []

        def fetchmail():
            calls.append(threading.get_ident())
            if len(calls) == 1:
                started.set()
                if not release.wait(2):
                    raise TimeoutError('Test did not release fetch')
            else:
                second_fetch.set()
            return []

        monitor = MailboxMonitor(Mock(), 'TEST', 60, fetchmail)
        monitor.start()
        try:
            self.assertTrue(started.wait(2))
            caller = threading.Thread(target=lambda: [monitor.refresh() for _ in range(3)])
            caller.start()
            caller.join(timeout=1)
            self.assertFalse(caller.is_alive(), 'Refresh blocked while a fetch was running')
            self.assertEqual(len(calls), 1)
            release.set()
            self.assertTrue(second_fetch.wait(2))
            monitor.stop()
            monitor.join(timeout=2)
            self.assertEqual(len(calls), 2)
        finally:
            release.set()
            monitor.stop()
            monitor.join(timeout=2)
        self.assertFalse(monitor.is_alive())

    def test_stop_discards_queued_ui_update(self):
        queued = threading.Event()
        callback = []

        def idle_add(func, *args):
            callback.append((func, args))
            queued.set()

        icon = Mock()
        monitor = MailboxMonitor(icon, 'TEST', 60, lambda: [])
        with patch('mailindicator.mailboxmonitor.GLib.idle_add', side_effect=idle_add):
            monitor.start()
            try:
                self.assertTrue(queued.wait(2))
                monitor.stop()
                monitor.join(timeout=2)
                self.assertFalse(monitor.is_alive())
                func, args = callback[0]
                self.assertFalse(func(*args))
                icon.set_mails.assert_not_called()
            finally:
                monitor.stop()
                monitor.join(timeout=2)

    def test_stop_during_fetch_prevents_refresh_and_ui_update(self):
        started = threading.Event()
        release = threading.Event()
        icon = Mock()

        def fetchmail():
            started.set()
            if not release.wait(2):
                raise TimeoutError('Test did not release fetch')
            return []

        fetch = Mock(side_effect=fetchmail)
        monitor = MailboxMonitor(icon, 'TEST', 60, fetch)
        monitor.start()
        try:
            self.assertTrue(started.wait(2))
            monitor.refresh()
            monitor.stop()
            release.set()
            monitor.join(timeout=2)
            self.assertFalse(monitor.is_alive())
            self.assertEqual(fetch.call_count, 1)
            context = GLib.MainContext.default()
            while context.pending():
                context.iteration(False)
            icon.set_mails.assert_not_called()
        finally:
            release.set()
            monitor.stop()
            monitor.join(timeout=2)

    def test_local_mailbox_does_not_require_network_probe(self):
        with tempfile.TemporaryDirectory() as tempdir:
            mboxpath = os.path.join(tempdir, 'mailbox')
            with open(mboxpath, 'w', encoding='utf-8') as mboxfile:
                mboxfile.write(MBOX)
            fetcher = LocalMailboxFetcher('TEST', mboxpath=mboxpath)
            icon = Mock()
            monitor = MailboxMonitor(icon, 'TEST', 60, fetcher.fetchmail)
            with patch('socket.create_connection', side_effect=OSError('offline')) as connect:
                with patch('mailindicator.mailboxmonitor.GLib.idle_add') as idle_add:
                    monitor._update()
                connect.assert_not_called()
                callback, *args = idle_add.call_args.args
                self.assertFalse(callback(*args))
            self.assertEqual(len(icon.set_mails.call_args.args[1]), 1)


if __name__ == "__main__":
    unittest.main()
