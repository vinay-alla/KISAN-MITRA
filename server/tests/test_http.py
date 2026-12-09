"""The HTTP layer: body length checks and which address a request is counted against."""
import http.client
import json
import socket
import unittest

from server.tests.helpers import ApiTestCase


class RawRequests(ApiTestCase):
    def send(self, request: bytes) -> bytes:
        """Send bytes as they are and return everything the server answers before it closes or goes quiet."""
        with socket.create_connection(self.httpd.server_address[:2], timeout=5) as s:
            s.sendall(request)
            received = b''
            try:
                while chunk := s.recv(65536):
                    received += chunk
            except (socket.timeout, ConnectionError):
                pass
        return received


class BodyLength(RawRequests):
    cfg_overrides = {'max_body': 200}

    def register_with_length(self, declared, phone):
        body = json.dumps({'role': 'farmer', 'fullName': 'Long Body', 'phone': phone, 'password': 'secret1', 'village': 'x' * 300})
        return self.send((f'POST /api/auth/register HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n'
                          f'Content-Length: {declared}\r\nConnection: close\r\n\r\n{body}').encode())

    def accounts(self, phone):
        return self.httpd.app.db.one('SELECT COUNT(*) AS n FROM users WHERE phone = ?', (phone,))['n']

    def test_a_length_that_is_not_a_plain_number_is_refused_before_anything_runs(self):
        for i, declared in enumerate(('-1', '-400', 'abc', '1.5', '+10', '0x10', '1_0')):
            with self.subTest(declared=declared):
                phone = f'900000010{i}'
                answer = self.register_with_length(declared, phone)
                self.assertTrue(answer.startswith(b'HTTP/1.1 400 '), answer[:80])
                self.assertIn(b'invalid_content_length', answer)
                self.assertEqual(answer.count(b'HTTP/1.1 '), 1)          # the body is not read as a second request
                self.assertEqual(self.accounts(phone), 0)

    def test_two_different_lengths_are_refused(self):
        answer = self.send(b'POST /api/auth/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n'
                           b'Content-Length: 2\r\nContent-Length: 20\r\nConnection: close\r\n\r\n{}')
        self.assertIn(b'invalid_content_length', answer)

    def test_a_body_on_a_page_request_closes_the_connection(self):
        hidden = b'GET /api/health HTTP/1.1\r\nHost: x\r\n\r\n'
        for line in (b'GET /manifest.json', b'OPTIONS /api/health'):
            with self.subTest(line=line):
                answer = self.send(line + b' HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n' % len(hidden) + hidden)
                self.assertEqual(answer.count(b'HTTP/1.1 '), 1, answer[:200])

    def test_a_chunked_body_is_refused_and_cannot_hide_a_second_request(self):
        hidden = b'GET /api/health HTTP/1.1\r\nHost: x\r\n\r\n'
        answer = self.send(b'POST /api/auth/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n'
                           b'Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n' + hidden)
        self.assertTrue(answer.startswith(b'HTTP/1.1 411 '), answer[:80])
        self.assertIn(b'length_required', answer)
        self.assertEqual(answer.count(b'HTTP/1.1 '), 1, answer)

    def test_the_size_limit_still_applies(self):
        conn = http.client.HTTPConnection(*self.httpd.server_address[:2], timeout=5)
        self.addCleanup(conn.close)
        conn.putrequest('POST', '/api/auth/login')
        conn.putheader('Content-Type', 'application/json')
        conn.putheader('Content-Length', '201')
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 413)


class AddressCase(RawRequests):
    """Signs in and reads back the address the server stored for that session."""
    def address_seen(self, *header_lines):
        if not hasattr(type(self), '_account'):
            type(self)._account = self.register('farmer')[2]
        body = json.dumps({'phone': self._account['phone'], 'password': 'secret1'})
        head = ''.join(f'{line}\r\n' for line in header_lines)
        answer = self.send((f'POST /api/auth/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n{head}'
                            f'Content-Length: {len(body)}\r\nConnection: close\r\n\r\n{body}').encode())
        self.assertTrue(answer.startswith(b'HTTP/1.1 200 '), answer[:200])
        return self.httpd.app.db.one('SELECT ip FROM sessions ORDER BY created_at DESC LIMIT 1')['ip']


class NoProxy(AddressCase):
    def test_forwarding_headers_are_ignored(self):
        self.assertEqual(self.address_seen('X-Forwarded-For: 203.0.113.9', 'CF-Connecting-IP: 203.0.113.8'), '127.0.0.1')


class OneProxy(AddressCase):
    cfg_overrides = {'trust_proxy': True}

    def test_the_address_the_proxy_added_is_used_not_the_one_the_caller_wrote(self):
        self.assertEqual(self.address_seen('X-Forwarded-For: 198.51.100.7'), '198.51.100.7')
        self.assertEqual(self.address_seen('X-Forwarded-For: 1.2.3.4, 198.51.100.7'), '198.51.100.7')
        self.assertEqual(self.address_seen('X-Forwarded-For: 1.2.3.4', 'X-Forwarded-For: 198.51.100.7'), '198.51.100.7')

    def test_without_the_header_the_connection_address_is_used(self):
        self.assertEqual(self.address_seen(), '127.0.0.1')
        self.assertEqual(self.address_seen('X-Forwarded-For: 1.2.3.4, '), '127.0.0.1')

    def test_changing_the_forged_part_does_not_escape_the_login_limit(self):
        account = self.register('farmer')[2]
        codes = []
        for n in range(8):
            codes.append(self.call('POST', '/api/auth/login', {'phone': account['phone'], 'password': 'wrong-password'},
                                   headers={'X-Forwarded-For': f'10.0.0.{n}, 198.51.100.20'})[0])
        self.assertEqual(codes, [401] * 5 + [429] * 3)


class TwoProxies(AddressCase):
    cfg_overrides = {'trust_proxy': True, 'proxy_hops': 2}

    def test_the_entry_two_from_the_end_is_used(self):
        self.assertEqual(self.address_seen('X-Forwarded-For: 1.2.3.4, 198.51.100.7, 10.0.0.1'), '198.51.100.7')

    def test_a_chain_that_is_too_short_is_not_trusted(self):
        self.assertEqual(self.address_seen('X-Forwarded-For: 1.2.3.4'), '127.0.0.1')


class NamedHeader(AddressCase):
    cfg_overrides = {'trust_proxy': True, 'client_ip_header': 'CF-Connecting-IP'}

    def test_only_the_named_header_counts(self):
        self.assertEqual(self.address_seen('CF-Connecting-IP: 198.51.100.7', 'X-Forwarded-For: 1.2.3.4'), '198.51.100.7')
        self.assertEqual(self.address_seen('X-Forwarded-For: 1.2.3.4'), '127.0.0.1')


if __name__ == '__main__':
    unittest.main()
