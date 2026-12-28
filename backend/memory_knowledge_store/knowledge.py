"""Offline PDF retrieval. Serialize access to the embedded Qdrant client."""
import base64
import hashlib
import io
import logging
import sqlite3
import uuid
from contextlib import closing
from threading import RLock

from config import config
from .memory_store import terms

logger = logging.getLogger(__name__)


class KnowledgeError(Exception):
    pass


class Knowledge:
    def __init__(self, root):
        self.root = root
        self.vector_dir = root / "Qdrant_local_store"
        self.lock = RLock()
        self.client = None
        self.session = None

    def connect(self):
        self.root.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.root / "documents.db")
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE IF NOT EXISTS bases(id TEXT PRIMARY KEY, name TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS docs(id TEXT PRIMARY KEY, base TEXT, name TEXT,
                digest TEXT, pages INTEGER, chunks INTEGER, UNIQUE(base,digest));
            CREATE TABLE IF NOT EXISTS chunks(id TEXT PRIMARY KEY, doc TEXT, page INTEGER, body TEXT);
            CREATE TABLE IF NOT EXISTS originals(doc TEXT PRIMARY KEY, pdf BLOB NOT NULL);
            CREATE INDEX IF NOT EXISTS by_doc ON chunks(doc);
            CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(tokens,base UNINDEXED);
        """)
        return db

    def vectors(self):
        if self.client is None:
            from qdrant_client import QdrantClient
            self.client = QdrantClient(path=str(self.vector_dir),
                                       force_disable_check_same_thread=True)
        return self.client

    def encode(self, texts):
        import numpy as np
        if self.session is None:
            import onnxruntime as ort
            from tokenizers import Tokenizer
            path = config.EMBEDDING_DIR
            for filename in ("tokenizer.json", "model_quantized.onnx"):
                if not (path / filename).is_file():
                    raise KnowledgeError(f"缺少向量模型文件：{path / filename}")
            self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
            self.tokenizer.enable_truncation(max_length=512)
            self.tokenizer.enable_padding()
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 4
            self.session = ort.InferenceSession(str(path / "model_quantized.onnx"), opts,
                                                providers=["CPUExecutionProvider"])
        batch = self.tokenizer.encode_batch(texts)
        ids = np.array([x.ids for x in batch], dtype=np.int64)
        mask = np.array([x.attention_mask for x in batch], dtype=np.int64)
        output = self.session.run(None, dict(input_ids=ids, attention_mask=mask,
                                             token_type_ids=np.zeros_like(ids)))[0][:, 0]
        return (output / np.linalg.norm(output, axis=1, keepdims=True)).tolist()

    def run(self, data):
        with self.lock, closing(self.connect()) as db, db:
            action = data.get("action")
            base = data.get("base")
            if action in ("create", "rename"):
                name = data.get("name")
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
                    raise KnowledgeError("请输入 1 至 60 字的知识库名称。")
                try:
                    if action == "create":
                        base = uuid.uuid4().hex
                        db.execute("INSERT INTO bases VALUES (?,?)", (base, name.strip()))
                    elif not isinstance(base, str) or not db.execute(
                            "UPDATE bases SET name=? WHERE id=?", (name.strip(), base)).rowcount:
                        raise KnowledgeError("知识库不存在。")
                except sqlite3.IntegrityError:
                    raise KnowledgeError("知识库名称已存在。")
            elif action != "list":
                if not isinstance(base, str) or not db.execute(
                        "SELECT 1 FROM bases WHERE id=?", (base,)).fetchone():
                    raise KnowledgeError("知识库不存在。")
                doc = data.get("doc")
                if action in ("preview", "rename_doc", "delete_doc", "replace"):
                    if not isinstance(doc, str) or not db.execute(
                            "SELECT 1 FROM docs WHERE id=? AND base=?", (doc, base)).fetchone():
                        raise KnowledgeError("文档不存在。")
                if action == "preview":
                    row = db.execute("SELECT pdf FROM originals WHERE doc=?", (doc,)).fetchone()
                    if row:
                        return row[0]
                    return dict(parts=[dict(r) for r in db.execute(
                        "SELECT page,body FROM chunks WHERE doc=? ORDER BY rowid", (doc,))])
                elif action == "rename_doc":
                    name = data.get("name")
                    if not isinstance(name, str) or not 4 < len(name.strip()) <= 255 or not name.strip().lower().endswith(".pdf"):
                        raise KnowledgeError("请输入有效的 PDF 文件名。")
                    db.execute("UPDATE docs SET name=? WHERE id=?", (name.strip(),doc))
                elif action == "delete_doc":
                    ids = self.remove_doc(db, base, doc, delete_vectors=False)
                    db.commit()
                    self.delete_vectors(base, ids)
                elif action == "delete":
                    db.execute("DELETE FROM words WHERE base=?", (base,))
                    for table in ("chunks", "originals"):
                        db.execute(f"DELETE FROM {table} WHERE doc IN (SELECT id FROM docs WHERE base=?)", (base,))
                    db.execute("DELETE FROM docs WHERE base=?", (base,))
                    db.execute("DELETE FROM bases WHERE id=?", (base,))
                    db.commit()
                    self.drop_vectors(base)
                    base = ""
                elif action in ("upload", "replace"):
                    self.upload(db, base, data)
                elif action == "search":
                    return self.search(db, base, data["query"])
                else:
                    raise KnowledgeError("未知操作。")
            return dict(base=base, bases=[dict(r) for r in db.execute("SELECT * FROM bases")],
                        docs=[dict(r) for r in db.execute(
                            "SELECT id,base,name,pages,chunks FROM docs ORDER BY rowid DESC")])

    def delete_vectors(self, base, ids):
        if not ids:
            return
        try:
            self.vectors().delete(base, points_selector=ids)
        except Exception as exc:
            # Stale points are ignored because their SQL chunks are gone.
            logger.warning("清理知识库向量失败 (%s)", type(exc).__name__)

    def drop_vectors(self, base):
        try:
            if self.vector_dir.exists() and self.vectors().collection_exists(base):
                client = self.vectors()
                # Qdrant Local 1.21 drops the reference without closing
                # SQLite first. Windows cannot unlink an open database.
                client._client.collections[base].close()
                client.delete_collection(base)
        except Exception as exc:
            logger.warning("清理知识库向量集合失败 (%s)", type(exc).__name__)

    def remove_doc(self, db, base, doc, delete_vectors=True):
        ids = [r[0] for r in db.execute("SELECT id FROM chunks WHERE doc=?", (doc,))]
        db.execute("DELETE FROM words WHERE rowid IN (SELECT rowid FROM chunks WHERE doc=?)", (doc,))
        db.execute("DELETE FROM chunks WHERE doc=?", (doc,))
        db.execute("DELETE FROM originals WHERE doc=?", (doc,))
        db.execute("DELETE FROM docs WHERE id=? AND base=?", (doc,base))
        if delete_vectors:
            self.delete_vectors(base, ids)
        return ids

    def upload(self, db, base, data):
        from pypdf import PdfReader
        from qdrant_client.models import Distance, VectorParams, PointStruct
        name = data.get("name")
        if not isinstance(name, str) or len(name) > 255 or not name.lower().endswith(".pdf"):
            raise KnowledgeError("请选择 PDF 文件。")
        try:
            raw = data.get("raw")
            if not isinstance(raw, bytes):
                raw = base64.b64decode(data["file"], validate=True)
            if len(raw) > 20 * 1024**2 or not raw.startswith(b"%PDF-"):
                raise KnowledgeError("请上传 20 MB 以内的有效 PDF。")
            digest = hashlib.sha256(raw).hexdigest()
            duplicate = db.execute("SELECT id FROM docs WHERE base=? AND digest=?", (base,digest)).fetchone()
            if duplicate:
                if data["action"] == "replace" and duplicate[0] == data["doc"]:
                    db.execute("INSERT OR REPLACE INTO originals VALUES (?,?)", (duplicate[0],raw))
                    db.execute("UPDATE docs SET name=? WHERE id=?", (name,duplicate[0]))
                    return
                raise KnowledgeError("该 PDF 已在此知识库中。")
            pdf = PdfReader(io.BytesIO(raw))
            if pdf.is_encrypted:
                raise KnowledgeError("请先解除 PDF 加密。")
            if len(pdf.pages) > 500:
                raise KnowledgeError("单个 PDF 最多 500 页，请分拆后上传。")
            rows = []
            doc = uuid.uuid4().hex
            for page, obj in enumerate(pdf.pages, 1):
                text = " ".join((obj.extract_text() or "").split())
                for start in range(0, len(text), 360):
                    rows.append((str(uuid.uuid4()), doc, page, text[start:start+420]))
                    if len(rows) > 5000:
                        raise KnowledgeError("提取文字过多，请分拆 PDF。")
                    if start + 420 >= len(text):
                        break
        except KnowledgeError:
            raise
        except Exception as exc:
            raise KnowledgeError("无法读取 PDF，请检查文件是否损坏。") from exc
        if not rows:
            raise KnowledgeError("没有可提取的文字，扫描件请先做 OCR。")
        client = self.vectors()
        if not client.collection_exists(base):
            client.create_collection(base, vectors_config=VectorParams(size=512, distance=Distance.COSINE))
        db.execute("INSERT INTO docs VALUES (?,?,?,?,?,?)",
                   (doc, base, name, digest, len(pdf.pages), len(rows)))
        db.execute("INSERT INTO originals VALUES (?,?)", (doc,raw))
        old_ids = []
        try:
            for i in range(0, len(rows), 16):
                batch = rows[i:i+16]
                vectors = self.encode([r[3] for r in batch])
                client.upsert(base, points=[PointStruct(id=r[0], vector=v)
                                            for r,v in zip(batch, vectors)])
                for row in batch:
                    key = db.execute("INSERT INTO chunks VALUES (?,?,?,?)", row).lastrowid
                    db.execute("INSERT INTO words(rowid,tokens,base) VALUES (?,?,?)",
                               (key, " ".join(terms(row[3])), base))
            if data["action"] == "replace":
                old_ids = self.remove_doc(db, base, data["doc"], delete_vectors=False)
            db.commit()
        except Exception:
            try:
                client.delete(base, points_selector=[r[0] for r in rows])
            except Exception as exc:
                logger.warning("回滚知识库向量失败 (%s)", type(exc).__name__)
            raise
        # SQLite is authoritative. Delete old points only after its commit so
        # a failed replacement can still roll back to the original index.
        self.delete_vectors(base, old_ids)

    def search(self, db, base, query):
        if not db.execute("SELECT 1 FROM docs WHERE base=?", (base,)).fetchone():
            raise KnowledgeError("知识库为空，请先上传 PDF。")
        query = query[:480]
        vector = self.encode(["为这个句子生成表示以用于检索相关文章：" + query])[0]
        semantic = self.vectors().query_points(base, query=vector, limit=12).points
        tokens = list(dict.fromkeys(terms(query)))[:64]
        lexical = []
        if tokens:
            match = " OR ".join('"' + t + '"' for t in tokens)
            lexical = db.execute("""SELECT chunks.id FROM words JOIN chunks ON chunks.rowid=words.rowid
                WHERE words MATCH ? AND words.base=? ORDER BY rank LIMIT 12""", (match,base))
        scores = {}
        for ranking in ([p.id for p in semantic], [r[0] for r in lexical]):
            for rank, key in enumerate(ranking):
                scores[key] = scores.get(key, 0) + 1 / (10 + rank)
        hits = []
        for key in sorted(scores, key=scores.get, reverse=True):
            row = db.execute("""SELECT name,page,body FROM chunks JOIN docs ON chunks.doc=docs.id
                                WHERE chunks.id=? AND base=?""", (key,base)).fetchone()
            if row:
                hits.append(dict(row))
            if len(hits) == 4:
                break
        if not hits:
            raise KnowledgeError("未找到可用的文档片段。")
        return hits


store = Knowledge(config.KNOWLEDGE_DIR)


def self_test():
    import tempfile
    from pathlib import Path
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    pdf = PdfWriter()
    font = DictionaryObject({NameObject("/"+k): NameObject("/"+v)
                             for k,v in dict(Type="Font",Subtype="Type1",BaseFont="Helvetica").items()})
    for word in ("Apple", "Pine"):
        page = pdf.add_blank_page(300, 300)
        page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"):font})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({word} 739) Tj ET".encode())
        page[NameObject("/Contents")] = pdf._add_object(stream)
    buf = io.BytesIO()
    pdf.write(buf)
    with tempfile.TemporaryDirectory() as tmp:
        kb = Knowledge(Path(tmp))
        base = kb.run(dict(action="create",name="测试"))["base"]
        kb.run(dict(action="upload",base=base,name="test.pdf",file=base64.b64encode(buf.getvalue())))
        kb.client.close()
        kb = Knowledge(Path(tmp))
        hits = kb.run(dict(action="search",base=base,query="Pine"))
        kb.client.close()
        if hits[0]["page"] != 2 or len(hits) != 2:
            raise RuntimeError(hits)
        print("Knowledge self-test OK")
