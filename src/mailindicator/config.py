"""-"""
from dataclasses import dataclass, field
import os
from typing import List, Optional

import xdg.BaseDirectory

from lxml import etree
from mailindicator.mimailbox import Mailbox
from mailindicator import ConfigurationError


XDG_RESOURCE = 'mailindicator'
XDG_CONFFILENAME = 'config.xml'

@dataclass
class Settings:
    """Mailbox and proxy settings loaded from the configuration file."""

    mailboxes: List[Mailbox] = field(default_factory=list)
    use_proxy: bool = False
    http_proxy: Optional[str] = ''
    https_proxy: Optional[str] = ''


def load(conffile=None):
    """Return settings loaded from a file, or defaults if no file exists."""
    if not conffile:
        conffile = _get_confifle_name()

    if conffile:
        tree = etree.parse(conffile)
        return _parse_elementtree(tree)
    return Settings()


def save(settings, conffile=None):
    """Save settings to a file."""
    if not conffile:
        confpath = xdg.BaseDirectory.save_config_path(XDG_RESOURCE)
        conffile = os.path.join(confpath, XDG_CONFFILENAME)

    if conffile:
        tree = _create_elementtree(settings)
        if isinstance(conffile, (str, bytes, os.PathLike)):
            fd = os.open(conffile, os.O_WRONLY | os.O_CREAT, 0o600)
            try:
                os.fchmod(fd, 0o600)
                os.ftruncate(fd, 0)
                with os.fdopen(fd, 'wb') as configfile:
                    fd = None
                    tree.write(configfile, xml_declaration=True, pretty_print=True)
            finally:
                if fd is not None:
                    os.close(fd)
        else:
            tree.write(conffile, xml_declaration=True, pretty_print=True)
    else:
        raise ConfigurationError('No conffile found.')


def _parse_elementtree(tree):
    settings = Settings()
    root = tree.getroot()

    # Global options ------------------------------------------------------
    globalelement = root.find('global')
    if globalelement is not None:

        # Proxy -----------------------------------------------------------
        proxyelement = globalelement.find('proxy')
        if proxyelement is not None:
            use_proxy = proxyelement.get('use_proxy', 'false').strip().lower()
            if use_proxy not in ('true', 'false'):
                raise ConfigurationError('Invalid use_proxy value: expected true or false')
            settings.use_proxy = use_proxy == 'true'
            http_proxyelement = proxyelement.find('http_proxy')
            if http_proxyelement is not None:
                settings.http_proxy = http_proxyelement.text
            https_proxyelement = proxyelement.find('https_proxy')
            if https_proxyelement is not None:
                settings.https_proxy = https_proxyelement.text
            _set_proxy_environment(settings)

    # Mailboxes -----------------------------------------------------------
    for mailboxelement in root.findall('mailboxes/mailbox'):
        settings.mailboxes.append(Mailbox(**mailboxelement.attrib))
    return settings


def _create_elementtree(settings):
    root = etree.Element(XDG_RESOURCE)
    root.set('version', '1.0')
    root.append(etree.Comment('Configuration file for mailindicator'))

    # Global options ----------------------------------------------------------
    globalelement = etree.SubElement(root, 'global')

    # Proxy -------------------------------------------------------------------
    proxyelement = etree.SubElement(globalelement, 'proxy')
    proxyelement.set('use_proxy', str(settings.use_proxy))
    http_proxyelement = etree.SubElement(proxyelement, 'http_proxy')
    http_proxyelement.text = settings.http_proxy
    https_proxyelement = etree.SubElement(proxyelement, 'https_proxy')
    https_proxyelement.text = settings.https_proxy

    # Mailboxes ---------------------------------------------------------------
    mbs = etree.SubElement(root, 'mailboxes')

    for mailbox in settings.mailboxes:
        mbox = etree.SubElement(mbs, 'mailbox')
        mbox.set('typ', mailbox.type)
        mbox.set('label', mailbox.label)
        mbox.set('sleep_time', str(mailbox.sleep_time))
        for attribute_name, attribute_value in mailbox.get_attributes_to_store():
            mbox.set(attribute_name, str(attribute_value))

    # Create tree -------------------------------------------------------------
    tree = etree.ElementTree(root)
    # etree.dump(root)
    return tree


def _get_confifle_name():
    conffile = None
    confpath = xdg.BaseDirectory.load_first_config(XDG_RESOURCE)
    if confpath:
        conffile = os.path.join(confpath, XDG_CONFFILENAME)
        if not os.path.isfile(conffile):
            conffile = None
    return conffile


def _set_proxy_environment(settings):
    if settings.use_proxy:
        if settings.http_proxy and settings.http_proxy.strip() != '':
            os.environ['http_proxy'] = settings.http_proxy
        if settings.https_proxy and settings.https_proxy.strip() != '':
            os.environ['https_proxy'] = settings.https_proxy
