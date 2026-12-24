"""Unix socket server: one JSON object per connection, one JSON object back."""
import json
import os
import pwd
import socket
import struct
import threading
import traceback

from .auth import AuthError
from .chronyconf import ApplyError
from .validate import Invalid

MAX_REQUEST = 65536
WORKERS = 12


def read_request(conn):
    data = b""
    while not data.endswith(b"\n"):
        chunk = conn.recv(8192)
        if not chunk:
            break
        data += chunk
        if len(data) > MAX_REQUEST:
            raise Invalid("Request too large")
    try:
        req = json.loads(data)
    except (ValueError, RecursionError):
        raise Invalid("Not JSON") from None
    if not isinstance(req, dict):
        raise Invalid("Expected an object")
    return req


def respond(ops, conn, allowed_uids):
    conn.settimeout(5)
    _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    try:
        if uid not in allowed_uids:
            raise AuthError("forbidden", "Caller not allowed")
        reply = {"ok": True, "data": ops.handle(read_request(conn))}
    except Invalid as e:
        reply = {"ok": False, "code": "invalid", "message": str(e)}
    except (AuthError, ApplyError) as e:
        reply = {"ok": False, "code": e.code, "message": str(e)}
    except TimeoutError:
        return
    except Exception:
        traceback.print_exc()  # journal only: never sent to the browser
        reply = {"ok": False, "code": "internal", "message": "An internal error occurred. See the ntpdash-helper journal on the server."}
    conn.sendall(json.dumps(reply).encode() + b"\n")


def serve(ops, sock, allowed_uids):
    slots = threading.BoundedSemaphore(WORKERS)

    def work(conn):
        try:
            with conn:
                respond(ops, conn, allowed_uids)
        except OSError:
            pass
        finally:
            slots.release()

    while True:
        slots.acquire()
        try:
            conn, _ = sock.accept()
        except OSError:
            slots.release()
            raise
        threading.Thread(target=work, args=(conn,), daemon=True).start()


def main():
    from .acme import Acme
    from .alerts import Alerts
    from .auth import Auth, Users
    from .certs import Certs
    from .chronyconf import ChronyConfig, run
    from .ops import Audit, Ops
    if os.environ.get("LISTEN_FDS") != "1":
        raise SystemExit("Start this through ntpdash-helper.socket")
    certs = Certs()
    ops = Ops(Auth(Users(), path="/var/lib/ntpdash/sessions.json"), ChronyConfig(), Audit(), run, certs=certs, alerts=Alerts(), acme=Acme(certs))
    serve(ops, socket.socket(fileno=3), {pwd.getpwnam("ntpdash-web").pw_uid})
