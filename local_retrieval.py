"""Local embedding retrieval; scores are suggestions, not source verification.

The SQLite cache contains only source/chunk hashes and embedding vectors; it does
not store passage or query text. Local embeddings may themselves reveal information.
"""
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import time
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from source_bundle import SourceDocument, Passage

MODEL='embeddinggemma:300m'
TAGS='http://127.0.0.1:11434/api/tags'
EMBED='http://127.0.0.1:11434/api/embed'
DEFAULT_CACHE=Path(__file__).resolve().parent/'.cache'/'retrieval.sqlite3'
PIPELINE='gemma-document-query-v1'
MAX_CHUNKS=512
MAX_DIMENSIONS=4096
MAX_RESPONSE_BYTES=6_000_000
MAX_CACHE_ENTRY_BYTES=64_000_000
MAX_TOTAL_SECONDS=180
MAX_BATCH=16
_TABLE=('CREATE TABLE entries (cache_key TEXT PRIMARY KEY, metadata TEXT NOT NULL, '
        'chunk_ids TEXT NOT NULL, dimensions INTEGER NOT NULL, vectors TEXT NOT NULL, vector_sha256 TEXT NOT NULL)')
_CACHE_ERROR='Retrieval cache is invalid or incomplete; move or delete the cache file and rebuild it.'


@dataclass(frozen=True)
class SearchHit:
    passage: Passage
    score: float


@dataclass(frozen=True)
class RetrievalIndex:
    source: SourceDocument
    model: str
    digest: str
    dimensions: int
    vectors: tuple[tuple[float,...],...]
    cache_hit: bool


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl): return None


def _json(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False)


def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError('Duplicate fields in local model response.')
        result[key]=value
    return result


def _request(url,*,payload=None,deadline):
    remaining=deadline-time.monotonic()
    if remaining<=0: raise ValueError('Local embedding operation timed out.')
    data=None if payload is None else _json(payload).encode('utf-8')
    request=Request(url,data=data,headers={'Content-Type':'application/json'} if data is not None else {},
                    method='POST' if data is not None else 'GET')
    opener=build_opener(ProxyHandler({}),_NoRedirect())
    try:
        with opener.open(request,timeout=min(60,remaining)) as response:
            if response.status!=200: raise ValueError('The local embedding service returned an error.')
            raw=response.read(MAX_RESPONSE_BYTES+1)
        if time.monotonic()>deadline: raise ValueError('Local embedding operation timed out.')
        if len(raw)>MAX_RESPONSE_BYTES: raise ValueError('The local embedding response was too large.')
        return json.loads(raw,object_pairs_hook=_pairs,
                          parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Invalid number.')))
    except (URLError,OSError,TimeoutError):
        raise ValueError('Could not reach local Ollama. Start it and retry.') from None
    except (json.JSONDecodeError,UnicodeDecodeError,RecursionError):
        raise ValueError('The local embedding service returned invalid JSON.') from None


def _tag(model,deadline):
    if model!=MODEL:
        raise ValueError('This retrieval client supports only the local embeddinggemma:300m model.')
    body=_request(TAGS,deadline=deadline)
    if not isinstance(body,dict) or not isinstance(body.get('models'),list):
        raise ValueError('The local model list is invalid.')
    found=[entry for entry in body['models'] if isinstance(entry,dict) and entry.get('name')==model]
    if len(found)!=1:
        raise ValueError('The local embedding model is missing. Install it with: ollama pull '+model)
    digest=found[0].get('digest')
    if not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest):
        raise ValueError('The installed local model has no valid digest.')
    return digest


def _normalize(vector,dimensions=None):
    if not isinstance(vector,(list,tuple)) or not 1<=len(vector)<=MAX_DIMENSIONS:
        raise ValueError('The local model returned an invalid embedding dimension.')
    if dimensions is not None and len(vector)!=dimensions: raise ValueError('Embedding dimensions do not match.')
    try:
        if any(type(x) not in (int,float) or not math.isfinite(x) for x in vector):
            raise ValueError('The local model returned an invalid embedding value.')
        norm=math.hypot(*vector)
    except OverflowError:
        raise ValueError('The local model returned an invalid embedding value.') from None
    if not math.isfinite(norm) or norm<=0: raise ValueError('The local model returned an invalid zero or nonfinite embedding.')
    normalized=tuple(float(value/norm) for value in vector)
    if not all(math.isfinite(v) for v in normalized): raise ValueError('The local model returned an invalid embedding.')
    return normalized


def _embed(model,inputs,deadline):
    if not 1<=len(inputs)<=MAX_BATCH: raise ValueError('Invalid embedding batch size.')
    body=_request(EMBED,payload={'model':model,'input':inputs,'truncate':False},deadline=deadline)
    if not isinstance(body,dict) or body.get('model')!=model or not isinstance(body.get('embeddings'),list) or len(body['embeddings'])!=len(inputs):
        raise ValueError('The local embedding response has an unexpected model or count.')
    return [_normalize(vector) for vector in body['embeddings']]


def _identity(source,model,digest):
    if not isinstance(source,SourceDocument): raise ValueError('Select a page-aware source document first.')
    if (not isinstance(source.document_sha256,str) or not re.fullmatch(r'[0-9a-f]{64}',source.document_sha256) or
        type(source.page_count) is not int or not 1<=source.page_count<=1000 or
        not isinstance(source.pages,tuple) or len(source.pages)!=source.page_count or
        not isinstance(source.library_version,str) or not source.library_version or len(source.library_version)>100 or
        not isinstance(source.extraction_policy,str) or not source.extraction_policy or len(source.extraction_policy)>200 or
        type(source.chunk_size) is not int or not 1<=source.chunk_size<=10000 or
        type(source.overlap) is not int or not 0<=source.overlap<source.chunk_size or
        not isinstance(source.chunks,tuple)):
        raise ValueError('Source metadata is invalid.')
    if not 1<=len(source.chunks)<=MAX_CHUNKS:
        raise ValueError('Embedding retrieval supports 1 to 512 passages; adjust chunking or select a shorter paper.')
    expected=[];page_hashes=[];total=0;step=source.chunk_size-source.overlap
    for page_number,page in enumerate(source.pages,1):
        if not isinstance(page,str): raise ValueError('Source page text is invalid.')
        total+=len(page)
        if total>2_000_000: raise ValueError('Source text exceeds its size limit.')
        page_hashes.append(hashlib.sha256(page.encode('utf-8')).hexdigest())
        for start in range(0,len(page),step):
            end=min(start+source.chunk_size,len(page)); text=page[start:end]
            content_hash=hashlib.sha256(text.encode('utf-8')).hexdigest()
            ident=[source.document_sha256,source.extraction_policy,source.library_version,page_number,start,end,content_hash]
            chunk_id=hashlib.sha256(json.dumps(ident,ensure_ascii=True,separators=(',',':')).encode('utf-8')).hexdigest()
            expected.append((chunk_id,page_number,start,end,text))
            if len(expected)>MAX_CHUNKS: raise ValueError('Embedding retrieval supports at most 512 passages; adjust chunking.')
            if end==len(page): break
    if len(expected)!=len(source.chunks): raise ValueError('Source passages are incomplete or out of order.')
    for chunk,want in zip(source.chunks,expected):
        if (not isinstance(chunk,Passage) or any(type(v) is not int for v in (chunk.page,chunk.start,chunk.end)) or
            (chunk.chunk_id,chunk.page,chunk.start,chunk.end,chunk.text)!=want):
            raise ValueError('Source passage or ordering does not match the extracted pages.')
    metadata={'pipeline':PIPELINE,'model':model,'digest':digest,'document_sha256':source.document_sha256,
              'page_count':source.page_count,'library_version':source.library_version,
              'extraction_policy':source.extraction_policy,'chunk_size':source.chunk_size,'overlap':source.overlap,
              'page_sha256':page_hashes,'chunk_ids':[x.chunk_id for x in source.chunks]}
    return metadata,hashlib.sha256(_json(metadata).encode('utf-8')).hexdigest()


def _not_link(path):
    if path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction()):
        raise ValueError('The retrieval cache path cannot be a link.')


def _open_cache(path):
    path=Path(path);_not_link(path);_not_link(path.parent);path.parent.mkdir(parents=True,exist_ok=True);_not_link(path.parent)
    try:
        with path.open('xb'): created=True
    except FileExistsError: created=False
    try:
        db=sqlite3.connect(path.resolve().as_uri()+'?mode=rw',uri=True,timeout=5,isolation_level=None)
        db.execute('PRAGMA synchronous=FULL')
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,MAX_CACHE_ENTRY_BYTES+1_000_000)
        if created:
            db.execute('BEGIN IMMEDIATE')
            try: db.execute(_TABLE);db.execute('PRAGMA user_version=1');db.execute('COMMIT')
            except Exception: db.execute('ROLLBACK');raise
        if db.execute('PRAGMA user_version').fetchone()[0]!=1 or db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()!=[('entries',_TABLE)]:
            raise ValueError(_CACHE_ERROR)
        return db
    except (sqlite3.DatabaseError,ValueError):
        if 'db' in locals(): db.close()
        raise ValueError(_CACHE_ERROR) from None


def _load(db,key,metadata):
    try:
        row=db.execute('SELECT metadata,chunk_ids,dimensions,vectors,vector_sha256 FROM entries WHERE cache_key=?',(key,)).fetchone()
        if row is None: return None
        saved_meta,ids,dimensions,raw,checksum=row
        if (saved_meta!=_json(metadata) or ids!=_json(metadata['chunk_ids']) or
            type(dimensions) is not int or not 1<=dimensions<=MAX_DIMENSIONS or
            not isinstance(raw,str) or len(raw.encode('utf-8'))>MAX_CACHE_ENTRY_BYTES or
            not isinstance(checksum,str) or hashlib.sha256(raw.encode('utf-8')).hexdigest()!=checksum):
            raise ValueError(_CACHE_ERROR)
        values=json.loads(raw,parse_constant=lambda _:(_ for _ in ()).throw(ValueError(_CACHE_ERROR)))
        if not isinstance(values,list) or len(values)!=len(metadata['chunk_ids']): raise ValueError(_CACHE_ERROR)
        result=[]
        for value in values:
            normalized=_normalize(value,dimensions)
            if not math.isclose(math.hypot(*value),1.0,rel_tol=1e-9,abs_tol=1e-9): raise ValueError(_CACHE_ERROR)
            result.append(normalized)
        return tuple(result)
    except (sqlite3.DatabaseError,ValueError,TypeError,RecursionError):
        raise ValueError(_CACHE_ERROR) from None


def build_index(source,cache_path=DEFAULT_CACHE,model=MODEL):
    """Build/reuse a bounded local index. No download or cloud fallback."""
    deadline=time.monotonic()+MAX_TOTAL_SECONDS
    # Validate source before starting a model request or opening a cache.
    _identity(source,model,'0'*64)
    digest=_tag(model,deadline)
    metadata,key=_identity(source,model,digest)
    with closing(_open_cache(cache_path)) as db:
        vectors=_load(db,key,metadata)
        cache_hit=vectors is not None
        if vectors is None:
            output=[];dimensions=None
            for start in range(0,len(source.chunks),MAX_BATCH):
                batch=['title: none | text: '+chunk.text for chunk in source.chunks[start:start+MAX_BATCH]]
                for vector in _embed(model,batch,deadline):
                    if dimensions is None: dimensions=len(vector)
                    if len(vector)!=dimensions: raise ValueError('Embedding dimensions do not match across batches.')
                    output.append(vector)
            if _tag(model,deadline)!=digest: raise ValueError('The local embedding model changed while indexing; retry.')
            raw=_json(output)
            if len(raw.encode('utf-8'))>MAX_CACHE_ENTRY_BYTES: raise ValueError('Embedding index exceeds the cache size limit.')
            checksum=hashlib.sha256(raw.encode('utf-8')).hexdigest()
            try:
                db.execute('BEGIN IMMEDIATE')
                db.execute('INSERT OR IGNORE INTO entries VALUES(?,?,?,?,?,?)',(key,_json(metadata),_json(metadata['chunk_ids']),dimensions,raw,checksum))
                stored=_load(db,key,metadata)
                if stored is None: raise ValueError(_CACHE_ERROR)
                if _tag(model,deadline)!=digest: raise ValueError('The local embedding model changed while indexing; retry.')
                db.execute('COMMIT')
            except sqlite3.DatabaseError:
                if db.in_transaction: db.execute('ROLLBACK')
                raise ValueError(_CACHE_ERROR) from None
            except Exception:
                if db.in_transaction: db.execute('ROLLBACK')
                raise
            vectors=stored
        elif _tag(model,deadline)!=digest: raise ValueError('The local embedding model changed while indexing; retry.')
    return RetrievalIndex(source,model,digest,len(vectors[0]),vectors,cache_hit)


def search_many(index,queries,limit=5):
    """Rank up to 16 explicit queries in one local request; save no query text."""
    if not isinstance(index,RetrievalIndex): raise ValueError('Build a local retrieval index first.')
    if (not isinstance(queries,(tuple,list)) or not 1<=len(queries)<=MAX_BATCH or
        any(not isinstance(query,str) or not query.strip() or len(query)>500 for query in queries)):
        raise ValueError('Enter 1 to 16 search queries of 1 to 500 characters each.')
    if type(limit) is not int or not 1<=limit<=20: raise ValueError('Choose 1 to 20 results.')
    _identity(index.source,index.model,index.digest)
    if type(index.dimensions) is not int or not 1<=index.dimensions<=MAX_DIMENSIONS or len(index.vectors)!=len(index.source.chunks):
        raise ValueError('The retrieval index is invalid; rebuild it.')
    vectors=[]
    for vector in index.vectors:
        normalized=_normalize(vector,index.dimensions)
        if not math.isclose(math.hypot(*vector),1.0,rel_tol=1e-9,abs_tol=1e-9): raise ValueError('The retrieval index is invalid; rebuild it.')
        vectors.append(normalized)
    deadline=time.monotonic()+MAX_TOTAL_SECONDS
    if _tag(index.model,deadline)!=index.digest: raise ValueError('The local embedding model changed; rebuild the index.')
    query_vectors=_embed(index.model,['task: search result | query: '+query for query in queries],deadline)
    if any(len(vector)!=index.dimensions for vector in query_vectors):
        raise ValueError('Query and index embedding dimensions differ.')
    if _tag(index.model,deadline)!=index.digest: raise ValueError('The local embedding model changed while searching; retry.')
    results=[]
    for query_vector in query_vectors:
        scores=[(math.fsum(a*b for a,b in zip(vector,query_vector)),i) for i,vector in enumerate(vectors)]
        scores.sort(key=lambda item:(-item[0],item[1]))
        results.append(tuple(SearchHit(index.source.chunks[i],score) for score,i in scores[:limit]))
    return tuple(results)


def search(index,query,limit=5):
    """Return deterministic cosine-ranked original passages; no query is saved."""
    return search_many(index,(query,),limit=limit)[0]
