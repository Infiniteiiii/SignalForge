from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch

import pymupdf
import local_retrieval as retrieval
import source_bundle


class Response:
    status=200
    def __init__(self,body):self.data=json.dumps(body).encode()
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,n):return self.data[:n]


class FakeOllama:
    def __init__(self):self.digest='a'*64;self.calls=[];self.transform=None;self.tag_digests=[]
    def open(self,request,timeout):
        url=request.full_url
        payload=None if request.data is None else json.loads(request.data)
        self.calls.append((url,request.get_method(),payload,timeout))
        if url==retrieval.TAGS:
            digest=self.tag_digests.pop(0) if self.tag_digests else self.digest
            return Response({'models':[{'name':retrieval.MODEL,'digest':digest}]})
        if url!=retrieval.EMBED: raise AssertionError('Unexpected endpoint')
        vectors=[]
        for text in payload['input']:
            vectors.append([0,1] if ('BETA' in text or text.startswith('task:')) else [1,0])
        body={'model':payload['model'],'embeddings':vectors}
        if self.transform:body=self.transform(body)
        return Response(body)


class LocalRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.pdf=self.root/'paper.pdf';self.cache=self.root/'cache.sqlite'
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40,50),'ALPHA secret source fixture')
            doc.new_page().insert_text((40,50),'BETA other passage')
            doc.save(self.pdf)
        self.source=source_bundle.build_source(self.pdf,chunk_size=200,overlap=0)
        self.fake=FakeOllama();self.patch=patch('local_retrieval.build_opener',return_value=self.fake)
        self.patch.start();self.addCleanup(self.patch.stop)

    def test_rank_cache_reuse_and_no_raw_source_or_query(self):
        first=retrieval.build_index(self.source,self.cache)
        self.assertFalse(first.cache_hit);self.assertEqual(first.dimensions,2)
        hits=retrieval.search(first,'query not stored',limit=2)
        self.assertEqual([h.passage.page for h in hits],[2,1])
        self.assertAlmostEqual(hits[0].score,1.0)
        embeds=sum(url==retrieval.EMBED for url,_,_,_ in self.fake.calls)
        second=retrieval.build_index(self.source,self.cache)
        self.assertTrue(second.cache_hit)
        self.assertEqual(embeds,sum(url==retrieval.EMBED for url,_,_,_ in self.fake.calls))
        for url,method,payload,timeout in self.fake.calls:
            self.assertIn(url,(retrieval.TAGS,retrieval.EMBED));self.assertIn(method,('GET','POST'))
            self.assertLessEqual(timeout,60)
            if payload:
                self.assertFalse(payload['truncate']);self.assertLessEqual(len(payload['input']),16)
        raw=self.cache.read_bytes()
        self.assertNotIn(b'secret source fixture',raw);self.assertNotIn(b'query not stored',raw)

    def test_model_digest_and_source_identity_invalidate_cache(self):
        first=retrieval.build_index(self.source,self.cache)
        self.fake.digest='b'*64
        with self.assertRaisesRegex(ValueError,'changed'):retrieval.search(first,'x')
        next_index=retrieval.build_index(self.source,self.cache)
        self.assertFalse(next_index.cache_hit);self.assertEqual(next_index.digest,'b'*64)
        other=source_bundle.build_source(self.pdf,chunk_size=10,overlap=0)
        self.assertFalse(retrieval.build_index(other,self.cache).cache_hit)

    def test_corrupt_cache_fails_closed(self):
        retrieval.build_index(self.source,self.cache)
        with closing(sqlite3.connect(self.cache)) as db:
            db.execute("UPDATE entries SET vectors='[[1,0],[0,1]]'");db.commit()
        with self.assertRaisesRegex(ValueError,'cache.*invalid'):
            retrieval.build_index(self.source,self.cache)

    def test_model_change_during_index_is_not_published(self):
        self.fake.tag_digests=['a'*64,'b'*64]
        with self.assertRaisesRegex(ValueError,'changed'):retrieval.build_index(self.source,self.cache)
        with closing(sqlite3.connect(self.cache)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM entries').fetchone()[0],0)

    def test_response_shapes_nan_zero_and_dimensions_fail(self):
        variants=[lambda b:{**b,'model':'wrong'},lambda b:{**b,'embeddings':b['embeddings'][:1]},
                  lambda b:{**b,'embeddings':[[0,0],[1,0]]},lambda b:{**b,'embeddings':[[float('nan'),1],[1,0]]},
                  lambda b:{**b,'embeddings':[[1,0],[1,0,0]]}]
        for variant in variants:
            self.fake.transform=variant
            with self.subTest(variant=variant),self.assertRaises(ValueError):retrieval.build_index(self.source,self.root/(str(id(variant))+'.sqlite'))

    def test_source_query_and_model_limits(self):
        too_many=replace(self.source,chunks=(self.source.chunks[0],)*513)
        with self.assertRaisesRegex(ValueError,'512'):retrieval.build_index(too_many,self.cache)
        corrupted=replace(self.source,chunks=tuple(reversed(self.source.chunks)))
        with self.assertRaisesRegex(ValueError,'ordering'):retrieval.build_index(corrupted,self.cache)
        with self.assertRaises(ValueError):retrieval.build_index(self.source,self.cache,model='not-a-tag')
        index=retrieval.build_index(self.source,self.cache)
        for query,limit in [('',5),('x'*501,5),('valid',True),('valid',21)]:
            with self.subTest(query=query[:4],limit=limit),self.assertRaises(ValueError):retrieval.search(index,query,limit)

    def test_cloud_tags_and_offline_service_never_create_a_cache(self):
        from urllib.error import URLError
        with self.assertRaisesRegex(ValueError,'only the local'):
            retrieval.build_index(self.source,self.cache,model='example:cloud')
        self.assertEqual(self.fake.calls,[])
        self.assertFalse(self.cache.exists())
        with patch.object(self.fake,'open',side_effect=URLError('offline')):
            with self.assertRaisesRegex(ValueError,'local Ollama'):
                retrieval.build_index(self.source,self.cache)
        self.assertFalse(self.cache.exists())


if __name__=='__main__':unittest.main()
