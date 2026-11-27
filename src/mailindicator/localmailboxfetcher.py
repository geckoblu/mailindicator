"""-"""
from mailbox import NoSuchMailboxError
import mailbox

from mailindicator import ConfigurationError, Mail


class LocalMailboxFetcher:
    """Fetch mails from local mailbox"""

    def __init__(self, label, **kwargs):
        try:
            self.mboxpath = kwargs['mboxpath']
        except KeyError as err:
            raise ConfigurationError(
                'Missing required mboxpath for : %s' % label) from err

    def fetchmail(self):
        """Fetch mails from local mailbox"""
        mails = []
        try:
            mbox = mailbox.mbox(self.mboxpath, create=False)
        except NoSuchMailboxError:
            raise NoSuchMailboxError('The specified mailbox does not exist %s' % self.mboxpath)

        try:
            for _, message in mbox.items():
                mail = Mail(
                    message['Message-Id'],
                    message['from'],
                    message['subject'],
                    message['Date'])
                mails.append(mail)
        finally:
            mbox.close()

        return mails
