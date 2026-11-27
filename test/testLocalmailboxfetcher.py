#!/usr/bin/env python

from mailbox import NoSuchMailboxError
import mailindicator.localmailboxfetcher
import os
from unittest.mock import patch
import tempfile
import unittest

from testconstants import MBOX  # @UnresolvedImport : Just a problem with pydev, it is defined


class TestLocalmailboxfetcher(unittest.TestCase):

    def testWrongPath(self):
        """Test for non existent mailbox"""
        with tempfile.TemporaryDirectory() as tempdir:
            mboxpath = os.path.join(tempdir, 'missing')
            mboxfetcher = mailindicator.localmailboxfetcher.LocalMailboxFetcher(
                'TEST', mboxpath=mboxpath)
            with self.assertRaisesRegex(
                    NoSuchMailboxError,
                    'The specified mailbox does not exist ' + mboxpath) as error:
                mboxfetcher.fetchmail()
            self.assertIsInstance(error.exception.__cause__, NoSuchMailboxError)

    def testNotReadable(self):
        """Test for non readable mailbox"""
        mboxfetcher = mailindicator.localmailboxfetcher.LocalMailboxFetcher(
            'TEST', mboxpath='/test/mailbox')
        with patch(
                'mailindicator.localmailboxfetcher.mailbox.mbox',
                side_effect=PermissionError('permission denied')):
            with self.assertRaises(PermissionError):
                mboxfetcher.fetchmail()

    def testRead(self):
        with tempfile.TemporaryDirectory() as tempdir:
            mboxpath = os.path.join(tempdir, 'mailbox')
            with open(mboxpath, 'w', encoding='utf-8') as mboxfile:
                mboxfile.write(MBOX)
            mboxfetcher = mailindicator.localmailboxfetcher.LocalMailboxFetcher(
                'TEST', mboxpath=mboxpath)
            mails = mboxfetcher.fetchmail()

        self.assertEqual(len(mails), 1)
        mail = mails[0]
        self.assertEqual(mail.id, '<20121207074501.992D440418@testhost>')
        self.assertEqual(mail.mfrom, 'testuser@testhost (Test User)')
        self.assertEqual(mail.subject, 'This is a test subject')
        self.assertEqual(mail.date, 'Fri,  7 Dec 2012 08:45:01 +0100 (CET)')


if __name__ == "__main__":
    # import sys;sys.argv = ['', 'Test.testName']
    unittest.main()
