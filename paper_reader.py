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
