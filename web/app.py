"""ntpdash-admin: turns HTTP into helper requests. Holds no secrets and makes no decisions about
who may do what: the helper checks the session, CSRF token and password on every request."""
import json
import os
import socket

from flask import Flask, jsonify, request

HELPER = os.environ.get("NTPDASH_HELPER", "/run/ntpdash-helper.sock")
ORIGINS = set(os.environ.get("NTPDASH_ORIGINS", "").split())
COOKIE = "__Host-ntpdash"
STATUS = {"invalid": 400, "unauthenticated": 401, "denied": 401, "forbidden": 403, "conflict": 409, "drift": 409, "busy": 409,
          "rejected": 422, "failed": 502, "throttled": 429, "unavailable": 503}

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 32768


def ask(message):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(110)
            s.connect(HELPER)
            s.sendall(json.dumps(message).encode() + b"\n")
            s.shutdown(socket.SHUT_WR)
            with s.makefile("rb") as fh:
                return json.loads(fh.read())
    except (OSError, ValueError):
        return {"ok": False, "code": "unavailable", "message": "The admin helper is not responding."}


def base():
    return {"token": request.cookies.get(COOKIE), "csrf": request.headers.get("X-CSRF-Token"),
            "addr": request.headers.get("X-Real-IP", "?"), "background": request.headers.get("X-Background") == "1"}


def reply(result):
    status = 200 if result["ok"] else STATUS.get(result["code"], 500)
    r = jsonify(result["data"] if result["ok"] else {"code": result["code"], "message": result["message"]})
    r.status_code = status
    return r


@app.before_request
def same_origin_json():
    if request.method != "POST":
        return None
    if request.headers.get("Origin") not in ORIGINS:
        return reply({"ok": False, "code": "forbidden", "message": "The request came from another site."})
    if request.mimetype != "application/json" or not isinstance(request.get_json(silent=True), dict):
        return reply({"ok": False, "code": "invalid", "message": "The request must be JSON."})
    return None


@app.after_request
def no_store(r):
    r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/admin/api/session")
def session():
    return reply(ask({**base(), "op": "session"}))


@app.post("/admin/api/login")
def login():
    result = ask({"op": "login", "addr": base()["addr"], "args": request.get_json()})
    token = result["data"].pop("token") if result["ok"] else None
    max_age = result["data"].pop("max_age", None) if token else None  # none: until the browser closes
    r = reply(result)
    if token:
        r.set_cookie(COOKIE, token, max_age=max_age, secure=True, httponly=True, samesite="Strict", path="/")
    return r


@app.post("/admin/api/logout")
def logout():
    r = reply(ask({**base(), "op": "logout"}))
    r.set_cookie(COOKIE, "", max_age=0, secure=True, httponly=True, samesite="Strict", path="/")
    return r


@app.post("/admin/api/op/<op>")
def operation(op):
    body = request.get_json()
    message = {**base(), "op": op, "args": body.get("args", {})}
    if "password" in body:
        message["password"] = body["password"]
    if op in ("login", "logout", "session"):  # these have their own routes, which handle the cookie
        return reply({"ok": False, "code": "invalid", "message": "Unknown operation"})
    return reply(ask(message))


@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def plain_error(e):
    return jsonify({"code": "invalid", "message": e.name}), e.code
