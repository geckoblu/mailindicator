from io import BytesIO
import os
import stat
import tempfile
import unittest
from unittest.mock import patch

import lxml.etree as etree  # @UnresolvedImport : Just a problem with pydev, it is defined
import mailindicator.config as config
from mailindicator import ConfigurationError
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
            settings = config.Settings(
                use_proxy=True, http_proxy='http_proxy', https_proxy='https_proxy')

            config._set_proxy_environment(settings)

            self.assertEqual(os.environ['http_proxy'], 'http_proxy')
            self.assertEqual(os.environ['https_proxy'], 'https_proxy')

    def test_proxy_flag_is_boolean_and_disabled_does_not_override_environment(self):
        for value, expected in (('True', True), (' true ', True),
                                ('False', False), ('fAlSe', False), (None, False)):
            with self.subTest(value=value), patch.dict(
                    os.environ, {'http_proxy': 'existing-proxy'}, clear=True):
                attribute = '' if value is None else f' use_proxy="{value}"'
                xml = (f'<mailindicator><global><proxy{attribute}>'
                       '<http_proxy>configured-proxy</http_proxy>'
                       '</proxy></global></mailindicator>')
                settings = config.load(BytesIO(xml.encode('utf-8')))
                self.assertIs(settings.use_proxy, expected)
                self.assertEqual(
                    os.environ['http_proxy'], 'configured-proxy' if expected else 'existing-proxy')

    def test_invalid_proxy_flag_is_reported(self):
        for value in ('', 'yes', '1'):
            with self.subTest(value=value), patch.dict(os.environ, {}, clear=True):
                xml = (f'<mailindicator><global><proxy use_proxy="{value}">'
                       '<http_proxy>configured-proxy</http_proxy>'
                       '</proxy></global></mailindicator>')
                with self.assertRaisesRegex(ConfigurationError, 'Invalid use_proxy'):
                    config.load(BytesIO(xml.encode('utf-8')))
                self.assertNotIn('http_proxy', os.environ)

    def test_parse_elementtree(self):
        tree = etree.ElementTree(etree.fromstring(TESTCONFIG.encode('utf-8')))
        with patch.dict(os.environ, {}, clear=True):
            settings = config._parse_elementtree(tree)
            self.assertEqual(os.environ['http_proxy'], 'http://127.0.0.1:3128')
            self.assertEqual(os.environ['https_proxy'], 'https://127.0.0.1:3128')
        self.assertTrue(settings.use_proxy)
        self.assertEqual(settings.http_proxy, 'http://127.0.0.1:3128')
        self.assertEqual(settings.https_proxy, 'https://127.0.0.1:3128')
        self.assertEqual(len(settings.mailboxes), 3)
        gmailfind = localmbox = imap = False
        for mb in settings.mailboxes:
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

    def test_load_returns_independent_settings_with_defaults(self):
        with patch.dict(os.environ, {}, clear=True):
            first = config.load(BytesIO(TESTCONFIG.encode('utf-8')))
            second = config.load(BytesIO(b'<mailindicator/>'))
            partial = config.load(BytesIO(
                b'<mailindicator><global><proxy use_proxy="True">'
                b'<http_proxy>http://another-proxy</http_proxy>'
                b'</proxy></global></mailindicator>'))
            with patch.object(config, '_get_confifle_name', return_value=None):
                missing = config.load()

            self.assertEqual(second, config.Settings())
            self.assertEqual(missing, config.Settings())
            self.assertIsNot(first.mailboxes, second.mailboxes)
            self.assertIsNot(second.mailboxes, missing.mailboxes)
            self.assertEqual(len(first.mailboxes), 3)
            self.assertEqual(first.http_proxy, 'http://127.0.0.1:3128')
            self.assertEqual(partial.http_proxy, 'http://another-proxy')
            self.assertEqual(partial.https_proxy, '')
            self.assertEqual(os.environ['https_proxy'], 'https://127.0.0.1:3128')

    def test_save_and_load_proxy_settings(self):
        settings = config.Settings(
            use_proxy=True, http_proxy='http://proxy', https_proxy='https://proxy')
        with tempfile.TemporaryDirectory() as confdir:
            path = os.path.join(confdir, 'config.xml')
            config.save(settings, path)
            tree = etree.parse(path)
            proxy = tree.find('global/proxy')
            self.assertEqual(proxy.get('use_proxy'), 'True')
            self.assertEqual(proxy.findtext('http_proxy'), 'http://proxy')
            self.assertEqual(proxy.findtext('https_proxy'), 'https://proxy')
            self.assertIsNotNone(tree.find('mailboxes'))
            with patch.dict(os.environ, {}, clear=True):
                loaded = config.load(path)
                self.assertEqual(os.environ['http_proxy'], settings.http_proxy)
                self.assertEqual(os.environ['https_proxy'], settings.https_proxy)
            self.assertIs(loaded.use_proxy, True)
            self.assertEqual(loaded.http_proxy, settings.http_proxy)
            self.assertEqual(loaded.https_proxy, settings.https_proxy)
            self.assertEqual(loaded.mailboxes, [])

    def test_save_uses_mailboxes_from_the_given_settings(self):
        mailbox = Mailbox('LOCALMBOX', 'System', 60, mboxpath='/tmp/mailbox', enabled='False')
        settings = config.Settings(mailboxes=[mailbox])
        output = BytesIO()

        config.save(settings, output)

        saved = etree.fromstring(output.getvalue()).find('mailboxes/mailbox')
        self.assertEqual(saved.get('typ'), 'LOCALMBOX')
        self.assertEqual(saved.get('label'), 'System')
        self.assertEqual(saved.get('sleep_time'), '60')
        self.assertEqual(saved.get('enabled'), 'False')
        self.assertEqual(saved.get('mboxpath'), '/tmp/mailbox')

    def test_mailbox_connection_settings_survive_save_and_reload(self):
        with patch.dict(os.environ, {}, clear=True):
            settings = config.load(BytesIO(TESTCONFIG.encode('utf-8')))
            settings.mailboxes.append(Mailbox(
                'IMAP', 'Unencrypted', 90, username='user', userpassword='password',
                host='mail.example.com', security='NONE', port='1143'))
            settings.mailboxes.append(Mailbox(
                'IMAP', 'TLS', 90, username='user', userpassword='password',
                host='mail.example.com', security='SSL/TLS'))
            settings.mailboxes[2].fetcher.port = 1144
            output = BytesIO()

            config.save(settings, output)
            output.seek(0)
            loaded = config.load(output)

        self.assertEqual(len(loaded.mailboxes), len(settings.mailboxes))
        for original, restored in zip(settings.mailboxes, loaded.mailboxes):
            with self.subTest(mailbox=original.label):
                self.assertEqual(restored.type, original.type)
                self.assertEqual(restored.label, original.label)
                self.assertEqual(restored.sleep_time, original.sleep_time)
                self.assertEqual(restored.enabled, original.enabled)
                if original.type == Mailbox.GMAILFEED:
                    self.assertEqual(restored.fetcher.mailbox, original.fetcher.mailbox)
                elif original.type == Mailbox.LOCALMBOX:
                    self.assertEqual(restored.fetcher.mboxpath, original.fetcher.mboxpath)
                else:
                    for attribute in ('username', 'passwd', 'host', 'security', 'port'):
                        self.assertEqual(
                            getattr(restored.fetcher, attribute),
                            getattr(original.fetcher, attribute))

    def test_path_save_restricts_new_and_existing_config_files(self):
        with tempfile.TemporaryDirectory() as confdir:
            path = os.path.join(confdir, 'config.xml')
            config.save(config.Settings(), path)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            os.chmod(path, 0o644)
            config.save(config.Settings(), path)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_permission_failure_does_not_truncate_existing_config(self):
        with tempfile.TemporaryDirectory() as confdir:
            path = os.path.join(confdir, 'config.xml')
            with open(path, 'w', encoding='utf-8') as configfile:
                configfile.write('existing configuration')
            with patch('mailindicator.config.os.fchmod',
                       side_effect=PermissionError('cannot secure configuration')):
                with self.assertRaises(PermissionError):
                    config.save(config.Settings(), path)
            with open(path, encoding='utf-8') as configfile:
                self.assertEqual(configfile.read(), 'existing configuration')


if __name__ == '__main__':
    unittest.main()
