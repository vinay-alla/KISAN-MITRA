"""uvicorn's HTTP protocol, with one change: a request its parser refuses is answered in the API's JSON error shape.

The old server answered a malformed or doubled Content-Length with `400 invalid_content_length` and closed the
connection. uvicorn's parser (httptools, or h11 without it) now refuses such requests before the application sees
them, and answers plain text. Status, closed connection and "the body is not read as a second request" are the same;
this only puts the error code back in the body. Uses uvicorn internals (`send_400_response`), so uvicorn is pinned to
a minor version in requirements.txt and the HTTP tests check the answer.
"""
import json

try:
    from uvicorn.protocols.http.httptools_impl import HttpToolsProtocol as _Base
except ImportError:         # no httptools: fall back to the pure-Python parser
    from uvicorn.protocols.http.h11_impl import H11Protocol as _Base


def refusal(last_bytes: bytes) -> dict:
    """The JSON error for a request the parser would not accept. `last_bytes` is what it was last given."""
    if b'content-length' in last_bytes.lower():
        return {'code': 'invalid_content_length', 'message': 'Content-Length must be a whole number of bytes.'}
    return {'code': 'bad_request', 'message': 'The request could not be understood.'}


class Protocol(_Base):
    _last_bytes = b''

    def data_received(self, data: bytes) -> None:
        self._last_bytes = data
        super().data_received(data)

    def send_400_response(self, msg: str) -> None:
        body = json.dumps({'error': refusal(self._last_bytes)}).encode()
        head = [b'HTTP/1.1 400 Bad Request\r\n']
        for name, value in self.server_state.default_headers:
            head.append(name + b': ' + value + b'\r\n')
        head += [b'content-type: application/json; charset=utf-8\r\n', b'cache-control: no-store\r\n',
                 b'content-length: ' + str(len(body)).encode('ascii') + b'\r\n', b'connection: close\r\n\r\n']
        self.transport.write(b''.join(head) + body)
        self.transport.close()
