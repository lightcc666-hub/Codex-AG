"""Observer for isolated runs; counters do not replace the production Budget.

SQL text/blob payloads exclude SQLite internal page reads and integer metadata.
JSON output categories are exclusive; processing stages intentionally revisit
the same bytes and must not be described as one unique data-volume measure.
"""
from contextlib import contextmanager
import hashlib
import json
import sqlite3
import zlib


class Meter:
    def __init__(self):self.counts={};self.dumps_depth=0

    def add(self,key,size=0):
        self.counts[key+'_calls']=self.counts.get(key+'_calls',0)+1
        self.counts[key+'_bytes']=self.counts.get(key+'_bytes',0)+size

    def row(self,row):
        if row is not None:
            self.add('sql_row',sum(len(v) if isinstance(v,bytes) else len(v.encode()) if isinstance(v,str) else 0 for v in row))
        return row

    def connection(self,path):
        meter=self
        class Cursor(sqlite3.Cursor):
            def fetchone(self):return meter.row(super().fetchone())
            def fetchall(self):return [meter.row(r) for r in super().fetchall()]
            def fetchmany(self,*a):return [meter.row(r) for r in super().fetchmany(*a)]
            def __next__(self):return meter.row(super().__next__())
        class Connection(sqlite3.Connection):
            def execute(self,*a,**kw):
                meter.add('sql_query');return self.cursor(factory=Cursor).execute(*a,**kw)
        return sqlite3.connect(path,uri=True,factory=Connection)

    @contextmanager
    def observe(self):
        meter=self
        dumps,loads,iterate,sha,inflate=json.dumps,json.loads,json.JSONEncoder.iterencode,hashlib.sha256,zlib.decompressobj
        def dump(*a,**kw):
            meter.dumps_depth+=1
            try:value=dumps(*a,**kw)
            finally:meter.dumps_depth-=1
            meter.add('json_dumps',len(value.encode()));return value
        def load(value,*a,**kw):
            meter.add('json_loads',len(value.encode()) if isinstance(value,str) else len(value))
            return loads(value,*a,**kw)
        def iterencode(self,*a,**kw):
            # json.dumps uses this internally; count its output only in dump().
            direct=meter.dumps_depth==0
            if direct:meter.add('json_direct_iterencode')
            for part in iterate(self,*a,**kw):
                if direct:meter.counts['json_direct_iterencode_bytes']+=len(part.encode())
                yield part
        class Hash:
            def __init__(self,raw=b'',*a,**kw):
                meter.add('sha256',len(raw));self.actual=sha(raw,*a,**kw)
            def update(self,raw):meter.add('sha256_update',len(raw));return self.actual.update(raw)
            def copy(self):
                copied=object.__new__(Hash);copied.actual=self.actual.copy();return copied
            def __getattr__(self,key):return getattr(self.actual,key)
        class Inflate:
            def __init__(self,*a,**kw):self.actual=inflate(*a,**kw)
            def decompress(self,raw,*a,**kw):
                meter.add('zlib_input',len(raw));value=self.actual.decompress(raw,*a,**kw)
                meter.add('zlib_output',len(value));return value
            def flush(self,*a,**kw):
                value=self.actual.flush(*a,**kw);meter.add('zlib_flush',len(value));return value
            def __getattr__(self,key):return getattr(self.actual,key)
        json.dumps=dump;json.loads=load;json.JSONEncoder.iterencode=iterencode;hashlib.sha256=Hash;zlib.decompressobj=Inflate
        try:yield self
        finally:
            json.dumps=dumps;json.loads=loads;json.JSONEncoder.iterencode=iterate;hashlib.sha256=sha;zlib.decompressobj=inflate
