"""Run deterministic fixtures or an explicit local-only synthetic LLM baseline."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import re
import statistics
import time
import urllib.request

import ollama
from ollama_service import ensure_ready
from .cases import VERSION, cases, dataset_digest
from .scoring import aggregate, fixture_rows, guard_results, score

LIMITATIONS = (
    'Seven synthetic, explicitly authored cases; not representative research or independently human-adjudicated ground truth.',
    'Concept scores match regex surfaces and required statuses. Negation, paraphrase, quotation and entailment can produce false hits or misses.',
    'Expected-page hits check page numbers on surface-matched claims, not factual support by the cited passage.',
    'Forbidden-surface flags require manual review; absence of flags is not a prompt-injection security guarantee or unsupported-claim rate.',
    'Schema acceptance validates structure only. Semantic accuracy, factual attribution, unsupported-claim frequency and retrieval relevance are not measured.',
    'Fixture results test the harness/guards, not any model. Local model outputs may vary even at temperature zero.',
    'No raw input, response or exception text is saved by default. No cloud telemetry, broker request or simulation is part of this runner.',
)


def _local_metadata():
    """Collect only safe model/version identifiers from fixed loopback URLs."""
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),ollama._NoRedirect())
    result={'ollama_version':None,'model_digest':None}
    for endpoint in ('version','tags'):
        try:
            with opener.open('http://127.0.0.1:11434/api/'+endpoint,timeout=3) as response:
                raw=response.read(1_000_001)
            if len(raw)>1_000_000: continue
            body=json.loads(raw)
            if not isinstance(body,dict): continue
            if endpoint=='version':
                value=body.get('version')
                if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9.+_-]{1,80}',value): result['ollama_version']=value
            elif isinstance(body.get('models'),list):
                for model in body['models']:
                    if isinstance(model,dict) and model.get('name')==ollama.MODEL:
                        value=model.get('digest')
                        if isinstance(value,str):
                            value=value.removeprefix('sha256:')
                            if re.fullmatch(r'[0-9a-f]{64}',value): result['model_digest']=value
        except (OSError,ValueError):
            pass  # Missing identifiers stay explicitly unavailable.
    return result


def run(*, live=False, selected_ids=None, include_responses=False, max_seconds=360):
    if type(live) is not bool or type(include_responses) is not bool:
        raise ValueError('Explicit fixture/live options are required.')
    if type(max_seconds) is not int or not 5<=max_seconds<=600:
        raise ValueError('Run budget must be between 5 and 600 seconds.')
    if include_responses and not live:
        raise ValueError('Response export is for explicit synthetic live runs only.')
    available=cases(); by_id={case.case_id:case for case in available}
    ids=[case.case_id for case in available] if selected_ids is None else selected_ids
    if not ids or len(set(ids))!=len(ids) or any(ident not in by_id for ident in ids):
        raise ValueError('Select each known synthetic case at most once.')
    selected=tuple(by_id[ident] for ident in ids)
    started=time.perf_counter()
    metadata={'model_requested':ollama.MODEL if live else None,'ollama_version':None,'model_digest':None,
              'prompt_version':ollama.PROMPT_VERSION,
              'system_prompt_sha256':hashlib.sha256(ollama.SYSTEM_PROMPT.encode()).hexdigest(),
              'settings':{'num_ctx':ollama.CONTEXT,'num_predict':4000,'temperature':0,'think':False},
              'python':platform.python_version(),'system':platform.system()}
    metadata['source_sha256']={
        'client':hashlib.sha256(Path(ollama.__file__).read_bytes()).hexdigest(),
        'scoring':hashlib.sha256(Path(__file__).with_name('scoring.py').read_bytes()).hexdigest(),
        'runner':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    if not live:
        rows=fixture_rows(selected)
    else:
        ready=True
        try:
            ensure_ready(ollama.MODEL)
        except ValueError:
            ready=False
        if ready: metadata.update(_local_metadata())
        rows=[]
        for case in selected:
            row={'case_id':case.case_id,'category':case.category,'status':'readiness_failed' if not ready else 'budget_exhausted',
                 'score':None,'stats':None}
            remaining=max_seconds-(time.perf_counter()-started)
            if ready and remaining>=1:
                try:
                    result=ollama.interpret_structured_with_stats(case.text,page_count=len(case.pages),timeout=min(90,remaining))
                    row.update(status='completed',score=score(case,result.spec),stats=asdict(result.stats))
                    if include_responses: row['response']=result.spec
                except ollama.InterpretationError as exc:
                    row.update(status=exc.code,stats=asdict(exc.stats))
                except Exception:
                    row['status']='evaluation_error'  # Never serialize exception or document content.
            rows.append(row)
    metrics=aggregate(rows)
    measured=[row['stats'] for row in rows if row['stats'] is not None]
    latencies=[item['latency_seconds'] for item in measured]
    def tokens(field):
        values=[item[field] for item in measured if item[field] is not None]
        return {'available_cases':len(values),'sum':sum(values) if values else None}
    metrics['latency_seconds']={'available_cases':len(latencies),
        'mean':statistics.mean(latencies) if latencies else None,
        'median':statistics.median(latencies) if latencies else None,
        'maximum':max(latencies) if latencies else None}
    metrics['input_tokens']=tokens('in_tokens');metrics['output_tokens']=tokens('output_tokens')
    return {'format_version':1,'experiment_id':datetime.now(timezone.utc).strftime('research-eval-%Y%m%dT%H%M%S%fZ'),
            'created_at_utc':datetime.now(timezone.utc).isoformat(),
            'mode':'live_local_synthetic' if live else 'deterministic_fixtures',
            'dataset_version':VERSION,'dataset_sha256':dataset_digest(),'selected_case_ids':list(ids),
            'metadata':metadata,'run_budget_seconds':max_seconds,'retries':0,
            'budget_policy':'Best-effort scheduling budget including readiness; per-case request timeout at most 90 seconds. In-flight work can overrun.',
            'responses_included':include_responses,'rows':rows,'metrics':metrics,'guards':guard_results(),
            'run_elapsed_seconds':time.perf_counter()-started,'limitations':list(LIMITATIONS)}


def summary(report):
    metrics=report['metrics']; guards=report['guards']
    lines=[report['mode']+' - '+str(metrics['completed_cases'])+'/'+str(metrics['requested_cases'])+' cases completed',
           'Structural rejection probes: '+str(guards['invalid_outputs_rejected'])+'/'+str(guards['invalid_outputs']),
           'Expected-page surface hits: '+str(metrics['expected_page_reference_hits'])+'/'+str(metrics['expected_page_reference_opportunities'])]
    for kind,item in metrics['concept_surfaces'].items():
        lines.append(kind+' surface coverage: '+str(item['hits'])+'/'+str(item['expected']))
    lines.append('Forbidden-surface flags: '+str(metrics['forbidden_surface_flags'])+'/'+str(metrics['forbidden_surface_probes'])+
                 '; unassessed probes: '+str(metrics['forbidden_surface_probes_not_assessed']))
    lines.append('Mean interpretation latency (seconds): '+str(metrics['latency_seconds']['mean']))
    lines.append('Semantic accuracy and general factual support are NOT measured.')
    return '\n'.join(lines)


def main(argv=None):
    parser=argparse.ArgumentParser(description='Synthetic research evaluation. No private files or broker access.')
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--fixtures',action='store_true',help='Run deterministic expected-output fixtures without Ollama.')
    mode.add_argument('--live',action='store_true',help='Explicitly invoke the fixed local 9B model on built-in synthetic passages.')
    parser.add_argument('--case',dest='case_ids',action='append',choices=[case.case_id for case in cases()])
    parser.add_argument('--max-seconds',type=int,default=360)
    parser.add_argument('--output',type=Path,help='Write a new JSON report; existing files are never overwritten.')
    parser.add_argument('--include-responses',action='store_true',help='Opt in to storing validated synthetic live outputs in the report.')
    args=parser.parse_args(argv)
    if args.include_responses and (not args.live or args.output is None):
        parser.error('--include-responses requires --live and --output.')
    if args.output is not None and args.output.exists():
        parser.error('Output already exists; choose a new path.')
    try:
        report=run(live=args.live,selected_ids=args.case_ids,include_responses=args.include_responses,max_seconds=args.max_seconds)
        if args.output is not None:
            args.output.parent.mkdir(parents=True,exist_ok=True)
            with args.output.open('x',encoding='utf-8') as stream:
                json.dump(report,stream,ensure_ascii=False,allow_nan=False,indent=2)
        print(summary(report))
    except (ValueError,OSError):
        print('Evaluation could not run or save. Check the selected cases, budget and output path.')
        return 2
    return 0 if report['metrics']['completed_cases']==report['metrics']['requested_cases'] and report['guards']['all_expectations_met'] else 1


if __name__=='__main__':
    raise SystemExit(main())
