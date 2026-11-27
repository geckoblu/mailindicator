import os
import ssl
import unittest
from urllib.request import urlopen


@unittest.skipUnless(
    os.environ.get('MAILINDICATOR_INTEGRATION') == '1'
    and os.environ.get('MAILINDICATOR_TLS_URL'),
    'Set MAILINDICATOR_INTEGRATION=1 and MAILINDICATOR_TLS_URL '
    'to run TLS integration tests')
class TestTlsIntegration(unittest.TestCase):

    def test_certificate_verification(self):
        context = ssl.create_default_context(
            cafile=os.environ.get('MAILINDICATOR_CA_FILE'))
        with urlopen(os.environ['MAILINDICATOR_TLS_URL'], context=context) as response:
            self.assertLess(response.status, 400)
