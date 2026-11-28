# Mailindicator

Monitors mailboxes for new mail.

http://www.geckoblu.net/html/mailindicator.html

Automatic and manual mailbox checks run in background workers, keeping the
interface responsive. Refresh requests for a mailbox are combined while a
check is already in progress. Each mailbox is checked directly: local mail
does not require a network connection, and connection failures are reported.

## IMAP TLS

For `SSL/TLS` and `STARTTLS` connections, the server certificate and hostname
are verified against the system's trusted certificate authorities. Install a
private CA in the system trust store if needed, and configure the mailbox host
to match the certificate. Connections configured with `NONE` are not encrypted.


## Gmail permissions

The Gmail integration uses Google's Gmail API and requests the
`gmail.readonly` scope. The app checks unread messages in the Inbox and reads
their headers; it cannot send, modify, or delete mail. Google nevertheless
grants this scope the ability to read all messages in the mailbox. OAuth uses
`google-auth` and `google-auth-oauthlib`; existing read-only refresh tokens
remain usable.

The Gmail API must be enabled in the Google Cloud project associated with the
OAuth client.

If you previously authorized Mailindicator with full Gmail access, remove its
existing access from your Google Account's third-party connections before
authorizing again. The app requests a new read-only token and does not reuse
the previously stored full-access token.

For new authorizations, the app uses PKCE with SHA-256, and the callback server
listens only on `127.0.0.1` and verifies an OAuth state value. It waits up to
five minutes for the browser callback. Invalid or unrelated requests do not
complete the authorization.
Token requests and Gmail API requests have a 30-second per-request timeout.
If the refresh token has been revoked, the app requests authorization again;
other token refresh errors are reported instead of reopening the browser.

Refresh tokens are stored as plaintext in
`$XDG_STATE_HOME/mailindicator/refresh_token`, or
`~/.local/state/mailindicator/refresh_token` when `XDG_STATE_HOME` is unset.
The app restricts the storage directory to mode `0700` and the token and lock
files to `0600`, including existing files, and writes tokens atomically.
Unsafe files and storage errors are reported rather than silently triggering
reauthorization. These permissions do not protect tokens from processes
running as the same user or from administrators. Protect backups as well, and
revoke the app's access through your Google Account if a token was exposed.


## Installation

sudo aptitude install python3-lxml python3-xdg python3-google-auth \
    python3-google-auth-oauthlib python3-oauthlib python3-requests libnotify4

mkdir -p ~/.config/mailindicator
cp ~/soft/ubuntu-install/installation-22.04/data/configuration_backup/user/mailindicator/config.xml ~/.config/mailindicator/

The configuration loader returns an independent `Settings` object. Code using
the module can save that object with `config.save(settings)`. The XML format
is unchanged; mailbox connection settings are preserved when saving.
`use_proxy` accepts `True` or `False` (case-insensitive). When enabled,
configured proxy settings update the process environment; disabling it does
not remove proxy variables already present in the environment.
Configuration files saved by path are restricted to mode `0600` because they
can contain plaintext IMAP credentials. Callers providing an open stream must
secure it themselves.

## Tests

Run the offline unit tests from the repository root:

```sh
PYTHONPATH=src:test python3 -m unittest discover -s test -p 'test*.py'
```

The local IMAP TLS handshake test additionally requires the `openssl` command;
it is skipped if that command is unavailable.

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

Install the build tools and dependencies on the target Debian or Ubuntu release:

```sh
sudo apt install build-essential devscripts debhelper dh-python python3-setuptools \
    python3-gi python3-lxml python3-xdg python3-google-auth \
    python3-google-auth-oauthlib python3-oauthlib python3-requests
```

From the repository root, build the binary package:

```sh
debuild -us -uc -b
```

The build runs the offline unit tests and writes the `.deb` into the parent
directory. Inspect it with `dpkg-deb -I ../mailindicator_<version>_all.deb`,
then install it with `sudo apt install ../mailindicator_<version>_all.deb`.
Build in a clean environment for the target distribution when preparing a
release. Update both `VERSION` in `src/mailindicator/__init__.py` and
`debian/changelog` when changing the package version.
