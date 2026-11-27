# Mailindicator

Monitors mailboxes for new mail.

http://www.geckoblu.net/html/mailindicator.html


## Gmail permissions

The Gmail integration uses Google's Gmail API and requests the
`gmail.readonly` scope. The app checks unread messages and reads their headers;
it cannot send, modify, or delete mail. Google nevertheless grants this scope
the ability to read all messages in the mailbox.

The Gmail API must be enabled in the Google Cloud project associated with the
OAuth client.

If you previously authorized Mailindicator with full Gmail access, remove its
existing access from your Google Account's third-party connections before
authorizing again. The app requests a new read-only token and does not reuse
the previously stored full-access token.


## Installation

sudo aptitude install python3-lxml python3-xdg libnotify4

mkdir -p ~/.config/mailindicator
cp ~/soft/ubuntu-install/installation-22.04/data/configuration_backup/user/mailindicator/config.xml ~/.config/mailindicator/

## Tests

Run the offline unit tests from the repository root:

```sh
PYTHONPATH=src:test python3 -m unittest discover -s test -p 'test*.py'
```

External-service tests are kept in `test/integration` and are not included in
the default discovery. Run them explicitly with
`PYTHONPATH=src python3 -m unittest discover -s test/integration -p 'test*.py'`.
They are skipped unless `MAILINDICATOR_INTEGRATION=1` is set. Gmail also needs
`MAILINDICATOR_GMAIL_MAILBOX` and an existing OAuth refresh token; IMAP needs
`MAILINDICATOR_IMAP_HOST`, `MAILINDICATOR_IMAP_USERNAME`, and
`MAILINDICATOR_IMAP_PASSWORD` (with optional `MAILINDICATOR_IMAP_SECURITY` and
`MAILINDICATOR_IMAP_PORT`). The TLS check needs `MAILINDICATOR_TLS_URL` and can
use `MAILINDICATOR_CA_FILE` for a custom CA certificate.


## Build debian package

sudo aptitude install python3-setuptools build-essential devscripts debhelper dh-python

### build .deb

debuild -us -uc


### with stdeb

Reference: [Use stdeb to make Debian packages for a Python package](https://shallowsky.com/blog/programming/python-debian-packages-w-stdeb.html)

sudo aptitude install python3-stdeb fakeroot dh-python build-essential

python3 setup.py --command-packages=stdeb.command bdist_deb


## References

[Use stdeb to make Debian packages for a Python package](https://shallowsky.com/blog/programming/python-debian-packages-w-stdeb.html)
[Packaging Python programs - DEB (and RPM) packages ](https://www.dlab.ninja/2015/11/packaging-python-programs-debian-and.html)
