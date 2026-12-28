"""SQLite storage for conversations, memory snapshots, notes and full-text search."""
import hashlib
import logging
import json
import re
import sqlite3
import time
from contextlib import closing
from threading import RLock

from config import config

ERRORS = (sqlite3.Error, OSError)


class PromptConflictError(RuntimeError):
    def __init__(self, content, revision):
        super().__init__("system prompt was changed")
        self.content = content
        self.revision = revision


def terms(text):
    for part in re.findall(r"[一-鿿]+|[a-z0-9_]+", text.lower()):
        if part[0].isascii() or len(part) == 1:
            yield part
        else:
            for i in range(len(part) - 1):
                yield part[i:i+2]


class MemoryStore:
    def __init__(self, path):
        self.path = path
        self.lock = RLock()
        self.working = {}
        self.ready = False
        self.index = None
        self.indexed = set()

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA foreign_keys=ON")
        if not self.ready:
            try:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS settings(
                        key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS sessions(
                        id TEXT PRIMARY KEY, position INTEGER NOT NULL, extra TEXT NOT NULL,
                        revision INTEGER NOT NULL DEFAULT 0);
                    CREATE TABLE IF NOT EXISTS messages(
                        session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
                        pos INTEGER, role TEXT NOT NULL, content TEXT NOT NULL, extra TEXT NOT NULL,
                        PRIMARY KEY(session_id,pos));
                    CREATE TABLE IF NOT EXISTS memory_cards(
                        session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
                        snapshot TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS migrations(name TEXT PRIMARY KEY);
                    CREATE TABLE IF NOT EXISTS notes(
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        scope TEXT NOT NULL, name TEXT NOT NULL, body TEXT NOT NULL,
                        UNIQUE(scope,name));
                    CREATE TABLE IF NOT EXISTS learned(
                        topic TEXT PRIMARY KEY, value TEXT NOT NULL, score INTEGER NOT NULL,
                        updated REAL NOT NULL, expires REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS note_versions(
                        id INTEGER PRIMARY KEY, scope TEXT NOT NULL, name TEXT NOT NULL,
                        old_name TEXT NOT NULL, body TEXT NOT NULL, saved REAL NOT NULL,
                        automatic INTEGER NOT NULL);
                    CREATE INDEX IF NOT EXISTS version_key ON note_versions(scope,name,id);
                    CREATE TABLE IF NOT EXISTS forgotten(
                        topic TEXT PRIMARY KEY, cutoff REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS learning(
                        id INTEGER PRIMARY KEY, enabled INTEGER, cutoff REAL);
                    INSERT OR IGNORE INTO learning VALUES(1,1,0);
                    CREATE TABLE IF NOT EXISTS spans(
                        chat TEXT PRIMARY KEY, size INTEGER, digest TEXT);
                    CREATE VIRTUAL TABLE IF NOT EXISTS lookup USING fts5(
                        chat UNINDEXED, pos UNINDEXED, offset UNINDEXED, words);
                """)
                columns = {
                    row[1] for row in db.execute("PRAGMA table_info(sessions)")
                }
                if "revision" not in columns:
                    db.execute(
                        "ALTER TABLE sessions ADD COLUMN revision INTEGER NOT NULL DEFAULT 0"
                    )
                if not db.execute("SELECT 1 FROM settings WHERE key='system_prompt'").fetchone():
                    for path in config.LEGACY_PROMPTS:
                        if path.is_file() and (text := path.read_text("utf-8-sig").strip()):
                            break
                    else:
                        text = ""
                    db.execute("INSERT OR IGNORE INTO settings VALUES('system_prompt',?)", (text,))
                    db.commit()
                self.ready = True
            except Exception:
                db.close()
                raise
        return db

    def system_prompt(self, content=None, expected_revision=None):
        """Read or atomically update the shared prompt, including intentional empty values."""
        with self.lock, closing(self.connect()) as db, db:
            if content is not None:
                db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT value FROM settings WHERE key='system_prompt'").fetchone()[0]
            revision = hashlib.sha256(current.encode("utf-8")).hexdigest()
            if content is None:
                return current, revision
            if expected_revision is not None and revision != expected_revision:
                raise PromptConflictError(current, revision)
            text = content.strip()
            db.execute("UPDATE settings SET value=? WHERE key='system_prompt'", (text,))
            return text, hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def read_chats(db, chat_id=None):
        where = "" if chat_id is None else " WHERE s.id=?"
        args = () if chat_id is None else (chat_id,)
        chats = {}
        for key, extra, snapshot, revision in db.execute("""
                SELECT s.id,s.extra,c.snapshot,s.revision FROM sessions s
                LEFT JOIN memory_cards c ON c.session_id=s.id
                """ + where + " ORDER BY s.position DESC", args):
            chat = dict(json.loads(extra), id=key, messages=[])
            chat["_revision"] = revision
            if snapshot is not None:
                chat["memory"] = json.loads(snapshot)
            chats[key] = chat
        for key, role, text, extra in db.execute("""
                SELECT session_id,role,content,extra FROM messages
                """ + ("" if chat_id is None else " WHERE session_id=?") +
                " ORDER BY session_id,pos", args):
            chats[key]["messages"].append(dict(json.loads(extra), role=role, content=text))
        return list(chats.values())

    @staticmethod
    def save_snapshot(db, key, memory):
        # Keep cards, checkpoints and their history fingerprint in one versioned snapshot.
        db.execute("INSERT OR REPLACE INTO memory_cards VALUES(?,?)",
                   (key, json.dumps(memory, ensure_ascii=False)))

    def save_chat(self, db, chat, position, revision=None):
        def extra(item, excluded):
            return json.dumps({k:v for k,v in item.items() if k not in excluded}, ensure_ascii=False)

        key = chat["id"]
        if revision is None:
            revision = 1
        db.execute("""INSERT INTO sessions(id,position,extra,revision) VALUES(?,?,?,?)
                      ON CONFLICT(id) DO UPDATE SET
                      position=excluded.position, extra=excluded.extra,
                      revision=excluded.revision""",
                   (key, position, extra(chat, {
                       "id", "messages", "memory", "_revision", "_recreate",
                   }),
                    revision))
        messages = chat["messages"]
        db.execute("DELETE FROM messages WHERE session_id=? AND pos>=?", (key,len(messages)))
        db.executemany("""INSERT INTO messages VALUES(?,?,?,?,?)
            ON CONFLICT(session_id,pos) DO UPDATE SET
                role=excluded.role, content=excluded.content, extra=excluded.extra
            WHERE role!=excluded.role OR content!=excluded.content OR extra!=excluded.extra""",
            ((key,i,m["role"],m["content"],extra(m, {"role","content"}))
             for i,m in enumerate(messages)))
        if "memory" in chat:
            self.save_snapshot(db, key, chat["memory"])
        else:
            db.execute("DELETE FROM memory_cards WHERE session_id=?", (key,))

    def import_chats(self, db, chats):
        ids = {row[0] for row in db.execute("SELECT id FROM sessions")}
        pos = db.execute("SELECT coalesce(min(position),0) FROM sessions").fetchone()[0]
        for chat in chats:
            if chat["id"] not in ids:
                pos -= 1
                self.save_chat(db, chat, pos)
                ids.add(chat["id"])

    def migrate(self, path, valid):
        if not path.is_file():
            return
        with self.lock, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM migrations WHERE name='session.json'").fetchone():
                return
            chats = json.loads(path.read_text("utf-8-sig"))
            if (not isinstance(chats,list) or not all(map(valid,chats)) or
                    len({c["id"] for c in chats}) != len(chats)):
                raise ValueError(f"会话格式无效或 ID 重复，未迁移：{path}")
            self.import_chats(db, chats)
            saved = {c["id"]:c for c in self.read_chats(db)}
            saved_without_revision = {
                key: {field: value for field, value in chat.items() if field != "_revision"}
                for key, chat in saved.items()
            }
            expected = [
                {field: value for field, value in chat.items() if field != "_revision"}
                for chat in chats
            ]
            if any(saved_without_revision.get(c["id"]) != c for c in expected):
                raise ValueError("旧会话与数据库记录冲突，迁移已回滚。")
            db.execute("INSERT INTO migrations VALUES('session.json')")

    def has_chat(self, key):
        with self.lock, closing(self.connect()) as db:
            return bool(db.execute("SELECT 1 FROM sessions WHERE id=?", (key,)).fetchone())

    def delete_chat(self, db, key):
        if not key:
            raise ValueError("缺少会话 ID")
        db.execute("DELETE FROM sessions WHERE id=?", (key,))
        db.execute("DELETE FROM notes WHERE scope=?", (key,))
        db.execute("DELETE FROM spans WHERE chat=?", (key,))
        db.execute("DELETE FROM lookup WHERE chat=?", (key,))
        db.execute("DELETE FROM note_versions WHERE scope=?", (key,))
        self.working.pop(key, None)

    def rules(self, values=None):
        with self.lock, closing(self.connect()) as db, db:
            if values is None:
                row = db.execute("SELECT value FROM settings WHERE key='memory_rules'").fetchone()
                return json.loads(row[0]) if row else dict(topics=[], days=[30,90,180], threshold=0.50)
            if not isinstance(values, dict):
                raise ValueError("记忆设置格式错误。")
            topics, days, threshold = (values.get(k) for k in ("topics","days","threshold"))
            if (not isinstance(topics,list) or len(topics)>20 or
                    any(not isinstance(t,str) or not re.fullmatch(r"[\w-]{1,16}",t) for t in topics)):
                raise ValueError("最多 20 个类别，每个限 1–16 个汉字、字母、数字、下划线或短横线。")
            if (not isinstance(days,list) or len(days)!=3 or
                    any(type(n) is not int or not 1<=n<=3650 for n in days) or days!=sorted(days)):
                raise ValueError("请按评分从低到高填写 1–3650 天，保留天数不能递减。")
            if type(threshold) not in (int,float) or not 0 <= threshold <= 1:
                raise ValueError("相关性阈值应在 0 到 1 之间。")
            result = dict(topics=list(dict.fromkeys(topics)),days=days,threshold=threshold)
            db.execute("INSERT OR REPLACE INTO settings VALUES('memory_rules',?)",(json.dumps(result),))
            return result

    @staticmethod
    def archive(db, scope, old, name, body):
        row = db.execute("SELECT body,0 FROM notes WHERE scope=? AND name=?", (scope,old)).fetchone()
        if not scope and not row:
            row = db.execute("SELECT value,1 FROM learned WHERE topic=? AND expires>?", (old,time.time())).fetchone()
        if row and (name != old or body != row[0]):
            db.execute("UPDATE note_versions SET name=? WHERE scope=? AND name=?", (name,scope,old))
            db.execute("""INSERT INTO note_versions(scope,name,old_name,body,saved,automatic)
                          VALUES(?,?,?,?,?,?)""", (scope,name,old,row[0],time.time(),row[1]))

    def versions(self, scope, name):
        with self.lock, closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute("""SELECT old_name,body,saved,automatic
                FROM note_versions WHERE scope=? AND name=? ORDER BY id DESC""", (scope,name))]

    def enabled(self):
        with self.lock, closing(self.connect()) as db:
            return bool(db.execute("SELECT enabled FROM learning WHERE id=1").fetchone()[0])

    def configure(self, enabled):
        if type(enabled) is not bool:
            raise ValueError
        with self.lock, closing(self.connect()) as db, db:
            db.execute("UPDATE learning SET enabled=?, cutoff=? WHERE id=1", (enabled, time.time()))

    def forget_auto(self, topic):
        with self.lock, closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO forgotten VALUES(?,?)", (topic, time.time()))
            if db.execute("DELETE FROM learned WHERE topic=?", (topic,)).rowcount:
                db.execute("DELETE FROM note_versions WHERE scope='' AND name=?", (topic,))
                self.clear_index()

    def learn(self, items, stamp):
        if not items:
            return
        durations = self.rules()["days"]
        with self.lock, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            enabled, cutoff = db.execute("SELECT enabled,cutoff FROM learning WHERE id=1").fetchone()
            if not enabled or stamp <= cutoff:
                return
            for key, value, score in items:
                if not 70 <= score <= 100:
                    continue
                if db.execute("SELECT 1 FROM forgotten WHERE topic=? AND cutoff>=?",
                              (key, stamp)).fetchone():
                    continue
                if db.execute("SELECT 1 FROM notes WHERE scope='' AND name=?", (key,)).fetchone():
                    continue
                previous = db.execute("SELECT value,score,updated,expires FROM learned WHERE topic=?",
                                      (key,)).fetchone()
                if previous:
                    if stamp <= previous[2]:
                        continue
                    if previous[0] == value and previous[3] > stamp:
                        score = min(100, max(score, previous[1]) + 3)
                if previous and previous[3] <= stamp:
                    db.execute("DELETE FROM note_versions WHERE scope='' AND name=?", (key,))
                else:
                    self.archive(db, "", key, key, value)
                days = durations[2 if score >= 90 else 1 if score >= 80 else 0]
                db.execute("INSERT OR REPLACE INTO learned VALUES(?,?,?,?,?)",
                           (key, value, score, stamp, stamp + days * 86400))

    def automatic(self):
        now = time.time()
        with self.lock, closing(self.connect()) as db, db:
            db.execute("""DELETE FROM note_versions WHERE scope='' AND name IN
                          (SELECT topic FROM learned WHERE expires<=?)""", (now,))
            if db.execute("DELETE FROM learned WHERE expires<=?", (now,)).rowcount:
                self.clear_index()
            return {key: {"score":score, "expires":expires, "updated":updated, "value":value}
                    for key, value, score, updated, expires in db.execute(
                        "SELECT * FROM learned ORDER BY score DESC, updated DESC")}

    def notes(self, scope, action="list", name="", body="", original=None):
        if not all(isinstance(x, str) for x in (scope, name, body)):
            raise ValueError
        name, body = name.strip(), body.strip()
        if action not in ("list", "save", "delete") or len(scope) > 128:
            raise ValueError
        if action != "list" and not 1 <= len(name) <= 48:
            raise ValueError
        if action == "save" and not 1 <= len(body) <= 400:
            raise ValueError
        with self.lock, closing(self.connect()) as db, db:
            if action == "save":
                if original is not None and not isinstance(original, str):
                    raise ValueError
                previous = "" if original is None else original
                def exists(key):
                    return db.execute("SELECT 1 FROM notes WHERE scope=? AND name=?", (scope,key)).fetchone() or (
                        not scope and db.execute("SELECT 1 FROM learned WHERE topic=? AND expires>?",
                                                 (key,time.time())).fetchone())
                if previous and not exists(previous):
                    raise ValueError("该记忆已失效，请刷新。")
                if previous != name and exists(name):
                    raise ValueError("名称已存在，请编辑已有记忆或换个名称。")
            if action == "save":
                if not scope:
                    # Reusing the name of an expired automatic memory must
                    # not attach its old versions to a new manual memory.
                    stale = db.execute(
                        "SELECT 1 FROM learned WHERE topic=? AND expires<=?",
                        (name, time.time()),
                    ).fetchone()
                    manual = db.execute(
                        "SELECT 1 FROM notes WHERE scope='' AND name=?",
                        (name,),
                    ).fetchone()
                    if stale and not manual:
                        db.execute(
                            "DELETE FROM note_versions WHERE scope='' AND name=?",
                            (name,),
                        )
                self.archive(db, scope, original or name, name, body)
                if original and original != name:
                    db.execute("DELETE FROM notes WHERE scope=? AND name=?", (scope,original))
                    if not scope:
                        db.execute("INSERT OR REPLACE INTO forgotten VALUES(?,?)", (original,time.time()))
                        db.execute("DELETE FROM learned WHERE topic=?", (original,))
            if not scope and action != "list":
                # An older in-flight extraction must not undo a manual decision.
                db.execute("INSERT OR REPLACE INTO forgotten VALUES(?,?)", (name, time.time()))
                db.execute("DELETE FROM learned WHERE topic=?", (name,))
            if action == "save":
                db.execute("INSERT OR REPLACE INTO notes(scope,name,body) VALUES(?,?,?)",
                           (scope, name, body))
            elif action == "delete":
                db.execute("DELETE FROM notes WHERE scope=? AND name=?", (scope, name))
                db.execute("DELETE FROM note_versions WHERE scope=? AND name=?", (scope, name))
                if not scope:
                    self.clear_index()
            rows = db.execute("SELECT name,body FROM notes WHERE scope=? ORDER BY id DESC",
                              (scope,)).fetchall()
            if scope:
                self.working[scope] = rows
            else:
                db.commit()
                rows.extend((key, item["value"]) for key, item in self.automatic().items())
            return rows

    def sync(self, chat, history, fingerprint):
        """Index only archived messages. Rebuild if the saved prefix changed."""
        with self.lock, closing(self.connect()) as db, db:
            prior = db.execute("SELECT size,digest FROM spans WHERE chat=?", (chat,)).fetchone()
            start = 0
            if prior:
                size, digest = prior
                if size <= len(history) and fingerprint(history[:size]) == digest:
                    start = size
                    if size == len(history):
                        return
                else:
                    db.execute("DELETE FROM lookup WHERE chat=?", (chat,))
            if not history and not prior:
                return
            db.executemany("INSERT INTO lookup VALUES(?,?,?,?)", (
                (chat, i, offset, " ".join(terms(text[offset:offset+240])))
                for i in range(start, len(history))
                for text in [history[i]["content"]]
                for offset in range(0, len(text), 220)
            ))
            db.execute("INSERT OR REPLACE INTO spans VALUES(?,?,?)",
                       (chat, len(history), fingerprint(history)))

    def prune(self, live):
        with self.lock, closing(self.connect()) as db, db:
            ids = db.execute("SELECT chat FROM spans UNION SELECT scope FROM notes WHERE scope != ''")
            for (chat,) in ids.fetchall():
                if chat not in live:
                    for table, field in (("lookup","chat"), ("spans","chat"), ("notes","scope"), ("note_versions","scope")):
                        db.execute(f"DELETE FROM {table} WHERE {field}=?", (chat,))
                    self.working.pop(chat, None)

    def clear_index(self):
        if self.index is not None:
            self.index.close()
            self.index = None
        self.indexed.clear()

    def semantic_scores(self, rows, question):
        # SQLite owns the data. Each process maintains a disposable, isolated index.
        from .knowledge import store as encoder
        from qdrant_client import QdrantClient, models
        from uuid import uuid5, NAMESPACE_URL
        if self.index is None:
            client = QdrantClient(location=":memory:")
            client.create_collection("long_term", vectors_config=models.VectorParams(
                size=512, distance=models.Distance.COSINE))
            self.index = client
        entries = {str(uuid5(NAMESPACE_URL, json.dumps(row))): row for row in rows}
        stale = self.indexed - entries.keys()
        if stale:
            self.index.delete("long_term", points_selector=list(stale))
            self.indexed -= stale
        missing = list(entries.keys() - self.indexed)
        with encoder.lock:
            for i in range(0,len(missing),16):
                ids = missing[i:i+16]
                vectors = encoder.encode(["：".join(entries[key]) for key in ids])
                self.index.upsert("long_term", points=[
                    models.PointStruct(id=key,vector=v) for key,v in zip(ids,vectors)])
                self.indexed.update(ids)
            vector = encoder.encode(["为这个句子生成表示以用于检索相关文章：" + question[:480]])[0]
        hits = self.index.query_points("long_term", query=vector, limit=24).points
        return {entries[h.id]:h.score for h in hits if h.id in entries}

    def rank_long_term(self, rows, question, query):
        if not rows:
            self.clear_index()
            return []
        threshold = self.rules()["threshold"]
        try:
            scores = self.semantic_scores(rows, question)
        except Exception as exc:
            logging.warning("长期记忆向量检索不可用，改用关键词 (%s)", type(exc).__name__)
            self.clear_index()
            scores = {}
        ranked = []
        for row in rows:
            name, body = row
            text = (name+" "+body).lower()
            overlap = sum(t in text for t in query)
            keyword = overlap / max(1,len(query))
            similarity = scores.get(row, 0)
            score = max(keyword, min(1, similarity + 0.12*keyword))
            if name.lower() in question.lower() or name in ("称呼","回答语言","回答风格","计量单位"):
                score = 1.0
            elif not scores and overlap:
                score = max(score,0.7)
            if score >= threshold:
                ranked.append((score,row))
        ranked.sort(key=lambda pair:pair[0], reverse=True)
        return [row for _,row in ranked[:6]]

    def recall(self, chat, history, cut, cli=False):
        query = list(dict.fromkeys(t for t in terms(history[-1]["content"][:1000])
                                   if len(t) > 1 or t.isdigit()))[:32]
        with self.lock:
            local = [] if cli else self.working.get(chat)
            if chat and local is None:
                local = self.notes(chat)
            shared = self.notes("")
            if not self.enabled():
                hidden = self.automatic()
                shared = [row for row in shared if row[0] not in hidden]
            def score(row):
                return sum(t in " ".join(row).lower() for t in query)
            result = [("当前任务", key + "：" + body)
                      for key, body in sorted(local or [], key=score, reverse=True)[:6]]
            relevant = self.rank_long_term(shared,history[-1]["content"],query)
            result.extend(("长期记忆",key+"："+body) for key,body in relevant)
            if not chat or not cut or not query:
                return result
            if cli:
                matches = []
                for i, msg in enumerate(history[:cut]):
                    text = msg["content"].lower()
                    found = [text.find(t) for t in query if t in text]
                    if found:
                        matches.append((len(found), i, max(0, min(found)-60)))
                for _, i, offset in sorted(matches, reverse=True)[:6]:
                    msg = history[i]
                    result.append(("历史摘录", f"第{i+1}条 {msg['role']}：" + msg["content"][offset:offset+240]))
                return result
            with closing(self.connect()) as db:
                hits = db.execute("""SELECT pos,offset FROM lookup
                    WHERE lookup MATCH ? AND chat=? AND pos<?
                    ORDER BY rank, pos DESC LIMIT 6""",
                    (" OR ".join('"' + t + '"' for t in query), chat, cut))
                for i, offset in hits:
                    msg = history[i]
                    snippet = msg["content"][offset:offset+240]
                    if any(t in snippet.lower() for t in query):
                        result.append(("历史摘录", f"第{i+1}条 {msg['role']}：{snippet}"))
            return result


store = MemoryStore(config.SQLITE_DIR / "memory.db")
