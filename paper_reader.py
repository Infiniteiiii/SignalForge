"""Extract text from a locally selected PDF."""
from pathlib import Path


def extract_pdf_with_page_count(path):
    try:
        import pymupdf
    except ImportError:
        raise ValueError('PDF support is missing. Install the project requirements first.') from None
    path=Path(path)
    if not path.is_file() or path.suffix.lower()!='.pdf':
        raise ValueError('Choose an existing PDF file.')
    try:
        with pymupdf.open(path) as document:
            if document.needs_pass:
                raise ValueError('This PDF is password protected. Unlock it first.')
            pages=[f'[Page {index+1}]\n{page.get_text("text",sort=True).strip()}'
                   for index,page in enumerate(document)]
            if not any(page.get_text('text').strip() for page in document):
                raise ValueError('No text was found. A scanned PDF needs OCR, which is not yet available.')
    except ValueError:
        raise
    except Exception:
        raise ValueError('Could not read this PDF. Check that it is a valid, unlocked PDF.') from None
    return '\n\n'.join(pages),len(pages)


def extract_pdf(path):
    """Preserve the original text-only interface for existing workflows."""
    return extract_pdf_with_page_count(path)[0]


def extract_pages_from_bytes(data, *, max_pages=1000, max_total_chars=2_000_000):
    """Extract each physical page from one in-memory PDF without page markers.

    Blank pages remain empty strings. This helper is separate from the legacy
    readers, whose existing formatting and scanned-document behavior stay intact.
    """
    try:
        import pymupdf
    except ImportError:
        raise ValueError('PDF support is missing. Install the project requirements first.') from None
    if not isinstance(data,bytes) or not data:
        raise ValueError('PDF bytes are required.')
    if type(max_pages) is not int or max_pages<1 or type(max_total_chars) is not int or max_total_chars<1:
        raise ValueError('PDF extraction limits must be positive integers.')
    try:
        with pymupdf.open(stream=data,filetype='pdf') as document:
            if document.needs_pass:
                raise ValueError('This PDF is password protected. Unlock it first.')
            if not 1<=document.page_count<=max_pages:
                raise ValueError('PDF page count exceeds the supported limit.')
            pages=[]; total=0
            for page in document:
                text=page.get_text('text',sort=True).strip()
                total+=len(text)
                if total>max_total_chars:
                    raise ValueError('PDF extracted text exceeds the supported limit.')
                pages.append(text)
            return tuple(pages)
    except ValueError:
        raise
    except Exception:
        raise ValueError('Could not read this PDF. Check that it is a valid, unlocked PDF.') from None
