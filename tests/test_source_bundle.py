import dataclasses
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pymupdf
import paper_reader
import source_bundle


class SourceBundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'paper.pdf'
        with pymupdf.open() as doc:
            page=doc.new_page()
            page.insert_text((40,50),'Alpha [Page 99] 123 beta gamma alpha')
            doc.new_page()
            page=doc.new_page()
            page.insert_text((40,50),'Beta 123 and Delta')
            doc.save(self.path)

    def test_physical_pages_markers_blank_and_legacy_unchanged(self):
        source=source_bundle.build_source(self.path,chunk_size=12,overlap=3)
        self.assertEqual(source.page_count,3)
        self.assertIn('[Page 99]',source.pages[0])
        self.assertEqual(source.pages[1],'')
        self.assertEqual({c.page for c in source.chunks},{1,3})
        self.assertEqual(source.document_sha256,hashlib.sha256(self.path.read_bytes()).hexdigest())
        for item in source.chunks:
            self.assertEqual(item.text,source.pages[item.page-1][item.start:item.end])
            self.assertEqual(len(item.chunk_id),64)
        self.assertEqual(paper_reader.extract_pdf(self.path),paper_reader.extract_pdf_with_page_count(self.path)[0])
        self.assertEqual(paper_reader.extract_pdf_with_page_count(self.path),
            ('\n\n'.join(f'[Page {i}]\n{page}' for i,page in enumerate(source.pages,1)),3))
        self.assertTrue(source_bundle.verify_source(source,self.path))
        with self.assertRaises(dataclasses.FrozenInstanceError): source.page_count=4

    def test_stable_ids_overlap_and_no_cross_page(self):
        a=source_bundle.build_source(self.path,chunk_size=12,overlap=3)
        self.assertEqual(a,source_bundle.build_source(self.path,chunk_size=12,overlap=3))
        first=[x for x in a.chunks if x.page==1]
        self.assertEqual(first[1].start,first[0].end-3)
        self.assertEqual(first[0].text[-3:],first[1].text[:3])
        other=source_bundle.build_source(self.path,chunk_size=13,overlap=3)
        self.assertNotEqual(a.chunks[0].chunk_id,other.chunks[0].chunk_id)

    def test_lexical_matches_page_filter_and_tie_order(self):
        source=source_bundle.build_source(self.path,chunk_size=200,overlap=0)
        self.assertEqual([x.page for x in source_bundle.find_passages(source)],[1,3])
        self.assertEqual([x.page for x in source_bundle.find_passages(source,'BETA 123')],[1,3])
        self.assertEqual([x.page for x in source_bundle.find_passages(source,'DELTA',pages=[3])],[3])
        self.assertEqual(source_bundle.find_passages(source,'doesnotexist'),[])
        self.assertEqual(source_bundle.find_passages(source,pages=[2]),[])
        self.assertEqual(len(source_bundle.find_passages(source,limit=1)),1)
        for bad in ([0],[4],[True],['1']):
            with self.subTest(pages=bad),self.assertRaises(ValueError): source_bundle.find_passages(source,pages=bad)

    def test_modified_pdf_or_extraction_details_are_rejected(self):
        source=source_bundle.build_source(self.path)
        for update in ({'library_version':'other'}, {'extraction_policy':'other'},
                       {'pages':('edited',)+source.pages[1:]}):
            with self.subTest(update=update),self.assertRaisesRegex(ValueError,'changed'):
                source_bundle.verify_source(dataclasses.replace(source,**update),self.path)
        with self.path.open('ab') as stream: stream.write(b'changed')
        with self.assertRaisesRegex(ValueError,'changed'): source_bundle.verify_source(source,self.path)
        with patch.object(source_bundle,'_digest_current',return_value='0'*64):
            with self.assertRaisesRegex(ValueError,'changed during'): source_bundle.build_source(self.path)

    def test_limits_fail_closed(self):
        for options in ({'chunk_size':0},{'chunk_size':True},{'chunk_size':5,'overlap':5},{'overlap':-1}):
            with self.subTest(options=options),self.assertRaises(ValueError): source_bundle.build_source(self.path,**options)
        with patch.object(source_bundle,'MAX_PDF_BYTES',10):
            with self.assertRaisesRegex(ValueError,'50 MB'): source_bundle.build_source(self.path)
        with patch.object(source_bundle,'MAX_PAGES',1):
            with self.assertRaisesRegex(ValueError,'page count'): source_bundle.build_source(self.path)
        with patch.object(source_bundle,'MAX_TEXT_CHARS',1):
            with self.assertRaisesRegex(ValueError,'text exceeds'): source_bundle.build_source(self.path)
        with patch.object(source_bundle,'MAX_CHUNKS',1):
            with self.assertRaisesRegex(ValueError,'too many'): source_bundle.build_source(self.path,chunk_size=10,overlap=2)
        source=source_bundle.build_source(self.path)
        for query in ('x'*501,' '.join(['a']*65)):
            with self.assertRaises(ValueError): source_bundle.find_passages(source,query)
        for limit in (0,101,True):
            with self.assertRaises(ValueError): source_bundle.find_passages(source,limit=limit)

    def test_invalid_or_all_blank_pdf_preserves_legacy_behavior(self):
        blank=self.path.parent/'blank.pdf'
        with pymupdf.open() as doc:
            doc.new_page(); doc.save(blank)
        self.assertEqual(source_bundle.build_source(blank).pages,('',))
        with self.assertRaisesRegex(ValueError,'No text'): paper_reader.extract_pdf(blank)
        broken=self.path.parent/'broken.pdf'; broken.write_bytes(b'not a pdf')
        with self.assertRaises(ValueError): source_bundle.build_source(broken)


if __name__=='__main__': unittest.main()
