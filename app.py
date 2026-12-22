"""Thin wrapper: wa-crypt-tools decrypts, WhatsApp Chat Exporter renders."""
import hmac, html, json, os, re, shutil, sqlite3, subprocess, threading, zipfile
from pathlib import Path
from functools import lru_cache
from werkzeug.security import check_password_hash, generate_password_hash
import secrets, time
from datetime import timedelta
from flask import Flask, abort, g, jsonify, redirect, request, send_from_directory, session

DATA = Path("/data")
PASSWORD = os.environ["APP_PASSWORD"]
app = Flask(__name__, static_folder="static", static_url_path="/static")
status = {}  # backup name -> progress or error text
CONF, LOCK, fails = DATA / "settings.json", threading.RLock(), {}
DATA.mkdir(parents=True, exist_ok=True)
if not (DATA / "secret").is_file():
    (DATA / "secret").write_text(secrets.token_hex(32))
app.secret_key = (DATA / "secret").read_text()
app.config.update(SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=timedelta(days=30))

def write(c):
    tmp = CONF.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, indent=1)); tmp.replace(CONF)

def conf():
    with LOCK:
        c = json.loads(CONF.read_text()) if CONF.is_file() else {}
        reset = DATA / "reset-admin"
        if "users" not in c:  # first start, or upgrade from the single login
            old = c.get("active")
            c = {"users": {"main": {"name": c.get("user", "admin"), "role": "admin", "active": old and "main:" + old,
                 "hash": c.get("hash") or generate_password_hash(PASSWORD)}}}
            write(c)
        if reset.is_file():
            c["users"]["main"].update(name="admin", hash=generate_password_hash(PASSWORD))
            write(c); reset.unlink()
        return c

def update(uid, **new):
    with LOCK:
        c = conf(); c["users"].setdefault(uid, {}).update(new); write(c)

def root(uid): return DATA if uid == "main" else DATA / "users" / uid
def in_dir(full): uid, n = full.split(":", 1); return root(uid) / "import" / n
def lib_dir(full): uid, n = full.split(":", 1); return root(uid) / "library" / n

def own(name):
    """Turn a name into owner:name and refuse other people's backups."""
    uid, n = name.split(":", 1) if ":" in name else (g.uid, name)
    if (uid != g.uid and not g.admin) or uid not in conf()["users"] or ":" in n or n != Path(n).name or n.startswith(".") or not n:
        abort(404)
    return f"{uid}:{n}"

def admin():
    if not g.admin: abort(403)

@app.before_request
def auth():
    p = request.path
    if p in ("/login", "/api/login", "/sw.js", "/static/style.css", "/static/manifest.json") or p.startswith("/static/icon-"):
        return
    uid = session.get("uid")
    user = conf()["users"].get(uid)
    if not user or session.get("stamp") != user["hash"][-16:]:  # a password change signs out
        return (jsonify(error="Please sign in."), 401) if p.startswith(("/api/", "/media/")) else redirect("/login")
    g.uid, g.user, g.admin = uid, user, user["role"] == "admin"
    if request.view_args and "name" in request.view_args:
        request.view_args["name"] = own(request.view_args["name"])

def folder(name, kind=in_dir):
    if not kind(name).is_dir(): abort(404)
    return kind(name)

def merged(name):
    f = lib_dir(name) / "merged.json"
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

ENCRYPTED = (("Databases/msgstore.db.crypt15", "msgstore.db"), ("Backups/wa.db.crypt15", "wa.db"))

def needs_key(name):
    """True if there is an encrypted file that has not been decrypted since it arrived."""
    src, lib = in_dir(name), lib_dir(name)
    if not (lib / "msgstore.db").is_file(): return True
    # ctime, because copying by hand (rsync -a) keeps the old modification time
    return any((src / enc).is_file() and (not (lib / out).is_file() or (src / enc).stat().st_ctime > (lib / out).stat().st_mtime)
               for enc, out in ENCRYPTED)

def contents(name):
    src, media = in_dir(name), in_dir(name) / "Media"
    return {"wa": (src / "Backups/wa.db.crypt15").is_file(), "vcf": (src / "contacts.vcf").is_file(),
            "media": media.is_dir() and any(media.iterdir())}

def build(name, key):
    try:
        src, lib = in_dir(name), lib_dir(name)
        new = lib / "html.new"
        shutil.rmtree(new, ignore_errors=True)
        lib.mkdir(parents=True, exist_ok=True)
        if key:  # without one, the databases decrypted last time are used again
            status[name] = "Decrypting…"
            for enc, out in ENCRYPTED:
                if (src / enc).is_file():
                    part = lib / (out + ".part")  # a wrong key leaves the last good copy alone
                    part.unlink(missing_ok=True)
                    run(["wadecrypt", key, str(src / enc), str(part)], key)
                    part.replace(lib / out)
        status[name] = "Reading chats and media (this can take a long time)…"
        # An existing folder of this name stops the exporter copying all the media
        (new / src.name).mkdir(parents=True)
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
        (lib / "changed").unlink(missing_ok=True)
        status.pop(name)
    except Exception as e:
        status[name] = f"Failed: {e}"

@app.get("/")
def home(): return app.send_static_file("index.html")

@app.get("/sw.js")
def sw(): return app.send_static_file("sw.js")

@app.get("/api/backups")
def backups():
    found = []
    for uid, u in conf()["users"].items():
        if uid != g.uid and not g.admin: continue
        imp, libs = root(uid) / "import", root(uid) / "library"
        imp.mkdir(parents=True, exist_ok=True); libs.mkdir(parents=True, exist_ok=True)
        names = {p.name for p in imp.iterdir() if (p / "Databases/msgstore.db.crypt15").is_file()}
        names |= {p.name for p in libs.iterdir() if (p / "merged.json").is_file()}
        names |= {k.split(":", 1)[1] for k in list(status) if k.startswith(uid + ":")}
        info = {n: merged(f"{uid}:{n}") for n in sorted(names)}
        into = {s: n for n, m in info.items() if m and m["verified"] for s in m["sources"]}
        found += [{"name": f"{uid}:{n}", "label": n, "owner": None if uid == g.uid else u["name"],
                   "ready": (libs / n / "view.db").is_file(), "status": status.get(f"{uid}:{n}", ""),
                   "merged": m, "into": into.get(n), "has": contents(f"{uid}:{n}"),
                   "changed": (libs / n / "changed").is_file(), "needs_key": needs_key(f"{uid}:{n}")}
                  for n, m in info.items()]
    return jsonify(sorted(found, key=lambda b: b["owner"] or ""))

def upload_folder(name):
    if not re.fullmatch(r"(?!\.)[\w .-]{1,60}", name.split(":", 1)[1]) or merged(name):
        abort(400, "bad name")
    return in_dir(name)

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
    if not status.get(name, "Failed").startswith("Failed"):
        return jsonify(error="This backup is being indexed. Try again when it finishes."), 409
    dest = upload_folder(name) / file
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with part.open("wb") as f:
        shutil.copyfileobj(request.stream, f, 1 << 20)
    part.replace(dest)
    if (lib_dir(name) / "view.db").is_file():
        (lib_dir(name) / "changed").touch()  # the index is now behind the files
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
    name, key = own(body.get("name", "")), re.sub(r"\s", "", body.get("key", ""))
    folder(name)
    if key and not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        return jsonify(error="The key must be 64 characters (0-9, a-f)."), 400
    if not key and needs_key(name):
        return jsonify(error="Enter the 64-digit key. It is needed to decrypt new database files."), 400
    if status.get(name, "Failed").startswith("Failed"):
        status[name] = "Starting…"
        threading.Thread(target=build, args=(name, key), daemon=True).start()
    return jsonify(ok=True)

def query(name, sql, args=()):
    path = folder(name, lib_dir) / "view.db"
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
    return send_from_directory(folder(name, lib_dir if merged(name) else in_dir), file)

@app.get("/api/<name>/info/<int:chat>")
def info(name, chat):
    q = lambda sql: query(name, sql, (chat,))
    return jsonify(
        total=q("SELECT count(*) c FROM msg WHERE chat=?")[0]["c"],
        members=[r["sender"] for r in q("SELECT DISTINCT sender FROM msg WHERE chat=? AND me=0 AND sender IS NOT NULL ORDER BY 1")],
        files=q("SELECT n,file,mime FROM msg WHERE chat=? AND file IS NOT NULL ORDER BY n DESC"),
        links=q("SELECT n,text FROM msg WHERE chat=? AND text LIKE '%http%' ORDER BY n DESC"))

@app.get("/login")
def login_page(): return app.send_static_file("login.html")

@app.post("/api/login")
def login():
    b = request.get_json()
    name, pw = b.get("user", "").strip().casefold(), b.get("password", "")
    conf()  # applies a pending admin reset
    count, since = fails.get((request.remote_addr, name), (0, 0))
    if count >= 5 and time.time() - since < 60:
        return jsonify(error="Too many attempts. Wait a minute."), 429
    for uid, u in conf()["users"].items():
        if u["name"].casefold() == name and check_password_hash(u["hash"], pw):
            fails.pop((request.remote_addr, name), None)
            session.clear(); session.permanent = True
            session.update(uid=uid, stamp=u["hash"][-16:])
            return jsonify(ok=True)
    fails[(request.remote_addr, name)] = (count + 1, time.time())
    return jsonify(error="Wrong username or password."), 401

@app.post("/api/logout")
def logout():
    request.get_json(); session.clear()
    return jsonify(ok=True)

@app.get("/api/settings")
def settings():
    return jsonify(user=g.user["name"], admin=g.admin, active=g.user.get("active"),
                   folder="data/import" if g.uid == "main" else f"data/users/{g.uid}/import")

@app.post("/api/active")
def active():
    name = own(request.get_json()["name"]); folder(name, lib_dir); update(g.uid, active=name)
    return jsonify(ok=True)

def taken(name, skip):
    return any(u["name"].casefold() == name.casefold() for i, u in conf()["users"].items() if i != skip)

@app.post("/api/password")
def password():
    b = request.get_json()
    user, new = b.get("user", "").strip(), b.get("password", "")
    if not check_password_hash(g.user["hash"], b.get("current", "")):
        return jsonify(error="Current password is wrong."), 400
    if not user or len(new) < 8 or taken(user, g.uid):
        return jsonify(error="Use a free username and a password of 8+ characters."), 400
    update(g.uid, name=user, hash=generate_password_hash(new))
    return jsonify(ok=True)

@app.get("/api/users")
def users():
    admin()
    return jsonify([{"id": i, "name": u["name"], "role": u["role"]} for i, u in conf()["users"].items()])

@app.post("/api/users")
def add_user():
    admin()
    b = request.get_json()
    name, pw = b.get("name", "").strip(), b.get("password", "")
    uid = name.lower()
    with LOCK:
        if not re.fullmatch(r"[a-z0-9_-]{1,30}", uid) or uid == "main" or uid in conf()["users"] or taken(name, None) or len(pw) < 8:
            return jsonify(error="Use a new username (letters, numbers, - or _) and a password of 8+ characters."), 400
        update(uid, name=name, role="admin" if b.get("admin") else "user", hash=generate_password_hash(pw))
    (root(uid) / "import").mkdir(parents=True, exist_ok=True)
    return jsonify(ok=True)

@app.post("/api/users/<uid>/password")
def reset_password(uid):
    admin()
    pw = request.get_json().get("password", "")
    if uid not in conf()["users"] or len(pw) < 8:
        return jsonify(error="The password needs 8+ characters."), 400
    update(uid, hash=generate_password_hash(pw))
    return jsonify(ok=True)

@app.post("/api/users/<uid>/delete")
def delete_user(uid):
    admin(); request.get_json()
    if uid in ("main", g.uid):
        return jsonify(error="This account can't be deleted."), 400
    with LOCK:
        c = conf(); c["users"].pop(uid, None); write(c)
    return jsonify(ok=True)

def merge(name, sources):
    try:
        out = lib_dir(name)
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
            root = lib_dir(src) if merged(src) else in_dir(src)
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
        (out / "merged.json").write_text(json.dumps({"sources": [s.split(":", 1)[1] for s in sources], "verified": False,
            "read": sum(counts), "total": total}))
        status.pop(name)
    except Exception as e:
        status[name] = f"Failed: {e}"

@app.post("/api/merge")
def start_merge():
    b = request.get_json()
    plain = b.get("name", "").strip()
    sources = list(dict.fromkeys(own(n) for n in b.get("sources", [])))
    if len(sources) < 2 or len({s.split(":")[0] for s in sources}) > 1 or not all((lib_dir(s) / "view.db").is_file() for s in sources):
        return jsonify(error="Select at least two imported backups belonging to the same user."), 400
    name = sources[0].split(":")[0] + ":" + plain
    if not re.fullmatch(r"[\w -]{1,60}", plain) or in_dir(name).exists() or lib_dir(name).exists() or name in status:
        return jsonify(error="Choose a new name using letters, numbers, spaces or dashes."), 400
    status[name] = "Merging…"
    threading.Thread(target=merge, args=(name, sources), daemon=True).start()
    return jsonify(ok=True)

@app.post("/api/verify")
def verify():
    name = own(request.get_json()["name"]); m = merged(name) or abort(404)
    (lib_dir(name) / "merged.json").write_text(json.dumps(m | {"verified": True}))
    return jsonify(ok=True)

def busy():
    return any(not s.startswith("Failed") for s in status.values())

def relabel(uid, old, new):
    """Point merge records and everyone's main archive at the new name (None: deleted)."""
    for f in (root(uid) / "library").glob("*/merged.json"):
        m = json.loads(f.read_text())
        m["sources"] = [(new or old + " (deleted)") if s == old else s for s in m["sources"]]
        f.write_text(json.dumps(m))
    for i, u in conf()["users"].items():
        if u.get("active") == f"{uid}:{old}":
            update(i, active=new and f"{uid}:{new}")

@app.post("/api/rename")
def rename():
    b = request.get_json()
    name = own(b.get("name", ""))
    uid, old = name.split(":", 1)
    new = b.get("to", "").strip()
    target = f"{uid}:{new}"
    if busy():
        return jsonify(error="Wait for the running task to finish."), 400
    if not re.fullmatch(r"(?!\.)[\w .-]{1,60}", new) or in_dir(target).exists() or lib_dir(target).exists():
        return jsonify(error="Choose an unused name: letters, numbers, spaces, dots or dashes."), 400
    with LOCK:
        for path in (in_dir, lib_dir):
            if path(name).exists(): path(name).rename(path(target))
        status.pop(name, None)
        relabel(uid, old, new)
    return jsonify(ok=True)

@app.post("/api/delete")
def delete():
    name = own(request.get_json()["name"])
    if busy():
        return jsonify(error="Wait for the running task to finish."), 400
    with LOCK:
        for path in (in_dir(name), lib_dir(name)):
            shutil.rmtree(path, ignore_errors=True)
        status.pop(name, None)
        relabel(*name.split(":", 1), None)
    return jsonify(ok=True)
