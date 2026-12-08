"""Local exact-passage findings, separate from strategy execution/approval."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from source_bundle import build_source, SourceDocument
from strategy_spec import verify_bound_spec

MAX_REVIEW_BYTES=8_000_000
MAX_FINDINGS_PER_CLAIM=5
RELATIONS=('supports','contradicts','unclear')
NOTICE=('Exact passages identify locations in sorted extracted text only. They do not '
        'verify visual fidelity, factual support, authenticity or profitability. '
        'Relations and notes are editable user judgments, not machine verification '
        'or execution approval. Compare the original PDF and keep the existing '
        'human strategy review before simulation. No model or broker is called here.')


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False)


def _sha(value):
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def source_identity(source):
    if not isinstance(source,SourceDocument): raise ValueError('A page-aware source document is required.')
    return {key:getattr(source,key) for key in ('document_sha256','page_count','library_version',
                                              'extraction_policy','chunk_size','overlap')}


def _bound(source,bound):
    checked=verify_bound_spec(bound,source_sha256=source.document_sha256,page_count=source.page_count)
    # Wording of the saved notice is not part of the research claims identity.
    fingerprint=_sha({key:checked[key] for key in ('source_sha256','page_count','spec')})
    return checked,fingerprint


def new_review(source,bound):
    """Create an empty review tied to exact source/extraction and claim content."""
    _checked,fingerprint=_bound(source,bound)
    return {'format_version':1,'kind':'research_source_review','source':source_identity(source),
            'spec_sha256':fingerprint,'findings':[],'notice':NOTICE}


def _text(value,maximum,*,empty=False):
    if not isinstance(value,str) or len(value)>maximum or not empty and not value.strip():
        raise ValueError('Review notes must be bounded text.')
    if any(ord(ch)<32 and ch not in '\n\r\t' or ord(ch)==127 for ch in value):
        raise ValueError('Review notes contain unsupported control characters.')


def validate_review(review,source,bound):
    """Check claim binding and exact text offsets; do not decide support."""
    checked,fingerprint=_bound(source,bound)
    keys={'format_version','kind','source','spec_sha256','findings','notice'}
    if not isinstance(review,dict) or set(review)!=keys or type(review['format_version']) is not int or review['format_version']!=1 or review['kind']!='research_source_review':
        raise ValueError('Choose a supported source review.')
    if _canonical(review['source'])!=_canonical(source_identity(source)):
        raise ValueError('The PDF or extraction/chunking details changed. Prepare and review the source again.')
    if review['spec_sha256']!=fingerprint:
        raise ValueError('The interpretation changed. Review its sources again.')
    _text(review['notice'],2000)
    findings=review['findings']; claims=checked['spec']['claims']
    if not isinstance(findings,list) or len(findings)>len(claims)*MAX_FINDINGS_PER_CLAIM:
        raise ValueError('Too many source findings.')
    passages={item.chunk_id:item for item in source.chunks}
    if len(passages)!=len(source.chunks): raise ValueError('Ambiguous passage identifiers.')
    seen=set(); counts={}
    fields={'claim_index','claim_sha256','chunk_id','page','start','end','quote','relation','notes','reviewed_at_utc'}
    for finding in findings:
        if not isinstance(finding,dict) or set(finding)!=fields:
            raise ValueError('Invalid source finding.')
        index=finding['claim_index']
        if type(index) is not int or not 1<=index<=len(claims):
            raise ValueError('A finding references an invalid claim.')
        if finding['claim_sha256']!=_sha(claims[index-1]):
            raise ValueError('A reviewed claim changed.')
        ident=finding['chunk_id']
        if not isinstance(ident,str) or ident not in passages:
            raise ValueError('A reviewed passage is missing or changed.')
        pair=(index,ident)
        if pair in seen: raise ValueError('Duplicate claim/passage findings are not allowed.')
        seen.add(pair); counts[index]=counts.get(index,0)+1
        if counts[index]>MAX_FINDINGS_PER_CLAIM: raise ValueError('Record at most five passages for each claim.')
        passage=passages[ident]
        for key,expected in (('page',passage.page),('start',passage.start),('end',passage.end),('quote',passage.text)):
            if type(finding[key]) is not type(expected) or finding[key]!=expected:
                raise ValueError('A quote, physical page or character offset no longer matches its source.')
        if finding['relation'] not in RELATIONS: raise ValueError('Choose a user judgment: supports, contradicts or unclear.')
        _text(finding['notes'],2000,empty=True)
        stamp=finding['reviewed_at_utc']
        if not isinstance(stamp,str) or len(stamp)>40: raise ValueError('Review time must be a UTC timestamp.')
        try: moment=datetime.fromisoformat(stamp.replace('Z','+00:00'))
        except ValueError: raise ValueError('Review time must be a UTC timestamp.') from None
        if moment.tzinfo is None or moment.utcoffset().total_seconds()!=0:
            raise ValueError('Review time must include UTC.')
    if len(_canonical(review).encode())>MAX_REVIEW_BYTES: raise ValueError('Source review exceeds its size limit.')
    result=deepcopy(review); result['notice']=NOTICE
    return result


def add_finding(review,source,bound,*,claim_index,chunk_id,relation,notes=''):
    """Record/update a user's judgment of one whole, exact source passage."""
    result=validate_review(review,source,bound)
    if type(claim_index) is not int or not 1<=claim_index<=len(bound['spec']['claims']):
        raise ValueError('Choose a claim first.')
    passage=next((item for item in source.chunks if item.chunk_id==chunk_id),None)
    if passage is None: raise ValueError('Choose a current source passage.')
    row={'claim_index':claim_index,'claim_sha256':_sha(bound['spec']['claims'][claim_index-1]),
         'chunk_id':passage.chunk_id,'page':passage.page,'start':passage.start,'end':passage.end,
         'quote':passage.text,'relation':relation,'notes':notes,
         'reviewed_at_utc':datetime.now(timezone.utc).isoformat()}
    for index,old in enumerate(result['findings']):
        if (old['claim_index'],old['chunk_id'])==(claim_index,chunk_id):
            result['findings'][index]=row;break
    else: result['findings'].append(row)
    return validate_review(result,source,bound)


def remove_finding(review,source,bound,*,claim_index,chunk_id):
    result=validate_review(review,source,bound)
    if type(claim_index) is not int or not 1<=claim_index<=len(bound['spec']['claims']) or not isinstance(chunk_id,str):
        raise ValueError('Choose a claim and passage first.')
    if not any((row['claim_index'],row['chunk_id'])==(claim_index,chunk_id) for row in result['findings']):
        raise ValueError('No judgment is recorded for this claim and passage.')
    result['findings']=[row for row in result['findings'] if (row['claim_index'],row['chunk_id'])!=(claim_index,chunk_id)]
    return result


def _current_source(review,pdf_path):
    try: chunk_size=review['source']['chunk_size']; overlap=review['source']['overlap']
    except (KeyError,TypeError): raise ValueError('Source review has no valid extraction settings.') from None
    return build_source(pdf_path,chunk_size=chunk_size,overlap=overlap)


def save_review(path,review,*,pdf_path,bound):
    """Rebuild source before writing a new local review; never overwrite."""
    current=_current_source(review,pdf_path)
    checked=validate_review(review,current,bound)
    encoded=json.dumps(checked,ensure_ascii=True,allow_nan=False,indent=2)
    if len(encoded.encode())>MAX_REVIEW_BYTES: raise ValueError('Source review exceeds its export size limit.')
    with Path(path).open('x',encoding='utf-8') as stream: stream.write(encoded)


def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError('Source review contains duplicate fields.')
        result[key]=value
    return result


def load_review(path,*,pdf_path,bound):
    """Reopen only after rebuilding the selected PDF and checking every quote."""
    try:
        with Path(path).open('rb') as stream: raw=stream.read(MAX_REVIEW_BYTES+1)
        if len(raw)>MAX_REVIEW_BYTES: raise ValueError('Source review exceeds its size limit.')
        review=json.loads(raw,object_pairs_hook=_pairs,
                          parse_constant=lambda _value: (_ for _ in ()).throw(ValueError('Nonfinite review value.')))
        source=_current_source(review,pdf_path)
        result=validate_review(review,source,bound)
        with Path(path).open('rb') as stream: current=stream.read(MAX_REVIEW_BYTES+1)
        if current!=raw: raise ValueError('The source review changed while reopening.')
        return result,source
    except (OSError,UnicodeDecodeError,json.JSONDecodeError,RecursionError):
        raise ValueError('The source review or selected PDF could not be read.') from None
