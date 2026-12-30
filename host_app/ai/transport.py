"""Fixed-origin MAP HTTPS transport. No proxy or redirect handling."""
from dataclasses import dataclass
import http.client
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit

from .gate import MODELS_PATH, REVIEW_PATH
from .types import AIError, MAP_ORIGIN, MAX_RESPONSE


@dataclass(frozen=True, repr=False)
class Response:
    status: int
    body: bytes
    retry_after: str = ''


class Transport:
    def _connection(self, timeout):
        return http.client.HTTPSConnection(urlsplit(MAP_ORIGIN).hostname,
                                           context=ssl.create_default_context(), timeout=timeout)

    def request(self, path, body, job, authorize, timeout):
        if (path, body is None) not in ((MODELS_PATH, True), (REVIEW_PATH, False)):
            raise AIError('invalid')
        job.check()
        deadline = time.monotonic() + timeout
        conn = self._connection(min(5, timeout))
        done = threading.Event()
        sock = None

        def interrupt():
            # The socket can also be owned by an HTTPResponse after a close header.
            while not done.wait(0.15):
                if job.cancel.is_set() or time.monotonic() >= deadline:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return

        try:
            job.check()
            conn.connect()
            sock = conn.sock
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AIError('timeout')
            sock.settimeout(remaining)
            threading.Thread(target=interrupt, name='map-deadline', daemon=True).start()
            # Check authority again after the potentially slow DNS + TLS handshake.
            key = authorize()
            job.check()
            headers = {'Authorization': 'Bearer ' + key, 'Accept': 'application/json',
                       'Connection': 'close'}
            if body is not None:
                headers['Content-Type'] = 'application/json'
            conn.request('GET' if body is None else 'POST', path, body=body, headers=headers)
            with conn.getresponse() as result:
                job.check()
                if result.status != 200:
                    return Response(result.status, b'', result.getheader('Retry-After') or '')
                if result.length is not None and result.length > MAX_RESPONSE:
                    raise AIError('too_large')
                raw = result.read(MAX_RESPONSE + 1)
                job.check()
                if time.monotonic() >= deadline:
                    raise AIError('timeout')
                if len(raw) > MAX_RESPONSE:
                    raise AIError('too_large')
                if result.length:
                    raise AIError('invalid_response')
                return Response(result.status, raw)
        except (OSError, http.client.HTTPException) as exc:
            job.check()
            if isinstance(exc, TimeoutError) or time.monotonic() >= deadline:
                raise AIError('timeout') from None
            raise AIError('network') from None
        finally:
            done.set()
            conn.close()
