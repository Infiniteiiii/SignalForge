# Page-aware source evidence

This manual source-review foundation follows the
[synthetic evaluation baseline](research-evaluation.md). The viewer itself adds
no model, vector service, orchestration framework or broker capability.
[Local embedding retrieval](local-retrieval.md) is a separate interpretation path.

## Implemented workflow

In the app, select a PDF and generate/open its structured interpretation. Under
**Structured interpretation → Check sources**, choose a claim, inspect its cited
physical pages or search across the paper, and record a whole passage with a
user judgment: supports, contradicts or unclear. Notes are optional. A judgment
can be updated or removed, and the review can be saved to a new private JSON.

The viewer prioritizes previously recorded passages so a finding remains
accessible even when its page differs from the model's suggested citation.
Blank/missing citations stay unresolved. Keyword ranking is deterministic
term overlap; it does not measure relevance or semantic support.

## Data and provenance

`paper_reader.extract_pages_from_bytes` reads actual physical pages from a
single PDF byte snapshot. Text is `page.get_text('text', sort=True).strip()`.
Literal strings such as `[Page 99]` inside a page cannot forge page boundaries.
Blank pages remain empty strings. The old text-only and page-count APIs retain
their existing behavior.

`source_bundle.build_source` constructs a frozen `SourceDocument` containing:

- SHA-256 of the PDF bytes and physical page count;
- the actual PyMuPDF binding version and extraction policy
  `pymupdf-text-sort-strip-v1`;
- page-local character windows, by default 1,200 characters with 200 overlap;
- immutable passages with physical page, zero-based start/end positions, exact
  extracted text and SHA-256 identities derived from document, policy, library,
  page, offsets and content.

Offsets refer to Python characters in sorted, stripped extracted text, not PDF
coordinates, printed page labels or token positions. Passages never cross pages.
Inputs are bounded to 50 MiB of PDF bytes, 1,000 pages, two million extracted
characters and 5,000 passages. Custom windows are limited to 10,000 characters.
Search accepts up to 500 characters/64 terms and returns at most 100 results.
The app displays at most 30 candidates at a time. Bounds do not make malformed
PDFs authentic or guarantee preservation of visual reading order.

`source_evidence` keeps a separate review envelope: original specification
fingerprint, source/extraction identity and up to five findings per claim. Each
finding binds the exact claim content and ordinal to an existing whole passage,
its text/page/offsets, a user relation, optional notes and a UTC review timestamp.
The wording of a saved notice is not part of claim identity; current notices are
used when loading. Existing interpretation and executable strategy schemas are
not modified.

Save and load rebuild the source with its recorded window settings and compare
every finding with current extraction. Changed PDF bytes, extractor/library
policy, claim/specification content, page, offset or quote is rejected. App
windows also reject stale edits if another window has changed the same review.
Hashes/timestamps are editable metadata, not signatures or authentication.

## Privacy and limitations

Source pages and recorded findings stay in memory until explicit export. Exports
include selected source text and notes, so keep them private. The default
`signalforge-source-review*.json` names are Git-ignored; renamed exports also
belong outside the repository. Files are created exclusively and never
overwritten; source reviews are bounded to 8 MB. There is no automatic upload,
telemetry, model request or broker request in this feature.

Exact text establishes a location in extracted text. It does **not** establish
factual support, visual fidelity, authenticity, plagiarism status or trading
approval. Scans still need OCR; tables, equations and columns can be extracted
poorly. A user can mark an unrelated passage as supporting a claim: that remains
an unverified human assertion and never changes the claim's original status.

These reviews currently assist manual research only; they are not injected into
model proposals, automatically verified, or used to change/backtest rules. The
existing human strategy-review gate remains. Semantic evidence evaluation and
controlled workflow consumption are tracked in [TODO](../TODO.md). Candidate
embedding retrieval and a persistent local index are now available separately;
they do not turn these user judgments into verified facts.

## Reproduction and interfaces

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_source_bundle tests.test_source_evidence -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

An API caller can use the same source layer without a model:

```python
from source_bundle import build_source, find_passages
from source_evidence import new_review, add_finding, save_review, load_review

source = build_source('paper.pdf')
passages = find_passages(source, 'entry threshold', limit=5)
# bound is the matching existing structured-interpretation envelope.
review = new_review(source, bound)
review = add_finding(review, source, bound, claim_index=1,
                     chunk_id=passages[0].chunk_id,
                     relation='unclear', notes='Needs comparison with the original page.')
save_review('signalforge-source-review.json', review,
            pdf_path='paper.pdf', bound=bound)
reopened, current_source = load_review('signalforge-source-review.json',
                                     pdf_path='paper.pdf', bound=bound)
```

Check that `passages` is nonempty before selecting an item. Saved reviews require
the matching structured interpretation as well as the PDF. Tests generate
temporary synthetic PDFs; no private or sample trading dataset is committed.
