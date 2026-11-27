"""-"""

from mailindicator import gmailfeedfetcher, localmailboxfetcher, imapfetcher
from mailindicator import ConfigurationError


class Mailbox:
    """Mailbox."""

    GMAILFEED = "GMAILFEED"
    LOCALMBOX = "LOCALMBOX"
    IMAP = "IMAP"
    IMAPSTARTTLS = "IMAPSTARTTLS"

    def __init__(self, typ, label, sleep_time, **kwargs):
        self.type = typ
        self.label = label
        self.sleep_time = int(sleep_time)
        if "enabled" in kwargs:
            self.enabled = kwargs["enabled"].lower() != "false"
        else:
            self.enabled = True

        if self.type == Mailbox.GMAILFEED:
            self.fetcher = gmailfeedfetcher.GMailFeedFetcher(label, **kwargs)
        elif self.type == Mailbox.LOCALMBOX:
            self.fetcher = localmailboxfetcher.LocalMailboxFetcher(label, **kwargs)
        elif self.type == Mailbox.IMAP:
            self.fetcher = imapfetcher.ImapFetcher(label, **kwargs)
        else:
            raise ConfigurationError(f"Not a valid Mailbox type: {typ!s}")

    def get_attributes_to_store(self):
        """Return the list of attributes to save."""
        attributes = {"sleep_time": self.sleep_time, "enabled": self.enabled}
        if self.type == Mailbox.GMAILFEED:
            attributes["mailbox"] = self.fetcher.mailbox
        elif self.type == Mailbox.LOCALMBOX:
            attributes["mboxpath"] = self.fetcher.mboxpath
        elif self.type == Mailbox.IMAP:
            attributes.update({
                "username": self.fetcher.username,
                "userpassword": self.fetcher.passwd,
                "host": self.fetcher.host,
                "security": self.fetcher.security or "NONE",
                "port": self.fetcher.port,
            })
        return attributes.items()
