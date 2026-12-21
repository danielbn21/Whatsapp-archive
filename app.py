"""Thin wrapper: wa-crypt-tools decrypts, WhatsApp Chat Exporter renders."""
import hmac, html, json, os, re, shutil, sqlite3, subprocess, threading, zipfile
from pathlib import Path
from functools import lru_cache
from werkzeug.security import check_password_hash, generate_password_hash
from flask import Flask, Response, abort, jsonify, request, send_from_directory

IMPORT, LIB = Path("/data/import"), Path("/data/library")
PASSWORD = os.environ["APP_PASSWORD"]
app = Flask(__name__, static_folder="static", static_url_path="/static")
status = {}  # backup name -> progress or error text
CONF = Path("/data/settings.json")
def conf(): return json.loads(CONF.read_text()) if CONF.is_file() else {}
def save(**new):
    tmp = CONF.with_suffix(".tmp")
    tmp.write_text(json.dumps(conf() | new)); tmp.replace(CONF)

checked = lru_cache(32)(check_password_hash)  # hashing on every media request is slow
def valid(user, password):
    c = conf()
    if "hash" in c: return user == c["user"] and checked(c["hash"], password)
    return hmac.compare_digest(password.encode(), PASSWORD.encode())

@app.before_request
def auth():
    if request.path == "/static/manifest.json" or request.path.startswith("/static/icon-"):
        return
    a = request.authorization
    if not a or not valid(a.username or "", a.password or ""):
        return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="WhatsApp Archive"'})

def folder(name, root=IMPORT):
    if name != Path(name).name or name.startswith(".") or not (root / name).is_dir():
        abort(404)
    return root / name

def merged(name):
    f = LIB / name / "merged.json"
    return json.loads(f.read_text()) if f.is_file() else None

def run(cmd, key=None, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, errors="replace")
    if r.returncode:
        log = (r.stdout + r.stderr)[-3000:]
        print(log.replace(key, "<key>") if key else log, flush=True)
        raise RuntimeError(f"{cmd[0]} failed. See the container log.")

def clean(text):
    if not isinstance(text, str): return None
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"\s*<br\s*/?>", "\n", text)))

def convert(source, target):
    target.unlink(missing_ok=True)
    db = sqlite3.connect(target)
    db.executescript("""CREATE TABLE chat(id INTEGER PRIMARY KEY, name, phone, grp, ts, last);
      CREATE TABLE msg(n INTEGER PRIMARY KEY, chat, me, ts, sender, text, file, mime, quote, meta);
      CREATE INDEX msg_chat ON msg(chat, n);""")
    for cid, (jid, c) in enumerate(json.loads(source.read_text()).items()):
        rows = []
        for m in sorted(c["messages"].values(), key=lambda m: m["timestamp"]):
            text, file = m.get("data"), None
            if m.get("media") and not m.get("meta") and isinstance(text, str) and "Media/" in text:
                file, text = text[text.index("Media/"):], None
            quoted = m.get("quoted_data") or ("Attachment" if m.get("reply") else None)
            ts = m["timestamp"] / 1000 if m["timestamp"] > 1e11 else m["timestamp"]
            rows.append((cid, bool(m.get("from_me")), ts, m.get("sender"), clean(m.get("caption") or text),
                         file, m.get("mime"), clean(quoted), bool(m.get("meta")) and not m.get("media")))
        if not rows: continue
        db.executemany("INSERT INTO msg(chat,me,ts,sender,text,file,mime,quote,meta) VALUES(?,?,?,?,?,?,?,?,?)", rows)
        phone = jid.split("@")[0]
        db.execute("INSERT INTO chat VALUES(?,?,?,?,?,?)", (cid, c.get("name") or "+" + phone, phone,
                   jid.endswith("@g.us"), rows[-1][2], rows[-1][4] or "Attachment"))
    db.commit(); db.close()

def build(name, key):
    try:
        src, lib = IMPORT / name, LIB / name
        new = lib / "html.new"
        shutil.rmtree(new, ignore_errors=True)
        lib.mkdir(parents=True, exist_ok=True)
        status[name] = "Decrypting…"
        for enc, out in (("Databases/msgstore.db.crypt15", "msgstore.db"), ("Backups/wa.db.crypt15", "wa.db")):
            if (src / enc).is_file():
                (lib / out).unlink(missing_ok=True)
                run(["wadecrypt", key, str(src / enc), str(lib / out)], key)
        status[name] = "Reading chats and media (this can take a long time)…"
        # An existing folder of this name stops the exporter copying all the media
        (new / name).mkdir(parents=True)
        cmd = ["wtsexporter", "-a", "-d", str(lib / "msgstore.db"), "-m", str(src), "-o", str(new),
               "--no-html", "-j", str(new / "result.json"), "--no-avatar"]
        if (lib / "wa.db").exists(): cmd += ["-w", str(lib / "wa.db")]
        if (src / "contacts.vcf").is_file():
            cmd += ["--enrich-from-vcards", str(src / "contacts.vcf"), "--default-country-code", "972"]
        run(cmd, cwd=lib)
        status[name] = "Indexing…"
        convert(new / "result.json", lib / "view.tmp")
        (lib / "view.tmp").replace(lib / "view.db")
        shutil.rmtree(new, ignore_errors=True)
        shutil.rmtree(lib / "html", ignore_errors=True)
        status.pop(name)
    except Exception as e:
        status[name] = f"Failed: {e}"

@app.get("/")
def home(): return app.send_static_file("index.html")

@app.get("/sw.js")
def sw(): return app.send_static_file("sw.js")

@app.get("/api/backups")
def backups():
    IMPORT.mkdir(parents=True, exist_ok=True); LIB.mkdir(parents=True, exist_ok=True)
    names = {p.name for p in IMPORT.iterdir() if (p / "Databases/msgstore.db.crypt15").is_file()}
    names |= {p.name for p in LIB.iterdir() if merged(p.name)} | set(status)
    into = {src: n for n in sorted(names) if (m := merged(n)) and m["verified"] for src in m["sources"]}
    return jsonify([{"name": n, "ready": (LIB / n / "view.db").is_file(), "status": status.get(n, ""),
                     "merged": merged(n), "into": into.get(n)} for n in sorted(names)])

def upload_folder(name):
    if not re.fullmatch(r"(?!\.)[\w .-]{1,60}", name) or merged(name):
        abort(400, "bad name")
    return IMPORT / name

@app.get("/api/upload/<name>")
def uploaded(name):
    root = upload_folder(name)
    return jsonify({f.relative_to(root).as_posix(): f.stat().st_size for f in root.rglob("*") if f.is_file()})

def unzip_media(archive, root):
    count = 0
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            parts = item.filename.split("/")
            if "Media" in parts: parts = parts[parts.index("Media"):]
            elif parts[0].startswith("WhatsApp "): parts = ["Media", *parts]
            else: continue
            if item.is_dir() or "\\" in item.filename or any(p in ("", ".", "..") for p in parts): continue
            dest = root.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(dest.name + ".part")  # replacing leaves merged copies untouched
            with z.open(item) as src, part.open("wb") as out:
                shutil.copyfileobj(src, out)
            part.replace(dest)
            count += 1
    return count

# PUT cannot be sent cross-site without permission, which protects the saved login
@app.put("/api/upload/<name>/<path:file>")
def upload(name, file):
    allowed = file in ("media.zip", "Databases/msgstore.db.crypt15", "Backups/wa.db.crypt15", "contacts.vcf") or file.startswith("Media/")
    if not allowed or "\\" in file or any(p in ("", ".", "..") for p in file.split("/")):
        abort(400)
    dest = upload_folder(name) / file
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with part.open("wb") as f:
        shutil.copyfileobj(request.stream, f, 1 << 20)
    part.replace(dest)
    if file == "media.zip":
        try:
            count = unzip_media(dest, dest.parent)
        except Exception:
            return jsonify(error="Could not unpack the zip. Check the file and free disk space."), 400
        finally:
            dest.unlink(missing_ok=True)
        if not count:
            return jsonify(error="The zip has no Media folder or WhatsApp media folders."), 400
    return jsonify(ok=True)

@app.post("/api/import")
def start():
    body = request.get_json()
    name, key = body.get("name", ""), re.sub(r"\s", "", body.get("key", ""))
    folder(name)
    if not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        return jsonify(error="The key must be 64 characters (0-9, a-f)."), 400
    if status.get(name, "Failed").startswith("Failed"):
        status[name] = "Starting…"
        threading.Thread(target=build, args=(name, key), daemon=True).start()
    return jsonify(ok=True)

def query(name, sql, args=()):
    path = folder(name, LIB) / "view.db"
    if not path.is_file(): abort(404)
    db = sqlite3.connect(path); db.row_factory = sqlite3.Row
    db.create_function("has", 2, lambda t, q: q in (t or "").casefold())
    try: return [dict(r) for r in db.execute(sql, args)]
    finally: db.close()

@app.get("/api/<name>/chats")
def chats(name):
    return jsonify(query(name, "SELECT * FROM chat ORDER BY ts DESC"))

@app.get("/api/<name>/chat/<int:chat>")
def messages(name, chat):
    a = request.args
    after, around = a.get("after", type=int), a.get("around", type=int)
    sql = "SELECT * FROM msg WHERE chat=? AND "
    older = sql + "n<? ORDER BY n DESC LIMIT ?"
    newer = sql + "n>? ORDER BY n LIMIT ?"
    if after is not None:
        return jsonify(query(name, newer, (chat, after, 80)))
    if around is not None:
        return jsonify(query(name, older, (chat, around, 40))[::-1] + query(name, newer, (chat, around - 1, 40)))
    return jsonify(query(name, older, (chat, a.get("before", 2**62, type=int), 80))[::-1])

@app.get("/api/<name>/search")
def search(name):
    q, chat = request.args.get("q", "").casefold(), request.args.get("chat", type=int)
    return jsonify(query(name, "SELECT * FROM msg WHERE (? IS NULL OR chat=?) AND has(text,?) ORDER BY ts DESC LIMIT 200", (chat, chat, q)))

@app.get("/media/<name>/<path:file>")
def media(name, file):
    if not file.startswith("Media/"): abort(404)
    return send_from_directory(folder(name, LIB if merged(name) else IMPORT), file)

@app.get("/api/<name>/info/<int:chat>")
def info(name, chat):
    q = lambda sql: query(name, sql, (chat,))
    return jsonify(
        total=q("SELECT count(*) c FROM msg WHERE chat=?")[0]["c"],
        members=[r["sender"] for r in q("SELECT DISTINCT sender FROM msg WHERE chat=? AND me=0 AND sender IS NOT NULL ORDER BY 1")],
        files=q("SELECT n,file,mime FROM msg WHERE chat=? AND file IS NOT NULL ORDER BY n DESC"),
        links=q("SELECT n,text FROM msg WHERE chat=? AND text LIKE '%http%' ORDER BY n DESC"))

@app.get("/api/settings")
def settings():
    return jsonify(user=conf().get("user", request.authorization.username), active=conf().get("active"))

@app.post("/api/active")
def active():
    name = request.get_json()["name"]; folder(name, LIB); save(active=name)
    return jsonify(ok=True)

@app.post("/api/password")
def password():
    b = request.get_json()
    user, new = b.get("user", "").strip(), b.get("password", "")
    if not valid(request.authorization.username, b.get("current", "")):
        return jsonify(error="Current password is wrong."), 400
    if not user or ":" in user or len(new) < 8:
        return jsonify(error="Enter a username (no colon) and a password of 8+ characters."), 400
    save(user=user, hash=generate_password_hash(new))
    return jsonify(ok=True)

def merge(name, sources):
    try:
        out = LIB / name
        out.mkdir(parents=True)
        db = sqlite3.connect(out / "view.tmp")
        db.executescript("""CREATE TABLE chat(id INTEGER PRIMARY KEY, name, phone, grp, ts, last);
          CREATE TABLE msg(n INTEGER PRIMARY KEY, chat, me, ts, sender, text, file, mime, quote, meta);
          CREATE TEMP TABLE t AS SELECT * FROM msg WHERE 0;""")
        ids, counts = {}, []
        newest = sorted(sources, key=lambda n: -query(n, "SELECT max(ts) t FROM chat")[0]["t"])
        for src in newest:
            for c in query(src, "SELECT * FROM chat"):
                key = (c["phone"], c["grp"])
                if key not in ids:
                    ids[key] = len(ids)
                    db.execute("INSERT INTO chat VALUES(?,?,?,?,0,'')", (ids[key], c["name"], *key))
                elif c["name"] != "+" + c["phone"]:
                    db.execute("UPDATE chat SET name=? WHERE id=? AND name=?", (c["name"], ids[key], "+" + c["phone"]))
                rows = query(src, "SELECT * FROM msg WHERE chat=?", (c["id"],))
                counts.append(len(rows))
                db.executemany("INSERT INTO t VALUES(NULL,?,:me,:ts,:sender,:text,:file,:mime,:quote,:meta)".replace("?", ":cid"),
                               [r | {"cid": ids[key]} for r in rows])
            status[name] = f"Copying media from {src}…"
            root = LIB / src if merged(src) else IMPORT / src
            for f in (root / "Media").rglob("*"):
                dest = out / f.relative_to(root)
                if f.is_file() and not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    try: os.link(f, dest)  # no extra disk space; survives deleting the original
                    except OSError: shutil.copy2(f, dest)
        status[name] = "Removing duplicates…"
        db.executescript("""CREATE INDEX temp.ti ON t(chat,ts,me);
          DELETE FROM t WHERE file IS NULL AND mime IS NOT NULL AND EXISTS
            (SELECT 1 FROM t f WHERE f.chat=t.chat AND f.ts=t.ts AND f.me=t.me AND f.file IS NOT NULL);
          INSERT INTO msg(chat,me,ts,sender,text,file,mime,quote,meta)
            SELECT chat,me,ts,max(sender),text,file,max(mime),max(quote),meta FROM t
            GROUP BY chat,me,ts,text,file,meta ORDER BY chat,ts;
          CREATE INDEX msg_chat ON msg(chat,n);
          UPDATE chat SET (ts,last)=(SELECT ts,coalesce(text,'Attachment') FROM msg WHERE chat=chat.id ORDER BY n DESC LIMIT 1);""")
        total = db.execute("SELECT count(*) FROM msg").fetchone()[0]
        db.commit(); db.close()
        (out / "view.tmp").replace(out / "view.db")
        (out / "merged.json").write_text(json.dumps({"sources": sources, "verified": False,
            "read": sum(counts), "total": total}))
        status.pop(name)
    except Exception as e:
        status[name] = f"Failed: {e}"

@app.post("/api/merge")
def start_merge():
    b = request.get_json()
    name, sources = b.get("name", "").strip(), list(dict.fromkeys(b.get("sources", [])))
    if not re.fullmatch(r"[\w -]{1,60}", name) or (IMPORT / name).exists() or (LIB / name).exists() or name in status:
        return jsonify(error="Choose a new name using letters, numbers, spaces or dashes."), 400
    if len(sources) < 2 or not all((folder(n, LIB) / "view.db").is_file() for n in sources):
        return jsonify(error="Select at least two imported backups."), 400
    status[name] = "Merging…"
    threading.Thread(target=merge, args=(name, sources), daemon=True).start()
    return jsonify(ok=True)

@app.post("/api/verify")
def verify():
    name = request.get_json()["name"]; m = merged(name) or abort(404)
    (LIB / name / "merged.json").write_text(json.dumps(m | {"verified": True}))
    return jsonify(ok=True)

@app.post("/api/delete")
def delete():
    name = request.get_json()["name"]
    if name != Path(name).name or name.startswith(".") or not name:
        abort(404)
    if name == conf().get("active") or any(not s.startswith("Failed") for s in status.values()):
        return jsonify(error="Can't delete the active backup, or while a task is running."), 400
    for root in (IMPORT, LIB):
        shutil.rmtree(root / name, ignore_errors=True)
    return jsonify(ok=True)
