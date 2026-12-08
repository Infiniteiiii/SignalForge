"""Bounded, page-local source passages for human evidence review.

Passage ranking is lexical and deterministic; matching does not establish
that a claim is supported. Hashes detect changes, not document authenticity.
"""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from paper_reader import extract_pages_from_bytes

POLICY='pymupdf-text-sort-strip-v1'
MAX_PDF_BYTES=50*1024*1024
MAX_PAGES=1000
MAX_TEXT_CHARS=2_000_000
MAX_CHUNKS=5000
MAX_CHUNK_SIZE=10000


@dataclass(frozen=True)
class Passage:
    chunk_id: str
    page: int
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class SourceDocument:
    document_sha256: str
    page_count: int
    pages: tuple[str,...]
    library_version: str
    extraction_policy: str
    chunk_size: int
    overlap: int
    chunks: tuple[Passage,...]


def _digest_current(path):
    digest=hashlib.sha256(); count=0
    with path.open('rb') as stream:
        while True:
            part=stream.read(1024*1024)
            if not part: break
            count+=len(part)
            if count>MAX_PDF_BYTES: raise ValueError('PDF exceeds the 50 MB limit.')
            digest.update(part)
    return digest.hexdigest()


def build_source(path,chunk_size=1200,overlap=200):
    """Extract bounded physical pages and stable page-local passage windows."""
    if (type(chunk_size) is not int or not 1<=chunk_size<=MAX_CHUNK_SIZE or
        type(overlap) is not int or not 0<=overlap<chunk_size):
        raise ValueError('Chunk size and overlap are invalid.')
    path=Path(path)
    if not path.is_file() or path.suffix.lower()!='.pdf':
        raise ValueError('Choose an existing PDF file.')
    try:
        with path.open('rb') as stream: data=stream.read(MAX_PDF_BYTES+1)
        if len(data)>MAX_PDF_BYTES: raise ValueError('PDF exceeds the 50 MB limit.')
        digest=hashlib.sha256(data).hexdigest()
        pages=extract_pages_from_bytes(data,max_pages=MAX_PAGES,max_total_chars=MAX_TEXT_CHARS)
        import pymupdf
        version=str(pymupdf.VersionBind)
        chunks=[]; step=chunk_size-overlap
        for number,page in enumerate(pages,1):
            for start in range(0,len(page),step):
                end=min(start+chunk_size,len(page))
                text=page[start:end]
                content_hash=hashlib.sha256(text.encode('utf-8')).hexdigest()
                identity=[digest,POLICY,version,number,start,end,content_hash]
                chunk_id=hashlib.sha256(json.dumps(identity,ensure_ascii=True,separators=(',',':')).encode('utf-8')).hexdigest()
                chunks.append(Passage(chunk_id=chunk_id,page=number,start=start,end=end,text=text))
                if len(chunks)>MAX_CHUNKS: raise ValueError('PDF produces too many passages.')
                if end==len(page): break
        if _digest_current(path)!=digest:
            raise ValueError('PDF changed during source extraction.')
    except OSError:
        raise ValueError('Could not read the selected PDF.') from None
    return SourceDocument(document_sha256=digest,page_count=len(pages),pages=pages,
        library_version=version,extraction_policy=POLICY,chunk_size=chunk_size,overlap=overlap,
        chunks=tuple(chunks))


def verify_source(source,path):
    """Rebuild and compare all source details under the current extractor."""
    if not isinstance(source,SourceDocument): raise ValueError('A source document is required.')
    current=build_source(path,chunk_size=source.chunk_size,overlap=source.overlap)
    if current!=source: raise ValueError('Source PDF or extraction details changed.')
    return True


def find_passages(source,query='',pages=None,limit=10):
    """Rank lexical term overlap; ties are ordered by physical page and offset."""
    if not isinstance(source,SourceDocument): raise ValueError('A source document is required.')
    if not isinstance(query,str) or len(query)>500: raise ValueError('Query must be text of at most 500 characters.')
    if type(limit) is not int or not 1<=limit<=100: raise ValueError('Limit must be between 1 and 100.')
    terms=re.findall(r'\w+',query.casefold())
    if len(terms)>64: raise ValueError('Query may contain at most 64 terms.')
    if pages is None: allowed=None
    else:
        if not isinstance(pages,(list,tuple,set,frozenset)) or any(type(p) is not int or not 1<=p<=source.page_count for p in pages):
            raise ValueError('Page filters must contain valid physical page numbers.')
        allowed=set(pages)
    candidates=[item for item in source.chunks if allowed is None or item.page in allowed]
    if not query.strip(): return sorted(candidates,key=lambda x:(x.page,x.start))[:limit]
    needles=set(terms)
    scored=[]
    for item in candidates:
        score=len(needles.intersection(re.findall(r'\w+',item.text.casefold())))
        if score: scored.append((score,item))
    scored.sort(key=lambda row:(-row[0],row[1].page,row[1].start))
    return [item for _,item in scored[:limit]]
