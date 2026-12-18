# Mailindicator

Mailindicator is a lightweight desktop application that monitors Gmail,
IMAP/STARTTLS/SSL mailboxes, and local Unix mbox mailboxes. It shows the
mailbox status in the desktop notification area, sends desktop notifications
for new messages, and reports connection or authentication errors.

## Requirements

- Debian or Ubuntu
- Python 3
- GTK 3
- Desktop notification support
- Network access for Gmail and IMAP mailboxes

## Installation

Install the application and its dependencies:

```sh
sudo apt install python3-lxml python3-xdg python3-google-auth \
  python3-google-auth-oauthlib python3-oauthlib python3-requests \
  python3-gi gir1.2-gtk-3.0 gir1.2-notify-0.7 libnotify4
```

To install the complete application from this source tree, build and install
its Debian package:

```sh
sudo apt install build-essential devscripts debhelper dh-python python3-setuptools
debuild -us -uc -b
sudo apt install ../mailindicator_<version>_all.deb
```

Replace `<version>` with the version shown by:

```sh
dpkg-deb -I ../mailindicator_<version>_all.deb
```

Mailindicator may be launched from the application menu or by running:

```sh
mailindicator
```

The desktop autostart entry starts it quietly in graphical sessions.

## Configure Mailboxes

Mailindicator reads its configuration from:

```text
$XDG_CONFIG_HOME/mailindicator/config.xml
```

When `XDG_CONFIG_HOME` is not set, this is normally:

```text
~/.config/mailindicator/config.xml
```

Create the directory and file if necessary. The file is a regular XML document:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<mailindicator version="1.0">
  <global>
    <proxy use_proxy="false">
      <http_proxy></http_proxy>
      <https_proxy></https_proxy>
    </proxy>
  </global>

  <mailboxes>
    <!-- Add one mailbox element for each account. -->
  </mailboxes>
</mailindicator>
```

Each mailbox uses `typ`, `label`, and `sleep_time`:

- `typ`: mailbox implementation
- `label`: name shown in the tray tooltip and notifications
- `sleep_time`: interval between checks, in seconds

Mailindicator exits without opening a tray icon if no mailbox is configured.

### Gmail

Use `GMAILFEED` and provide the Gmail address:

```xml
<mailbox typ="GMAILFEED"
         label="Personal"
         sleep_time="300"
         mailbox="person@example.com"/>
```

At first use, Mailindicator opens a browser page for Google authorization. A
read-only Gmail scope is requested, and the refresh token is stored in private
XDG state storage:

```text
$XDG_STATE_HOME/mailindicator/refresh_token
```

Normally this is:

```text
~/.local/state/mailindicator/refresh_token
```

The authorization browser callback is handled on a loopback address.

### IMAP

Use `typ="IMAP"` for plain IMAP, implicit TLS/SSL, or STARTTLS:

```xml
<mailbox typ="IMAP"
         label="Work"
         sleep_time="60"
         username="user@example.com"
         userpassword="password"
         host="imap.example.com"
         security="SSL/TLS"
         port="993"/>
```

Supported `security` values are:

- `NONE`: plain IMAP; defaults to port 143
- `STARTTLS`: STARTTLS with certificate and hostname verification; defaults to
  port 143
- `SSL/TLS`: implicit TLS; defaults to port 993

You may specify a custom `port`. Mailindicator searches for `UNSEEN` messages
and does not mark messages as read on the server.

The password is stored in the XML configuration file. Keep
`~/.config/mailindicator/config.xml` private and do not share it.

### Local mbox mailbox

Use `typ="LOCALMBOX"` for a Unix mbox file:

```xml
<mailbox typ="LOCALMBOX"
         label="System Mail"
         sleep_time="60"
         mboxpath="/var/spool/mail/username"/>
```

The account running Mailindicator must have permission to read the file.

### Proxy

To apply HTTP and HTTPS proxy settings, set `use_proxy="true"` and enter the
proxy URLs:

```xml
<global>
  <proxy use_proxy="true">
    <http_proxy>http://proxy.example.com:3128</http_proxy>
    <https_proxy>http://proxy.example.com:3128</https_proxy>
  </proxy>
</global>
```

The application sets the standard `http_proxy` and `https_proxy` environment
variables while loading the configuration.

## Using the Notification Area Icon

- A normal icon means there are no unread messages or ignored errors.
- A new-mail icon means at least one mailbox has unread messages.
- A red icon means one or more mailbox checks reported an error.
- Left-click: acknowledge currently shown new mail or ignore the currently
  shown error.
- Right-click: open the menu.

The right-click menu provides:

- **Refresh**: check all configured mailboxes immediately
- **About**: display version and license information
- **Quit**: stop Mailindicator

Desktop notifications include the mailbox label, sender, subject, and sent
date. A notification is sent once per message while the application is running;
acknowledging a mailbox with a left-click prevents that message from being
counted again in the current session.

## Command-Line Options

```sh
mailindicator [--debug] [--quiet] [--file FILE]
```

- `-d`, `--debug`: show debug messages
- `-q`, `--quiet`: suppress non-error console messages
- `-f FILE`, `--file FILE`: use another configuration file
- `-h`, `--help`: show command-line help

For example:

```sh
mailindicator --debug --file /path/to/config.xml
```

## Troubleshooting

Start with debug logging to see connection and configuration failures:

```sh
mailindicator --debug
```

### No tray icon appears

- Confirm that at least one mailbox is configured.
- Run Mailindicator from a terminal and check the output.
- Confirm that your desktop environment supports GTK 3 status icons.

### Gmail authorization fails

- Allow the browser to open and complete Google authorization.
- Do not close the browser or application during the authorization timeout.
- Remove the refresh token file and restart Mailindicator if Google authorization
  needs to be performed again.

### IMAP authentication or TLS fails

- Verify the username, password, host, and port.
- Use `STARTTLS` or `SSL/TLS` for a server that requires encrypted transport.
- Confirm that the server certificate is valid and that the system CA
  certificates are installed.
- Check that the account permits IMAP access and password authentication.

## Tests

Run the offline unit tests from the repository root:

```sh
PYTHONPATH=src:test python3 -m unittest discover -s test -p 'test*.py'
```

The local IMAP TLS handshake test is included in the integration suite and
requires the `openssl` command.

## Building a Debian Package

Install the build tools and package dependencies:

```sh
sudo apt install build-essential devscripts debhelper dh-python \
  python3-setuptools python3-gi python3-lxml python3-xdg \
  python3-google-auth python3-google-auth-oauthlib python3-oauthlib \
  python3-requests
```

Build the package from the repository root:

```sh
debuild -us -uc -b
```
