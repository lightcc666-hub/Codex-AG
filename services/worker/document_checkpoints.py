"""Lease-scoped API checkpoint transport; no worker database writes or retries."""
import json
import re
from typing import Callable
import httpx
from pydantic import ValidationError
from apps.api.document_diagnostics import DocumentDiagnostic, CODE_MESSAGES, CODE_HTTP_STATUS

MAX_ERROR_BYTES = 4096


class CheckpointFailure(RuntimeError):
    def __init__(self, diagnostic: DocumentDiagnostic):
        self.diagnostic = diagnostic
        super().__init__(diagnostic.code+': '+CODE_MESSAGES[diagnostic.code])


def _response_code(exc):
    # Never include response messages, URLs, headers or exception text. A code is
    # meaningful here only with its registered HTTP status and bounded envelope.
    try:
        content = exc.response.content
        if len(content)>MAX_ERROR_BYTES:
            return 'CHECKPOINT_API_REJECTED'
        body=json.loads(content)
        envelope=body.get('error',body.get('detail')) if isinstance(body,dict) else None
        code=envelope.get('code') if isinstance(envelope,dict) else None
        if isinstance(code,str) and CODE_HTTP_STATUS.get(code)==exc.response.status_code:
            return code
    except (ValueError,TypeError,AttributeError,RecursionError,httpx.ResponseNotRead):
        pass
    return 'CHECKPOINT_API_REJECTED'


class DocumentCheckpoints:
    def __init__(self, post: Callable, job: dict, worker: str, cancelled: Callable):
        self.post = post
        self.path = '/internal/jobs/' + job['id'] + '/document-checkpoints/'
        self.lease = {'worker_id': worker, 'attempt': job['attempt'], 'fence': job['fence']}
        self.cancelled = cancelled
        self.binding = None

    def _check(self):
        if self.cancelled():
            raise RuntimeError('DOCUMENT_CHECKPOINT_CANCELLED: 取消或租约不可确认，保留检查点')

    def _request(self, operation, payload, *, unit_key=None):
        try:
            return self.post(self.path+operation,payload)
        except httpx.HTTPStatusError as exc:
            code=_response_code(exc)
        except httpx.TransportError:
            code='CHECKPOINT_TRANSPORT_UNKNOWN'
        # Leaving the exception handler drops the sensitive chained transport
        # exception; this object contains only the allowlisted observation.
        diagnostic=DocumentDiagnostic(stage='CHECKPOINT_READ' if operation=='read' else 'CHECKPOINT_WRITE',
                                      unit_key=unit_key, binding_sha256=self.binding, code=code)
        raise CheckpointFailure(diagnostic) from None

    def load(self):
        self._check()
        self.binding = None
        response = self._request('read', self.lease)
        if (not isinstance(response,dict) or not isinstance(response.get('binding_sha256'),str)
                or not re.fullmatch(r'[a-f0-9]{64}',response['binding_sha256'])
                or not isinstance(response.get('entries'),dict)):
            raise RuntimeError('DOCUMENT_CHECKPOINT_RESPONSE_INVALID')
        self.binding = response['binding_sha256']
        return response['entries']

    def save(self, unit_key, data):
        self._check()
        if self.binding is None:
            raise RuntimeError('DOCUMENT_CHECKPOINT_NOT_INITIALIZED')
        try:
            DocumentDiagnostic(stage='CHECKPOINT_WRITE',unit_key=unit_key,
                               binding_sha256=self.binding,code='CHECKPOINT_TRANSPORT_UNKNOWN')
        except ValidationError:
            raise RuntimeError('DOCUMENT_CHECKPOINT_LOCAL_CONTEXT_INVALID') from None
        # No blind retry: reconcile durable state on an explicitly authorized attempt.
        return self._request('write', {
            **self.lease, 'binding_sha256': self.binding,
            'unit_key': unit_key, 'data': data,
        }, unit_key=unit_key)
