"""Reopen a saved research run and reproduce it before paper preparation."""
import hashlib
import json
from pathlib import Path

from backtest import run_backtest, validate_rules


_CURRENT_ROOT=Path(__file__).resolve().parent
_LEGACY_ROOT=_CURRENT_ROOT.parent/'alpha-research-trader'


def _source_path(value):
    '''Resolve a missing source from the old project only after the rename.'''
    original=Path(value)
    if original.exists(): return original
    if not original.is_absolute() or '..' in original.parts: return original
    try:
        relative=original.relative_to(_LEGACY_ROOT)
        candidate=(_CURRENT_ROOT / relative).resolve()
        candidate.relative_to(_CURRENT_ROOT.resolve())
    except (ValueError,OSError,RuntimeError):
        return original
    return candidate


def _sha(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''): digest.update(chunk)
    return digest.hexdigest()


def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError('Saved run contains a duplicate field.')
        result[key]=value
    return result


def load_run(path):
    """Validate source files and reproduce the saved backtest; does not trade.

    Checksums are editable and do not establish authenticity, correctness of the
    paper interpretation, or suitability for paper trading.
    """
    path=Path(path).resolve()
    try:
        if path.stat().st_size>50_000_000: raise ValueError('Saved run is too large.')
        raw=path.read_bytes()
        if len(raw)>50_000_000: raise ValueError('Saved run is too large.')
        record=json.loads(raw,object_pairs_hook=_pairs)
        if not isinstance(record,dict) or type(record.get('format_version')) is not int or record.get('format_version')!=1 or record.get('kind')!='historical_research_simulation':
            raise ValueError('Choose a saved historical research result.')
        paper, csv=record['paper'],record['csv']
        assumptions=record['assumptions']; simulation=record['simulation']
        notes=record['human_review_notes']
        if not isinstance(notes,str) or len(notes.strip())<40:
            raise ValueError('The saved result has no meaningful paper review notes.')
        paper_path=_source_path(paper['path']); csv_path=_source_path(csv['path'])
        if _sha(paper_path)!=paper['sha256'] or _sha(csv_path)!=csv['sha256']:
            raise ValueError('The paper or historical data has changed since the run.')
        if 'reviewed_research_candidate' in record or 'backtest_review' in record:
            from research_bridge import verify_candidate_backtest
            verify_candidate_backtest(record)
        rules=validate_rules(simulation['rules'])
        fresh=run_backtest(csv_path,rules,starting_cash=assumptions['starting_cash_usd'],
                           fee_bps=assumptions['fee_bps'],slippage_bps=assumptions['slippage_bps'])
        if fresh!=simulation:
            raise ValueError('The saved simulation does not reproduce with its rules and data.')
        if 'analysis' in record:
            from backtest_analysis import analyze_backtest, analysis_measurements
            analysis=analyze_backtest(csv_path,fresh,fee_bps=assumptions['fee_bps'],slippage_bps=assumptions['slippage_bps'])
            expected=json.dumps(analysis_measurements(analysis),sort_keys=True,allow_nan=False)
            stored=json.dumps(analysis_measurements(record['analysis']),sort_keys=True,allow_nan=False)
            if expected!=stored:
                raise ValueError('The saved analysis does not reproduce with its data and assumptions.')
            # Refresh explanatory prose without trusting saved/edited claims.
            record['analysis']=analysis
        if _sha(paper_path)!=paper['sha256'] or _sha(csv_path)!=csv['sha256'] or _sha(path)!=hashlib.sha256(raw).hexdigest():
            raise ValueError('The saved run or its inputs changed while checking.')
        return {'record':record,'run_path':str(path),'run_sha256':hashlib.sha256(raw).hexdigest(),
                'notice':'Historical research only; source hashes are editable and do not verify the paper interpretation or approve trading.'}
    except (OSError,KeyError,TypeError,UnicodeDecodeError,json.JSONDecodeError):
        raise ValueError('The saved run or its source files could not be read.') from None
