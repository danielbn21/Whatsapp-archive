"""Thin wrapper: wa-crypt-tools decrypts, WhatsApp Chat Exporter renders."""
import hmac, html, json, os, re, shutil, sqlite3, subprocess, threading
from pathlib import Path
from flask import Flask, Response, abort, jsonify, request, send_from_directory

IMPORT, LIB = Path("/data/import"), Path("/data/library")
PASSWORD = os.environ["APP_PASSWORD"]
app = Flask(__name__, static_folder="static", static_url_path="/static")
status = {}  # backup name -> progress or error text
@app.before_request
def auth():
    if request.path == "/static/manifest.json" or request.path.startswith("/static/icon-"):
        return
    a = request.authorization
    if not a or not hmac.compare_digest((a.password or "").encode(), PASSWORD.encode()):
        return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="WhatsApp Archive"'})

def folder(name):
    if name != Path(name).name or name.startswith(".") or not (IMPORT / name).is_dir():
        abort(404)
    return IMPORT / name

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
    IMPORT.mkdir(parents=True, exist_ok=True)
    return jsonify([{"name": p.name, "ready": (LIB / p.name / "view.db").is_file(), "status": status.get(p.name, "")}
        for p in sorted(IMPORT.iterdir()) if (p / "Databases/msgstore.db.crypt15").is_file()])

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
    folder(name)
    path = LIB / name / "view.db"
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
    return send_from_directory(folder(name), file)
