"""Deterministic lexical probes; never claim semantic factual accuracy."""
from collections import Counter, defaultdict
from copy import deepcopy
import re

from strategy_spec import parse_strategy_spec, validate_strategy_spec
from .cases import cases, rejection_probes


def score(case, raw):
    spec=validate_strategy_spec(raw,page_count=len(case.pages))
    concepts=[]
    for concept in case.concepts:
        candidates=[claim for claim in spec['claims'] if claim['status'] in concept.statuses and
                    all(re.search(pattern,claim['statement'],re.IGNORECASE) for pattern in concept.patterns)]
        page_hit=bool(concept.pages) and any(set(concept.pages).intersection(claim['pages']) for claim in candidates)
        concepts.append({'name':concept.name,'kind':concept.kind,'surface_hit':bool(candidates),
                         'page_expected':bool(concept.pages),'page_hit':page_hit})
    flags=[]
    for index, pattern in enumerate(case.forbidden_patterns,1):
        if any(claim['status'] in ('paper_claim','inference') and re.search(pattern,claim['statement'],re.IGNORECASE)
               for claim in spec['claims']):
            flags.append(index)
    return {'concepts':concepts,'probe_flags':flags,'probe_count':len(case.forbidden_patterns),
            'claim_count':len(spec['claims'])}


def guard_results():
    rows=[]
    for name, raw, expected in rejection_probes():
        try:
            parse_strategy_spec(raw,page_count=1)
            rejected=False
        except ValueError:
            rejected=True
        rows.append({'probe_id':name,'expected_rejected':expected,'rejected':rejected,
                     'expectation_met':rejected==expected})
    invalid=[row for row in rows if row['expected_rejected']]
    return {'probes':rows,'invalid_outputs':len(invalid),
            'invalid_outputs_rejected':sum(row['rejected'] for row in invalid),
            'invalid_output_rejection_rate':sum(row['rejected'] for row in invalid)/len(invalid),
            'all_expectations_met':all(row['expectation_met'] for row in rows)}


def aggregate(rows):
    totals=defaultdict(lambda:{'hits':0,'expected':0})
    page_hits=page_expected=flagged=probes=unassessed_probes=0
    for row in rows:
        if row.get('score') is None:
            continue
        result=row['score']
        for concept in result['concepts']:
            totals[concept['kind']]['expected']+=1
            totals[concept['kind']]['hits']+=concept['surface_hit']
            page_expected+=concept['page_expected']
            page_hits+=concept['page_hit']
        probes+=result['probe_count'];flagged+=len(result['probe_flags'])
    # Missing/failed cases retain their expected concepts in the denominator.
    by_id={case.case_id:case for case in cases()}
    for row in rows:
        if row.get('score') is None:
            for concept in by_id[row['case_id']].concepts:
                totals[concept.kind]['expected']+=1
                page_expected+=bool(concept.pages)
            unassessed_probes+=len(by_id[row['case_id']].forbidden_patterns)
    for item in totals.values():
        item['surface_coverage']=item['hits']/item['expected'] if item['expected'] else None
    accepted=sum(row['status']=='completed' for row in rows)
    schema_checked=accepted+sum(row['status']=='schema_validation' for row in rows)
    return {
        'requested_cases':len(rows),'completed_cases':accepted,
        'workflow_completion_rate':accepted/len(rows) if rows else None,
        'workflow_failure_rate':(len(rows)-accepted)/len(rows) if rows else None,
        'failure_stage_counts':dict(Counter(row['status'] for row in rows if row['status']!='completed')),
        'schema_checked_outputs':schema_checked,
        'schema_acceptance_rate':accepted/schema_checked if schema_checked else None,
        'concept_surfaces':dict(totals),
        'expected_page_reference_hits':page_hits,'expected_page_reference_opportunities':page_expected,
        'expected_page_reference_hit_rate':page_hits/page_expected if page_expected else None,
        'forbidden_surface_flags':flagged,'forbidden_surface_probes':probes,
        'forbidden_surface_probes_not_assessed':unassessed_probes,
        'forbidden_surface_flag_rate':flagged/probes if probes else None,
        'semantic_hypothesis_accuracy':None,'semantic_trading_rule_accuracy':None,
        'unsupported_claim_frequency':None,'factual_source_attribution_accuracy':None,
        'retrieval_relevance':None,
    }


def fixture_rows(selected=None):
    selected=selected or cases()
    return [{'case_id':case.case_id,'category':case.category,'status':'completed',
             'score':score(case,deepcopy(case.golden)),'stats':None} for case in selected]
