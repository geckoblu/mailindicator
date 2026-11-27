"""Fetch unread Gmail messages and convert their metadata to Mail objects."""

from email.header import decode_header, make_header

from mailindicator import ConfigurationError, Mail
from mailindicator.gmailoauth2 import GMailOAuth2


def _decode_mime_header(value):
    return str(make_header(decode_header(value)))


class GMailFeedFetcher:
    """Fetch mails from GMail Feed"""

    def __init__(self, label, **kwargs):
        try:
            self.mailbox = kwargs['mailbox']
        except KeyError as err:
            raise ConfigurationError(
                f'Missing required mailbox for : {label!s}') from err

    def fetchmail(self):
        """Return unread Gmail messages with decoded sender and subject headers."""

        gmailoauth2 = GMailOAuth2(self.mailbox)

        messages = gmailoauth2.read_feed()
        mails = []
        for message in messages:
            headers = {
                header['name'].lower(): header['value']
                for header in message['payload'].get('headers', [])
            }
            sender = _decode_mime_header(headers.get('from', ''))
            subject = _decode_mime_header(headers.get('subject', ''))
            mail = Mail(
                message['id'],
                sender,
                subject,
                headers.get('date', ''))
            mails.append(mail)

        return mails


if __name__ == "__main__":
    feedfetcher = GMailFeedFetcher(label='GECKOBLU', mailbox='geckoblu01@gmail.com')
    feedfetcher.fetchmail()
