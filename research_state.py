"""Strict descriptive research state and local JSON checkpoints; no execution authority."""
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from strategy_spec import validate_strategy_spec, verify_bound_spec

MAX_CHECKPOINT_BYTES=2_000_000
MAX_ATTEMPTS=3
STAGES=('parse','retrieve','interpret')
INVALID='Research checkpoint is invalid or incomplete. Start a new workflow.'
STORE_ERROR='Could not safely save the research checkpoint. Close other workflows and retry.'
Hex64=Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]
Count=Annotated[int,Field(ge=0,le=MAX_ATTEMPTS)]


class StrictModel(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid',frozen=True)


class Claim(StrictModel):
    topic: str=Field(min_length=1,max_length=120)
    status: Literal['paper_claim','inference','unknown']
    statement: str=Field(min_length=1,max_length=4000)
    pages: list[Annotated[int,Field(ge=1,le=1000)]]=Field(max_length=100)


class ResearchSpec(StrictModel):
    schema_version: Literal[1]
    title: str | None=Field(max_length=200)
    claims: list[Claim]=Field(min_length=1,max_length=200)

    @field_validator('schema_version',mode='before')
    @classmethod
    def exact_version(cls,value):
        if type(value) is not int: raise ValueError('Version must be an integer.')
        return value

    @model_validator(mode='after')
    def existing_contract(self):
        validate_strategy_spec(self.model_dump())
        return self


class SourceIdentity(StrictModel):
    page_count: int=Field(ge=1,le=1000)
    library_version: str=Field(min_length=1,max_length=100)
    extraction_policy: str=Field(min_length=1,max_length=200)
    chunk_size: int=Field(ge=1,le=10000)
    overlap: int=Field(ge=0)

    @model_validator(mode='after')
    def valid_overlap(self):
        if self.overlap>=self.chunk_size: raise ValueError('Invalid chunk overlap.')
        return self


class Selection(StrictModel):
    chunk_ids: list[Hex64]=Field(min_length=1,max_length=16)
    model: Literal['embeddinggemma:300m']
    model_digest: Hex64
    source_passage_count: int=Field(ge=1,le=512)
    context_sha256: Hex64

    @model_validator(mode='after')
    def unique_chunks(self):
        if len(set(self.chunk_ids))!=len(self.chunk_ids) or len(self.chunk_ids)>self.source_passage_count:
            raise ValueError('Invalid source passage selection.')
        return self


class WorkflowCheckpoint(StrictModel):
    format_version: Literal[1]
    run_id: str=Field(pattern=r'^[0-9a-f]{32}$')
    paper_sha256: Hex64
    pipeline_sha256: Hex64
    stage: Literal['parse','retrieve','interpret','review']
    status: Literal['ready','running','stopped','awaiting_review']
    attempts: dict[str,Count]
    source_identity: SourceIdentity | None
    selection: Selection | None
    interpretation_digest: Hex64 | None=None
    bound_spec: dict | None
    error_code: Literal['stage_failed','interrupted'] | None
    updated_at: str=Field(min_length=20,max_length=40)

    @field_validator('format_version',mode='before')
    @classmethod
    def exact_version(cls,value):
        if type(value) is not int: raise ValueError('Version must be an integer.')
        return value

    @field_validator('attempts')
    @classmethod
    def exact_attempt_keys(cls,value):
        if set(value)!=set(STAGES): raise ValueError('Invalid stage attempts.')
        return value

    @field_validator('updated_at')
    @classmethod
    def utc_timestamp(cls,value):
        stamp=datetime.fromisoformat(value.replace('Z','+00:00'))
        if stamp.utcoffset()!=timedelta(0): raise ValueError('A UTC timestamp is required.')
        return value

    @model_validator(mode='after')
    def stage_contract(self):
        if self.stage=='parse': valid=self.source_identity is None and self.selection is None and self.bound_spec is None and self.interpretation_digest is None
        elif self.stage=='retrieve': valid=self.source_identity is not None and self.selection is None and self.bound_spec is None and self.interpretation_digest is None
        elif self.stage=='interpret': valid=self.source_identity is not None and self.selection is not None and self.bound_spec is None
        else: valid=self.source_identity is not None and self.selection is not None and self.bound_spec is not None and self.interpretation_digest is not None and self.status=='awaiting_review'
        if not valid or (self.status=='awaiting_review' and self.stage!='review'):
            raise ValueError('Stage outputs are inconsistent.')
        if (self.status=='stopped')!=(self.error_code is not None):
            raise ValueError('Stopped state needs a bounded error code.')
        if self.status=='running' and self.attempts[self.stage]<1:
            raise ValueError('Running stage needs an attempt.')
        prior=STAGES[:STAGES.index(self.stage)] if self.stage in STAGES else STAGES
        if any(self.attempts[stage]<1 for stage in prior):
            raise ValueError('Previous stages must have completed attempts.')
        if self.bound_spec is not None:
            ResearchSpec.model_validate(self.bound_spec.get('spec'))
            verify_bound_spec(self.bound_spec,source_sha256=self.paper_sha256,page_count=self.source_identity.page_count)
        return self


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode('utf-8')


def _unique(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError(INVALID)
        result[key]=value
    return result


def validate_checkpoint(value):
    """Validate a state payload without exposing untrusted Pydantic input errors."""
    try:
        if isinstance(value,WorkflowCheckpoint): value=value.model_dump()
        return WorkflowCheckpoint.model_validate(value,strict=True)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        pass
    raise ValueError(INVALID) from None


def parse_checkpoint(raw):
    """Parse a bounded checksummed JSON envelope; checksums are not authentication."""
    try:
        if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_CHECKPOINT_BYTES: raise ValueError(INVALID)
        value=json.loads(raw,object_pairs_hook=_unique,
                         parse_constant=lambda _:(_ for _ in ()).throw(ValueError(INVALID)))
        if not isinstance(value,dict) or set(value)!={'payload','sha256'}: raise ValueError(INVALID)
        if not isinstance(value['sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',value['sha256']): raise ValueError(INVALID)
        if hashlib.sha256(_canonical(value['payload'])).hexdigest()!=value['sha256']: raise ValueError(INVALID)
        return validate_checkpoint(value['payload'])
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError,OverflowError):
        pass
    raise ValueError(INVALID) from None


def _path(path):
    path=Path(os.path.abspath(path))
    for item in (path,*path.parents):
        if item.is_symlink() or (hasattr(item,'is_junction') and item.is_junction()):
            raise ValueError('Research checkpoint paths cannot contain links.')
    return path


def _read(path):
    with path.open('rb') as stream: raw=stream.read(MAX_CHECKPOINT_BYTES+1)
    return parse_checkpoint(raw),hashlib.sha256(raw).hexdigest()


def load_checkpoint(path):
    """Load a local checkpoint plus its byte hash for a later compare-and-swap."""
    try: return _read(_path(path))
    except OSError: raise ValueError('Could not read the research checkpoint.') from None


def save_checkpoint(path,state,*,expected_sha256=None,create=False):
    """Save atomically under the caller's workflow lock; reject stale/unrelated files."""
    temporary=None
    try:
        if type(create) is not bool: raise ValueError(STORE_ERROR)
        state=validate_checkpoint(state.model_dump() if isinstance(state,WorkflowCheckpoint) else state)
        path=_path(path)
        if create:
            if expected_sha256 is not None or path.exists(): raise ValueError(STORE_ERROR)
        else:
            if not isinstance(expected_sha256,str) or not re.fullmatch(r'[0-9a-f]{64}',expected_sha256): raise ValueError(STORE_ERROR)
            previous,current_hash=_read(path)
            if current_hash!=expected_sha256 or (previous.run_id,previous.paper_sha256,previous.pipeline_sha256)!=(state.run_id,state.paper_sha256,state.pipeline_sha256):
                raise ValueError(STORE_ERROR)
        payload=state.model_dump()
        raw=_canonical({'payload':payload,'sha256':hashlib.sha256(_canonical(payload)).hexdigest()})
        if len(raw)>MAX_CHECKPOINT_BYTES: raise ValueError(STORE_ERROR)
        path.parent.mkdir(parents=True,exist_ok=True);_path(path)
        descriptor,name=tempfile.mkstemp(prefix='.research-',suffix='.tmp',dir=path.parent)
        temporary=Path(name)
        with os.fdopen(descriptor,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        if create:
            # Windows rename is exclusive; POSIX rename would replace a target.
            if os.name=='nt': os.rename(temporary,path)
            else: os.link(temporary,path)
        else:
            if _read(_path(path))[1]!=expected_sha256: raise ValueError(STORE_ERROR)
            os.replace(temporary,path)
        return hashlib.sha256(raw).hexdigest()
    except OSError:
        raise ValueError(STORE_ERROR) from None
    finally:
        if temporary is not None:
            try: temporary.unlink(missing_ok=True)
            except OSError: pass
