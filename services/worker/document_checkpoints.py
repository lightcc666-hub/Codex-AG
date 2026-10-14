"""Lease-scoped API checkpoint transport; no worker database writes."""
from typing import Callable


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

    def load(self):
        self._check()
        response = self.post(self.path + 'read', self.lease)
        self.binding = response['binding_sha256']
        return response['entries']

    def save(self, unit_key, data):
        self._check()
        if self.binding is None:
            raise RuntimeError('DOCUMENT_CHECKPOINT_NOT_INITIALIZED')
        # No blind transport retry: ambiguous intent/result writes are reconciled
        # by reading durable state on the next explicitly authorized attempt.
        return self.post(self.path + 'write', {
            **self.lease, 'binding_sha256': self.binding,
            'unit_key': unit_key, 'data': data,
        })
