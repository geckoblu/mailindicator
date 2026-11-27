import os
import tempfile
import unittest
from unittest.mock import patch

import lxml.etree as etree  # @UnresolvedImport : Just a problem with pydev, it is defined
import mailindicator.config as config
from mailindicator.mimailbox import Mailbox
from testconstants import TESTCONFIG  # @UnresolvedImport : Just a problem with pydev, it is defined


class TestConfig(unittest.TestCase):

    def test_get_confifle_name(self):
        with tempfile.TemporaryDirectory() as confdir:
            configfile = os.path.join(confdir, config.XDG_CONFFILENAME)
            with open(configfile, 'w', encoding='utf-8') as configstream:
                configstream.write('<mailindicator/>')
            with patch.object(config.xdg.BaseDirectory, 'load_first_config',
                              return_value=confdir):
                self.assertEqual(config._get_confifle_name(), configfile)

    def test_set_proxy_environment(self):
        with patch.dict(os.environ, {}, clear=True):
            config.use_proxy = True
            config.http_proxy = 'http_proxy'
            config.https_proxy = 'https_proxy'

            config._set_proxy_environment()

            self.assertEqual(os.environ['http_proxy'], 'http_proxy')
            self.assertEqual(os.environ['https_proxy'], 'https_proxy')

    def test_parse_elementtree(self):
        tree = etree.ElementTree(etree.fromstring(TESTCONFIG.encode('utf-8')))
        config._parse_elementtree(tree)
        self.assertTrue(config.use_proxy)
        self.assertEqual(config.http_proxy, 'http://127.0.0.1:3128')
        self.assertEqual(config.https_proxy, 'https://127.0.0.1:3128')
        self.assertEqual(len(config.mailboxes), 3)
        gmailfind = localmbox = imap = False
        for mb in config.mailboxes:
            if mb.type == Mailbox.GMAILFEED:
                gmailfind = True
                self.assertEqual(mb.label, 'GMAIL')
                self.assertEqual(mb.sleep_time, 300)
                self.assertTrue(mb.enabled)
                self.assertEqual(mb.fetcher.mailbox, 'test@example.com')
            elif mb.type == Mailbox.LOCALMBOX:
                localmbox = True
                self.assertEqual(mb.label, 'System')
                self.assertEqual(mb.sleep_time, 60)
                self.assertFalse(mb.enabled)
                self.assertEqual(mb.fetcher.mboxpath, '/var/spool/mail/testuser')
            elif mb.type == Mailbox.IMAP:
                imap = True
                self.assertEqual(mb.label, 'Work')
                self.assertEqual(mb.sleep_time, 65)
                self.assertTrue(mb.enabled)
                self.assertEqual(mb.fetcher.username, 'testusername')
                self.assertEqual(mb.fetcher.passwd, 'testuserpassword')
                self.assertEqual(mb.fetcher.host, 'testhost.org')
                self.assertEqual(mb.fetcher.security, 'STARTTLS')
        self.assertTrue(gmailfind)
        self.assertTrue(localmbox)
        self.assertTrue(imap)


if __name__ == '__main__':
    unittest.main()
