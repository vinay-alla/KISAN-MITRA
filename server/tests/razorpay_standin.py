"""A local stand-in for the parts of Razorpay the server uses (orders, the payments of an order) and a maker of signed
webhooks and checkout answers. It follows Razorpay's public documentation as the server's author understood it; it is NOT Razorpay,
so passing tests against it say nothing about the real service."""
import base64
import hashlib
import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

KEY_ID, KEY_SECRET, WEBHOOK_SECRET = 'rzp_test_standin', 'standin_key_secret', 'standin_webhook_secret'


class _Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True


class StandInRazorpay:
    def start(self, port=0):
        self.orders, self.payments, self.requests = {}, {}, []
        self.fail_with = None            # set to an HTTP status to make every call fail
        self._n = 0
        self._lock = threading.Lock()
        stand = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _authorised(self):
                expected = 'Basic ' + base64.b64encode(f'{KEY_ID}:{KEY_SECRET}'.encode()).decode()
                return hmac.compare_digest(self.headers.get('Authorization', ''), expected)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
                stand.requests.append(('POST', self.path, body))
                if stand.fail_with:
                    return self._reply(stand.fail_with, {'error': {'description': 'stand-in failure'}})
                if not self._authorised():
                    return self._reply(401, {'error': {'description': 'Authentication failed'}})
                if self.path == '/v1/orders':
                    with stand._lock:
                        stand._n += 1
                        oid = f'order_standin{stand._n:04d}'
                    stand.orders[oid] = {'id': oid, 'amount': body['amount'], 'currency': body['currency'], 'receipt': body.get('receipt'), 'status': 'created'}
                    return self._reply(200, stand.orders[oid])
                self._reply(404, {'error': {'description': 'not found'}})

            def do_GET(self):
                stand.requests.append(('GET', self.path, None))
                if stand.fail_with:
                    return self._reply(stand.fail_with, {'error': {'description': 'stand-in failure'}})
                if not self._authorised():
                    return self._reply(401, {'error': {'description': 'Authentication failed'}})
                parts = self.path.strip('/').split('/')
                if len(parts) == 4 and parts[:2] == ['v1', 'orders'] and parts[3] == 'payments':
                    items = stand.payments.get(parts[2], [])
                    return self._reply(200, {'entity': 'collection', 'count': len(items), 'items': items})
                self._reply(404, {'error': {'description': 'not found'}})

        self.httpd = _Server(('127.0.0.1', port), Handler)
        self.url = f'http://127.0.0.1:{self.httpd.server_address[1]}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def config(self):
        return {'razorpay_key_id': KEY_ID, 'razorpay_key_secret': KEY_SECRET, 'razorpay_webhook_secret': WEBHOOK_SECRET, 'razorpay_base_url': self.url}

    # -- what a customer paying would cause -------------------------------------
    def capture(self, order_id, payment_id=None, amount=None, status='captured'):
        payment_id = payment_id or f'pay_{order_id[-8:]}'
        self.payments.setdefault(order_id, []).append({'id': payment_id, 'order_id': order_id, 'status': status, 'amount': amount or self.orders[order_id]['amount']})
        return payment_id

    @staticmethod
    def checkout_signature(order_id, payment_id, secret=KEY_SECRET):
        return hmac.new(secret.encode(), f'{order_id}|{payment_id}'.encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def webhook(event, order_id, payment_id, amount, event_id, secret=WEBHOOK_SECRET, status='captured', extra=None):
        """(raw body, headers) the way Razorpay would send them."""
        entity = {'id': payment_id, 'order_id': order_id, 'amount': amount, 'currency': 'INR', 'status': status, **(extra or {})}
        body = json.dumps({'entity': 'event', 'event': event, 'payload': {'payment': {'entity': entity}, 'order': {'entity': {'id': order_id}}}}).encode()
        sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return body, {'X-Razorpay-Signature': sig, 'X-Razorpay-Event-Id': event_id, 'Content-Type': 'application/json'}


if __name__ == '__main__':          # `python -m server.tests.razorpay_standin 8814`: for the browser tests, which run the server as a separate process
    import sys
    import time
    StandInRazorpay().start(int(sys.argv[1]))
    while True:
        time.sleep(3600)
