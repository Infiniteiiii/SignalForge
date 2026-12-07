"""Validate non-executable research descriptions, independent of backtest support.

The model output is untrusted. A status of paper_claim is a model assertion,
not verified evidence. Page numbers are physical PDF pages and must be checked
by a person; neither schema validation nor a source hash establishes fidelity.
"""
from copy import deepcopy
import json
import re

MAX_JSON_BYTES=1_000_000
MAX_CLAIMS=200
MAX_PAGES_PER_CLAIM=100
NOTICE=('Unverified AI interpretation; paper claims, inferences and page references require human review. '
        'This descriptive record is not a backtest instruction, execution approval or evidence of profitability. '
        'Source checksums detect accidental changes but do not authenticate documents.')


def strategy_json_schema(page_count):
    """Constrain local model output; runtime validation remains authoritative."""
    if type(page_count) is not int or page_count < 1:
        raise ValueError('Physical PDF page count must be positive.')
    return {
        'type':'object', 'additionalProperties':False,
        'required':['schema_version','title','claims'],
        'properties':{
            'schema_version':{'type':'integer','enum':[1]},
            'title':{'type':['string','null'],'maxLength':200},
            'claims':{'type':'array','minItems':1,'maxItems':MAX_CLAIMS,'items':{
                'type':'object','additionalProperties':False,
                'required':['topic','status','statement','pages'],
                'properties':{
                    'topic':{'type':'string','minLength':1,'maxLength':120},
                    'status':{'type':'string','enum':['paper_claim','inference','unknown']},
                    'statement':{'type':'string','minLength':1,'maxLength':4000},
                    'pages':{'type':'array','maxItems':MAX_PAGES_PER_CLAIM,'uniqueItems':True,
                             'items':{'type':'integer','minimum':1,'maximum':page_count}},
                },
            }},
        },
    }


def _text(value,label,maximum,*,nullable=False):
    if value is None and nullable:
        return
    if not isinstance(value,str) or not value.strip() or len(value)>maximum:
        raise ValueError(f'{label} must be nonempty text of at most {maximum} characters'+(' or null.' if nullable else '.'))
    if any((ord(ch)<32 and ch not in '\n\r\t') or ord(ch)==127 for ch in value):
        raise ValueError(f'{label} contains unsupported control characters.')


def validate_strategy_spec(value, *, page_count=None):
    """Validate and return a deep copy, without interpreting or executing text."""
    if page_count is not None and (type(page_count) is not int or page_count<1):
        raise ValueError('Physical PDF page count must be a positive integer.')
    if not isinstance(value,dict) or set(value)!={'schema_version','title','claims'}:
        raise ValueError('Description needs exactly schema_version, title and claims.')
    if type(value['schema_version']) is not int or value['schema_version']!=1:
        raise ValueError('Unsupported description schema version.')
    _text(value['title'],'Title',200,nullable=True)
    claims=value['claims']
    if not isinstance(claims,list) or not 1<=len(claims)<=MAX_CLAIMS:
        raise ValueError(f'Provide between 1 and {MAX_CLAIMS} descriptive claims.')
    for index,claim in enumerate(claims,1):
        if not isinstance(claim,dict) or set(claim)!={'topic','status','statement','pages'}:
            raise ValueError(f'Claim {index} needs exactly topic, status, statement and pages.')
        _text(claim['topic'],f'Claim {index} topic',120)
        _text(claim['statement'],f'Claim {index} statement',4000)
        if claim['status'] not in ('paper_claim','inference','unknown'):
            raise ValueError(f'Claim {index} needs an explicit paper_claim, inference or unknown status.')
        pages=claim['pages']
        if (not isinstance(pages,list) or len(pages)>MAX_PAGES_PER_CLAIM or
                any(type(page) is not int or page<1 or (page_count is not None and page>page_count) for page in pages) or
                len(pages)!=len(set(pages))):
            raise ValueError(f'Claim {index} pages must be unique positive physical page numbers within the PDF.')
    return deepcopy(value)


def _unique(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError('Duplicate JSON fields are not allowed: '+key)
        result[key]=value
    return result


def parse_strategy_spec(text, *, page_count=None):
    if not isinstance(text,str) or len(text.encode('utf-8'))>MAX_JSON_BYTES:
        raise ValueError('Description must be bounded UTF-8 JSON text.')
    try:
        value=json.loads(text,object_pairs_hook=_unique,
                         parse_constant=lambda value: (_ for _ in ()).throw(ValueError('Nonfinite JSON value is not allowed.')))
    except (json.JSONDecodeError,UnicodeError,RecursionError) as exc:
        raise ValueError('Description is not valid JSON.') from exc
    return validate_strategy_spec(value,page_count=page_count)


def strategy_spec_warnings(value, *, page_count=None):
    value=validate_strategy_spec(value,page_count=page_count)
    warnings=['All claims, inferences and page references are unverified; compare with the original paper.']
    for index,claim in enumerate(value['claims'],1):
        if claim['status']=='paper_claim' and not claim['pages']:
            warnings.append(f'Claim {index} has no suggested page reference.')
        if claim['status']=='unknown':
            warnings.append(f'Claim {index} records an unresolved unknown.')
    return warnings


def bind_strategy_spec(value, *, source_sha256, page_count):
    """Bind a description to a caller-supplied PDF hash and physical page count."""
    if not isinstance(source_sha256,str) or not re.fullmatch(r'[0-9a-f]{64}',source_sha256):
        raise ValueError('A lowercase SHA-256 PDF checksum is required.')
    if type(page_count) is not int or page_count<1:
        raise ValueError('Physical PDF page count must be a positive integer.')
    spec=validate_strategy_spec(value,page_count=page_count)
    return {'format_version':1,'source_sha256':source_sha256,'page_count':page_count,
            'spec':spec,'notice':NOTICE}


def verify_bound_spec(bound, *, source_sha256, page_count):
    """Validate a saved envelope against the caller's freshly read PDF identity."""
    if (not isinstance(bound,dict) or set(bound)!={'format_version','source_sha256','page_count','spec','notice'} or
        type(bound.get('format_version')) is not int or bound['format_version']!=1 or
        type(bound.get('page_count')) is not int or bound['page_count']<1):
        raise ValueError('Unsupported structured description envelope.')
    _text(bound['notice'],'Saved notice',2000)
    expected=bind_strategy_spec(bound['spec'],source_sha256=source_sha256,page_count=page_count)
    if bound['source_sha256']!=expected['source_sha256'] or bound['page_count']!=expected['page_count']:
        raise ValueError('The PDF checksum or page count differs from the saved description.')
    return deepcopy(bound)
