"""Controlled local research stages with application-owned JSON recovery.

LangGraph controls transitions; checkpoints are bounded, validated JSON rather
than framework object serialization. The only terminal success is human review.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

import ollama
from ollama_service import ensure_ready,model_digest
from source_bundle import MAX_PDF_BYTES,build_source,verify_source
from research_retrieval import (RetrievedContext,MAX_CONTEXT_BYTES,MAX_PASSAGES,
    render_context,retrieve_context,bind_retrieved_spec)
from research_state import (WorkflowCheckpoint,SourceIdentity,Selection,ResearchSpec,
    STAGES,MAX_ATTEMPTS,load_checkpoint,save_checkpoint,validate_checkpoint)

DEFAULT_DIRECTORY=Path(__file__).resolve().parent/'.cache'/'research-workflows'
EMBEDDING_MODEL='embeddinggemma:300m'
LABELS={'parse':'Reading physical PDF pages','retrieve':'Finding relevant source passages',
        'interpret':'Interpreting selected excerpts','review':'Ready for your review'}


@dataclass(frozen=True)
class WorkflowProgress:
    label: str
    paper: Path
    checkpoint_path: Path
    stage: str
    status: str


@dataclass(frozen=True)
class WorkflowOutcome:
    bound_spec: dict
    checkpoint_path: Path
    run_id: str
    status: str='awaiting_review'


class ResearchWorkflowStopped(ValueError):
    """A recoverable research stop; no raw model/parser error is exposed."""
    def __init__(self,state,path):
        self.checkpoint_path=Path(path)
        self.stage=state.stage
        exhausted=state.attempts[state.stage]>=MAX_ATTEMPTS
        action=('This step has reached three attempts. Start a new workflow with Generate.' if exhausted else
                'Check the PDF and local Ollama service, then use Resume workflow.')
        super().__init__('Research stopped: '+LABELS[state.stage]+'. '+action+
                         '\nSaved workflow: '+str(path))


class GraphState(TypedDict):
    snapshot: dict


def _now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _paper_hash(path):
    path=Path(path)
    if path.suffix.lower()!='.pdf' or not path.is_file(): raise ValueError('Choose an existing PDF first.')
    try:
        with path.open('rb') as stream: data=stream.read(MAX_PDF_BYTES+1)
        if len(data)>MAX_PDF_BYTES: raise ValueError('PDF exceeds the 50 MB limit.')
        return _hash(data)
    except OSError: raise ValueError('Could not read the selected PDF.') from None


def pipeline_fingerprint():
    """Changed code, prompt, model tag or package versions require a new run."""
    modules=('research_workflow.py','research_state.py','research_retrieval.py',
             'source_bundle.py','paper_reader.py','local_retrieval.py','ollama.py','ollama_service.py','strategy_spec.py')
    # Staged tests may reuse unchanged production modules from their import path.
    import importlib
    sources={name:_hash(Path(importlib.import_module(name[:-3]).__file__).read_bytes()) for name in modules}
    identity={'workflow':'research-workflow-v1','sources':sources,'generation_model':ollama.MODEL,
              'embedding_model':EMBEDDING_MODEL,
              'packages':{name:version(name) for name in ('langgraph','pydantic','PyMuPDF')}}
    return _hash(json.dumps(identity,sort_keys=True,separators=(',',':')).encode())


def _source_identity(source):
    return SourceIdentity(page_count=source.page_count,library_version=source.library_version,
        extraction_policy=source.extraction_policy,chunk_size=source.chunk_size,overlap=source.overlap)


def _restore_context(source,selection):
    by_id={item.chunk_id:item for item in source.chunks}
    try: passages=tuple(by_id[key] for key in selection.chunk_ids)
    except KeyError: raise ValueError('Saved passages differ from the current PDF. Start a new workflow.') from None
    text=render_context(source,passages)
    if (len(passages)>MAX_PASSAGES or len(text.encode('utf-8'))>MAX_CONTEXT_BYTES or
        selection.source_passage_count!=len(source.chunks) or
        _hash(text.encode('utf-8'))!=selection.context_sha256):
        raise ValueError('Saved retrieval context changed. Start a new workflow.')
    return RetrievedContext(text,passages,len(source.chunks),source.page_count,
                            selection.model,selection.model_digest,True)


def _changed(state,**updates):
    return validate_checkpoint({**state.model_dump(),**updates,'updated_at':_now()})


@contextmanager
def _exclusive(path):
    """OS lock is released on process exit, including a crash; leave lock file."""
    lock=Path(path).with_suffix('.lock')
    if lock.is_symlink() or (hasattr(lock,'is_junction') and lock.is_junction()):
        raise ValueError('Workflow lock cannot be a link.')
    stream=lock.open('a+b')
    acquired=False
    try:
        if stream.seek(0,2)==0: stream.write(b'0');stream.flush()
        stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            acquired=True
        except OSError:
            raise ValueError('This workflow is already running in another window. Try after it finishes.') from None
        yield
    finally:
        if acquired:
            stream.seek(0)
            if os.name=='nt': msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
        stream.close()


def start_research(paper,*,checkpoint_dir=DEFAULT_DIRECTORY,cache_path=None,progress=None):
    """Start a new finite run. Existing runs are preserved for explicit resume."""
    paper=Path(paper)
    state=validate_checkpoint({'format_version':1,'run_id':uuid4().hex,
        'paper_sha256':_paper_hash(paper),'pipeline_sha256':pipeline_fingerprint(),
        'stage':'parse','status':'ready','attempts':dict.fromkeys(STAGES,0),
        'source_identity':None,'selection':None,'interpretation_digest':None,
        'bound_spec':None,'error_code':None,'updated_at':_now()})
    path=Path(checkpoint_dir)/(state.run_id+'.json')
    save_checkpoint(path,state,create=True)
    return resume_research(paper,path,cache_path=cache_path,progress=progress)


def resume_research(paper,checkpoint_path,*,cache_path=None,progress=None):
    """Resume only unfinished stages; a completed run reopens without model calls."""
    paper=Path(paper);path=Path(checkpoint_path)
    # Validate before opening a corresponding lock file; never interpret an
    # unrelated file as a checkpoint or allow it to choose an arbitrary path.
    loaded,_=load_checkpoint(path)
    if path.name!=loaded.run_id+'.json': raise ValueError('Choose the original workflow filename.')
    with _exclusive(path):
        state,stamp=load_checkpoint(path)
        if state.pipeline_sha256!=pipeline_fingerprint():
            raise ValueError('Research software changed since this run. Start a new workflow with Generate.')
        if _paper_hash(paper)!=state.paper_sha256:
            raise ValueError('The selected PDF differs from this workflow. Choose the matching PDF or start a new run.')
        source=None;context=None
        if state.source_identity is not None:
            source=build_source(paper)
            if source.document_sha256!=state.paper_sha256 or _source_identity(source)!=state.source_identity:
                raise ValueError('PDF extraction changed. Start a new workflow.')
        if state.selection is not None: context=_restore_context(source,state.selection)
        def notify(snapshot):
            if progress is not None:
                try: progress(WorkflowProgress(LABELS[snapshot.stage],paper,path,snapshot.stage,snapshot.status))
                except Exception: pass  # Display failure cannot change research state.
        if state.stage=='review':
            if any(page not in context.included_pages for claim in state.bound_spec['spec']['claims'] for page in claim['pages']):
                raise ValueError('Saved citations differ from selected passages. Start a new workflow.')
            verify_source(source,paper)
            notify(state)
            return WorkflowOutcome(state.bound_spec,path,state.run_id)
        if state.attempts[state.stage]>=MAX_ATTEMPTS: raise ResearchWorkflowStopped(state,path)
        if state.status=='running':
            state=_changed(state,status='stopped',error_code='interrupted')
            stamp=save_checkpoint(path,state,expected_sha256=stamp)
        if state.status=='stopped':
            state=_changed(state,status='ready',error_code=None)
            stamp=save_checkpoint(path,state,expected_sha256=stamp)

        def persist(current,**updates):
            nonlocal stamp
            changed=_changed(current,**updates)
            stamp=save_checkpoint(path,changed,expected_sha256=stamp)
            notify(changed)
            return changed

        def node(stage):
            def execute(graph_state):
                nonlocal source,context
                current=validate_checkpoint(graph_state['snapshot'])
                attempts={**current.attempts,stage:current.attempts[stage]+1}
                current=persist(current,status='running',error_code=None,attempts=attempts)
                try:
                    if stage=='parse':
                        source=build_source(paper)
                        if source.document_sha256!=current.paper_sha256:
                            raise ValueError('The PDF changed during parsing.')
                        current=persist(current,stage='retrieve',status='ready',source_identity=_source_identity(source).model_dump())
                    elif stage=='retrieve':
                        verify_source(source,paper)
                        ensure_ready(EMBEDDING_MODEL)
                        context=retrieve_context(source,cache_path=cache_path)
                        verify_source(source,paper)
                        if context.model!=EMBEDDING_MODEL or model_digest(EMBEDDING_MODEL)!=context.model_digest:
                            raise ValueError('Embedding model identity changed.')
                        selection=Selection(chunk_ids=[item.chunk_id for item in context.passages],
                            model=context.model,model_digest=context.model_digest,
                            source_passage_count=context.source_passage_count,
                            context_sha256=_hash(context.text.encode('utf-8')))
                        context=_restore_context(source,selection)
                        current=persist(current,stage='interpret',status='ready',selection=selection.model_dump())
                    else:
                        verify_source(source,paper)
                        ensure_ready(EMBEDDING_MODEL)
                        if model_digest(EMBEDDING_MODEL)!=current.selection.model_digest:
                            raise ValueError('Embedding model identity changed.')
                        ensure_ready(ollama.MODEL)
                        digest=model_digest(ollama.MODEL)
                        if current.interpretation_digest is not None and current.interpretation_digest!=digest:
                            raise ValueError('Interpretation model changed between attempts.')
                        current=persist(current,interpretation_digest=digest)
                        result=ollama.interpret_retrieved_with_stats(context.text,page_count=source.page_count,
                                                                   included_pages=context.included_pages)
                        verify_source(source,paper)
                        if model_digest(ollama.MODEL)!=digest: raise ValueError('Interpretation model changed during the request.')
                        ResearchSpec.model_validate(result.spec,strict=True)
                        if any(page not in context.included_pages for claim in result.spec['claims'] for page in claim['pages']):
                            raise ValueError('Interpretation cites an unsupplied page.')
                        bound=bind_retrieved_spec(source,context,result.spec)
                        current=persist(current,stage='review',status='awaiting_review',bound_spec=bound)
                except Exception:
                    # Save only a controlled stage code, never exception text,
                    # document content, generated JSON, prompts or credentials.
                    current=persist(current,status='stopped',error_code='stage_failed')
                return {'snapshot':current.model_dump()}
            return execute

        def route(graph_state):
            snapshot=validate_checkpoint(graph_state['snapshot'])
            return 'end' if snapshot.status in ('stopped','awaiting_review') else snapshot.stage

        from langgraph.graph import StateGraph,START,END
        from langsmith import tracing_context
        graph=StateGraph(GraphState)
        routes={**{stage:stage for stage in STAGES},'end':END}
        for stage in STAGES:
            graph.add_node(stage,node(stage))
            graph.add_conditional_edges(stage,route,routes)
        graph.add_conditional_edges(START,route,routes)
        # Disable inherited telemetry in this invocation only; no global env,
        # authentication or provider configuration is changed.
        with tracing_context(enabled=False,parent=False):
            result=graph.compile().invoke({'snapshot':state.model_dump()},config={'callbacks':[],'recursion_limit':8})
        final=validate_checkpoint(result['snapshot'])
        if final.status=='stopped': raise ResearchWorkflowStopped(final,path)
        if final.status!='awaiting_review': raise ValueError('Research did not reach human review.')
        return WorkflowOutcome(final.bound_spec,path,final.run_id)
