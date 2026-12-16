"""Local stand-ins for the Anthropic API, data.gov.in and a push service, so success responses can be
recorded without real keys and without sending anything outside this machine. Their answers are invented;
only the shapes of what the app returns are recorded."""
import json
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LIVE_RESOURCE = '9ef84268-d588-465a-a308-a864a43d0070'


def _tool_use(name, value, use_id='toolu_1'):
    return {'type': 'tool_use', 'id': use_id, 'name': name, 'input': value}


def claude_reply(body):
    names = [t['name'] for t in body.get('tools', [])]
    answer = {'stop_reason': 'tool_use'}
    if names == ['report_grade']:
        factor = {'score': 70, 'reason': 'stand-in reason'}
        answer['content'] = [_tool_use('report_grade', {
            'is_produce': True, 'crop_detected': 'Onion', 'summary': 'Stand-in summary.',
            'factors': {k: factor for k in ('colour', 'size', 'shape', 'defects', 'maturity', 'disease')}})]
    elif names == ['report_lot']:
        answer['content'] = [_tool_use('report_lot', {'crop': 'Onion', 'quantity': 20, 'unit': 'quintal', 'grade': 'Grade A',
                                                       'ready_date': None, 'location': 'Nashik'})]
    elif names == ['report_crop_health']:
        answer['content'] = [_tool_use('report_crop_health', {
            'is_plant': True, 'issue_id': 'unsure', 'issue': 'Stand-in issue', 'confidence': 'low', 'symptoms': ['Stand-in symptom'],
            'first_steps': ['Remove affected leaves'], 'kvk_advice': 'Ask your Krishi Vigyan Kendra.'})]
    elif isinstance(body['messages'][-1]['content'], str):          # the question: ask for two tools
        answer['content'] = [_tool_use('draft_lot', {'crop': 'Onion', 'quantity': 10, 'grade': 'Grade A'}, 'toolu_1'),
                             _tool_use('search_schemes', {'query': 'PM-KISAN eligibility'}, 'toolu_2')]
    else:                                                           # the tool results: answer
        answer = {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'Stand-in answer.'}]}
    return answer


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        if self.path == '/v1/messages':
            return self._send(200, claude_reply(json.loads(raw)))
        if self.path == '/v1/orders':                               # Razorpay: make an order
            made = json.loads(raw)
            return self._send(200, {'id': f'order_stand{secrets.token_hex(5)}', 'amount': made['amount'], 'currency': made['currency'], 'status': 'created'})
        self._send(201, {})                                         # a push message: accepted

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        if url.path == f'/resource/{LIVE_RESOURCE}':
            record = {'state': 'Maharashtra', 'market': 'Stand-in Market', 'commodity': 'Onion',
                      'arrival_date': '01/12/2026', 'modal_price': '1500'}
        else:
            record = {'Arrival_Date': query.get('filters[Arrival_Date]'), 'Modal_Price': '1500'}
        self._send(200, {'records': [record]})


def start():
    """Returns (server, base_url)."""
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f'http://127.0.0.1:{httpd.server_address[1]}'
