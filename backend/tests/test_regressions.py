import base64
import copy
import io
import json
import sqlite3
import struct
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import main
from config import config as app_config
from memory_knowledge_store import chat_context
from memory_knowledge_store.memory_store import MemoryStore
from memory_knowledge_store.knowledge import Knowledge


def gguf_string(value):
    raw = value.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def minimal_gguf():
    metadata = b"".join(
        chunk
        for key, value in (
            ("general.architecture", "test"),
            ("tokenizer.chat_template", "{{ messages }}"),
        )
        for chunk in (
            gguf_string(key),
            struct.pack("<I", 8),
            gguf_string(value),
        )
    )
    tensor = gguf_string("weight") + struct.pack("<IQI", 1, 32, 0) + struct.pack("<Q", 0)
    header = (
        b"GGUF"
        + struct.pack("<IQQ", 3, 1, 2)
        + metadata
        + tensor
    )
    return header + b"\0" * (-len(header) % 32) + b"\0" * 128


def text_pdf(text):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(300, 300)
    font = DictionaryObject({
        NameObject("/" + key): NameObject("/" + value)
        for key, value in {
            "Type": "Font", "Subtype": "Type1", "BaseFont": "Helvetica",
        }.items()
    })
    page["/Resources"][NameObject("/Font")] = DictionaryObject({
        NameObject("/F1"): font,
    })
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


class FailingCommitConnection:
    def __init__(self, db):
        self.db = db

    def __getattr__(self, name):
        return getattr(self.db, name)

    def __enter__(self):
        self.db.__enter__()
        return self

    def __exit__(self, exc_type, exc, traceback):
        if exc_type is None:
            self.db.commit()
        else:
            self.db.rollback()
        self.db.close()
        return False

    def commit(self):
        raise OSError("simulated disk failure")


class CharacterLlama:
    metadata = {
        "tokenizer.chat_template": (
            "{% for message in messages %}"
            "{{ message['role'] }}: {{ message['content'] }}\n"
            "{% endfor %}"
            "{% if add_generation_prompt %}assistant:{% endif %}"
        )
    }

    def __init__(self, context):
        self.context = context
        self.calls = 0

    def n_ctx(self):
        return self.context

    def token_eos(self):
        return -1

    def token_bos(self):
        return -1

    def tokenize(self, data, add_bos=False, special=False):
        text = data.decode("utf-8") if isinstance(data, bytes) else data
        return [ord(char) for char in text]

    def detokenize(self, tokens, special=False):
        return "".join(chr(token) for token in tokens).encode("utf-8")

    def create_chat_completion(self, **kwargs):
        self.calls += 1
        raw = {
            "summary": "合并正常",
            "facts": ["事实"],
            "preferences": [],
            "commitments": [],
            "constraints": [],
            "open_items": [],
            "verbatim": [],
        }
        yield {"choices": [{"delta": {"content": json.dumps(raw, ensure_ascii=False)}}]}


class MemoryVersionRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MemoryStore(Path(self.temp.name) / "memory.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_reused_name_does_not_inherit_expired_automatic_versions(self):
        stamp = time.time()
        self.store.learn([("显卡", "GTX 1080", 85)], stamp)
        self.store.learn([("显卡", "RTX 4060", 85)], stamp + 1)
        with closing(self.store.connect()) as db, db:
            db.execute(
                "UPDATE learned SET expires=? WHERE topic=?",
                (stamp - 1, "显卡"),
            )

        rows = self.store.notes("", "save", "显卡", "新手动值", None)

        self.assertIn(("显卡", "新手动值"), rows)
        self.assertEqual(self.store.versions("", "显卡"), [])
        self.assertEqual(self.store.automatic(), {})

    def test_active_automatic_versions_survive_conversion_to_manual(self):
        stamp = time.time()
        self.store.learn([("显卡", "GTX 1080", 85)], stamp)
        self.store.learn([("显卡", "RTX 4060", 85)], stamp + 1)

        self.store.notes("", "save", "显卡", "手动确认", "显卡")

        versions = self.store.versions("", "显卡")
        self.assertEqual([item["body"] for item in versions], ["RTX 4060", "GTX 1080"])


class ContextBudgetRegressionTests(unittest.TestCase):
    def test_small_context_keeps_some_room_for_a_system_prompt(self):
        maximum, reserve = main.system_prompt_token_budget(4096)
        self.assertGreater(maximum, 0)
        self.assertLessEqual(maximum + reserve, 4096 - 32)

    def test_normal_context_keeps_the_full_safety_reserve(self):
        maximum, reserve = main.system_prompt_token_budget(32768)
        self.assertEqual(reserve, main.SYSTEM_PROMPT_TOKEN_RESERVE)
        self.assertEqual(maximum, 32768 - 32 - main.SYSTEM_PROMPT_TOKEN_RESERVE)


class ContextCompressionRegressionTests(unittest.TestCase):
    def setUp(self):
        self.summary_tokens = app_config.SUMMARY_TOKENS
        self.memory_tokens = app_config.MEMORY_TOKENS

    def tearDown(self):
        app_config.SUMMARY_TOKENS = self.summary_tokens
        app_config.MEMORY_TOKENS = self.memory_tokens

    def _card(self, history, first, last, text):
        fields = chat_context._empty_card()
        fields["summary"] = text
        return chat_context._new_card(history, first, last, fields)

    def test_merge_input_is_fitted_to_a_small_context(self):
        app_config.SUMMARY_TOKENS = 256
        app_config.MEMORY_TOKENS = 512
        llm = CharacterLlama(1024)
        history = [
            {"role": "user", "content": "一"},
            {"role": "assistant", "content": "二"},
            {"role": "user", "content": "三"},
            {"role": "assistant", "content": "四"},
        ]
        earlier = self._card(history, 0, 2, "甲" * 210)
        later = self._card(history, 2, 4, "乙" * 210)

        merged = chat_context._merge_cards(
            llm, chat_context.token_counter(llm), history,
            earlier, later, lambda: None,
        )

        self.assertEqual((merged["from"], merged["to"]), (0, 4))
        self.assertTrue(merged["summary"])
        self.assertGreater(llm.calls, 0)

    def test_single_oversized_card_is_deterministically_compressed(self):
        app_config.SUMMARY_TOKENS = 512
        app_config.MEMORY_TOKENS = 256
        llm = CharacterLlama(1024)
        count = chat_context.token_counter(llm)
        history = [{"role": "user", "content": "问题"}]
        card = self._card(history, 0, 1, "甲" * 400)
        self.assertGreater(
            chat_context._memory_tokens([card], count, {"role": "system", "content": ""}),
            app_config.MEMORY_TOKENS,
        )

        shrunk = chat_context._shrink_card(
            llm, count, history, {"role": "system", "content": ""}, card
        )

        self.assertLessEqual(
            chat_context._memory_tokens(
                [shrunk], count, {"role": "system", "content": ""}
            ),
            app_config.MEMORY_TOKENS,
        )
        self.assertEqual(shrunk["digest"], card["digest"])


class SessionRevisionRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MemoryStore(Path(self.temp.name) / "memory.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_stale_page_cannot_overwrite_newer_messages(self):
        with patch.object(main.memory_store, "store", self.store):
            initial = {
                "id": "shared-chat",
                "messages": [
                    {"role": "user", "content": "问题"},
                    {"role": "assistant", "content": "初始回复"},
                ],
            }
            main.sessions("save", initial)
            self.assertEqual(initial["_revision"], 1)

            left = copy.deepcopy(main.sessions("read")[0])
            right = copy.deepcopy(left)
            left["messages"][-1]["content"] = "页面 A 的新回复"
            right["messages"][-1]["content"] = "页面 B 的旧回复"
            main.sessions("save", left)
            self.assertEqual(left["_revision"], 2)

            with self.assertRaises(main.SessionConflictError):
                main.sessions("save", right)

            stored = main.sessions("read")[0]
            self.assertEqual(stored["messages"][-1]["content"], "页面 A 的新回复")
            self.assertEqual(stored["_revision"], 2)

    def test_existing_database_gets_a_session_revision_column(self):
        path = Path(self.temp.name) / "old.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute(
                "CREATE TABLE sessions(id TEXT PRIMARY KEY, position INTEGER NOT NULL, extra TEXT NOT NULL)"
            )
            db.execute("INSERT INTO sessions VALUES('old',0,'{}')")
            db.commit()

        MemoryStore(path).connect().close()
        with closing(sqlite3.connect(path)) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(sessions)")}
            revision = db.execute(
                "SELECT revision FROM sessions WHERE id='old'"
            ).fetchone()[0]
        self.assertIn("revision", columns)
        self.assertEqual(revision, 0)

    def test_stale_save_does_not_resurrect_a_deleted_chat(self):
        with patch.object(main.memory_store, "store", self.store):
            chat = {
                "id": "deleted-chat",
                "messages": [
                    {"role": "user", "content": "问题"},
                    {"role": "assistant", "content": "回答"},
                ],
            }
            main.sessions("save", chat)
            stale = copy.deepcopy(main.sessions("read")[0])
            main.sessions("delete", {"id": chat["id"]})

            with self.assertRaises(main.SessionConflictError):
                main.sessions("save", stale)
            self.assertEqual(main.sessions("read"), [])

            stale["_recreate"] = True
            main.sessions("save", stale)
            restored = main.sessions("read")
            self.assertEqual(len(restored), 1)
            self.assertEqual(restored[0]["_revision"], 2)
            self.assertNotIn("_recreate", restored[0])


class ModelUploadRegressionTests(unittest.TestCase):
    def test_incomplete_split_group_keeps_already_uploaded_parts_visible(self):
        with tempfile.TemporaryDirectory() as temp:
            model_dir = Path(temp)
            (model_dir / "model-00002-of-00003.gguf").write_bytes(b"part two")
            with patch.object(main, "MODEL_DIR", model_dir):
                models = main.available_models()

            self.assertEqual(len(models), 1)
            self.assertEqual(models[0]["name"], "model-00001-of-00003.gguf")
            self.assertFalse(models[0]["complete"])
            self.assertEqual(
                models[0]["uploaded_parts"], ["model-00002-of-00003.gguf"]
            )

    def test_single_shard_split_model_is_probed_before_commit(self):
        with tempfile.TemporaryDirectory() as temp:
            model_dir = Path(temp)
            raw = minimal_gguf()
            headers = Message()
            headers["Host"] = next(iter(main.ALLOWED_HOSTS))
            headers["Content-Type"] = "application/octet-stream"
            headers["Content-Length"] = str(len(raw))
            headers["X-Upload-Id"] = "regression-upload-0001"

            handler = object.__new__(main.Handler)
            handler.headers = headers
            handler.rfile = io.BytesIO(raw)
            handler.wfile = io.BytesIO()
            handler.requestline = "POST /api/models/upload HTTP/1.1"
            handler.request_version = "HTTP/1.1"
            handler.command = "POST"
            handler.log_message = lambda *args: None
            handler.log_error = lambda *args: None
            request = urlsplit(
                "/api/models/upload?filename=tiny-00001-of-00001.gguf"
            )

            with patch.object(main, "MODEL_DIR", model_dir), patch.object(
                main, "probe_chat_model", side_effect=RuntimeError("unsupported")
            ) as probe:
                main.Handler.handle_model_upload(handler, request)

            probe.assert_called_once()
            response = handler.wfile.getvalue()
            self.assertIn(b"422", response.splitlines()[0])
            self.assertFalse((model_dir / "tiny-00001-of-00001.gguf").exists())
            self.assertEqual(list(model_dir.iterdir()), [])


class KnowledgeAtomicityRegressionTests(unittest.TestCase):
    def _fail_commit(self, kb):
        db = sqlite3.connect(kb.root / "documents.db")
        return patch.object(kb, "connect", lambda: FailingCommitConnection(db))

    def test_failed_replace_or_delete_keeps_sql_and_vectors_together(self):
        with tempfile.TemporaryDirectory() as temp:
            kb = Knowledge(Path(temp))
            try:
                base = kb.run({"action": "create", "name": "原子性"})["base"]
                pdf = base64.b64encode(text_pdf("old alpha")).decode()
                result = kb.run({
                    "action": "upload", "base": base, "name": "old.pdf",
                    "file": pdf,
                })
                doc = result["docs"][0]["id"]

                replacement = base64.b64encode(text_pdf("new gamma")).decode()
                with self._fail_commit(kb):
                    with self.assertRaises(OSError):
                        kb.run({
                            "action": "replace", "base": base, "doc": doc,
                            "name": "new.pdf", "file": replacement,
                        })
                self.assertEqual(
                    [item["name"] for item in kb.run({"action": "list"})["docs"]],
                    ["old.pdf"],
                )
                self.assertEqual(
                    kb.vectors().count(base, exact=True).count, 1
                )

                with self._fail_commit(kb):
                    with self.assertRaises(OSError):
                        kb.run({"action": "delete_doc", "base": base, "doc": doc})
                self.assertEqual(
                    [item["name"] for item in kb.run({"action": "list"})["docs"]],
                    ["old.pdf"],
                )
                self.assertEqual(
                    kb.vectors().count(base, exact=True).count, 1
                )

                kb.run({
                    "action": "replace", "base": base, "doc": doc,
                    "name": "new.pdf", "file": replacement,
                })
                self.assertEqual(
                    [item["name"] for item in kb.run({"action": "list"})["docs"]],
                    ["new.pdf"],
                )
                self.assertEqual(
                    kb.vectors().count(base, exact=True).count, 1
                )
                new_doc = kb.run({"action": "list"})["docs"][0]["id"]
                kb.run({"action": "delete_doc", "base": base, "doc": new_doc})
                self.assertEqual(kb.run({"action": "list"})["docs"], [])
                self.assertEqual(
                    kb.vectors().count(base, exact=True).count, 0
                )
                kb.run({"action": "delete", "base": base})
                self.assertEqual(kb.run({"action": "list"})["bases"], [])
                self.assertFalse(kb.vectors().collection_exists(base))
            finally:
                if kb.client is not None:
                    kb.client.close()


class RequestValidationRegressionTests(unittest.TestCase):
    def _handler(self, path, raw):
        headers = Message()
        headers["Host"] = next(iter(main.ALLOWED_HOSTS))
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(raw))
        handler = object.__new__(main.Handler)
        handler.path = path
        handler.headers = headers
        handler.rfile = io.BytesIO(raw)
        handler.wfile = io.BytesIO()
        handler.requestline = f"POST {path} HTTP/1.1"
        handler.request_version = "HTTP/1.1"
        handler.command = "POST"
        handler.log_message = lambda *args: None
        handler.log_error = lambda *args: None
        return handler

    def test_non_object_json_returns_bad_request(self):
        raw = b"[]"
        handler = self._handler("/api/settings", raw)

        main.Handler.do_POST(handler)

        response = handler.wfile.getvalue()
        self.assertIn(b"400", response.splitlines()[0])

    def test_invalid_session_revision_returns_bad_request(self):
        raw = b'{"action":"save","data":{"id":"x","_revision":"bad",' \
              b'"messages":[{"role":"user","content":"x"}]}}'
        handler = self._handler("/api/sessions", raw)

        main.Handler.do_POST(handler)

        response = handler.wfile.getvalue()
        self.assertIn(b"400", response.splitlines()[0])


class FrontendDetectionRegressionTests(unittest.TestCase):
    def test_only_local_chat_frontend_is_accepted(self):
        class Page(BaseHTTPRequestHandler):
            body = b"<html><head><title>Another Service</title></head></html>"

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(self.body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertFalse(main.frontend_ready(server.server_port))
            Page.body = b'<html><head><title>Local Chat \xe6\x9c\xac\xe5\x9c\xb0\xe5\xaf\xb9\xe8\xaf\x9d</title></head></html>'
            self.assertTrue(main.frontend_ready(server.server_port))
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
