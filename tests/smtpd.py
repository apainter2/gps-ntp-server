"""A very small mail server for tests. Also run by hand on the Pi: smtpd.py ADDRESS PORT FILE"""
import base64
import socketserver
import ssl
import sys


class Handler(socketserver.StreamRequestHandler):
    def say(self, text):
        self.wfile.write(text.encode() + b"\r\n")

    def upgrade(self):
        self.request = self.server.tls.wrap_socket(self.request, server_side=True)
        self.setup()

    def handle(self):
        srv, secure, user = self.server, False, None
        try:
            if srv.mode == "tls":
                self.upgrade()
                secure = True
            self.say("220 test")
            while line := self.rfile.readline().decode().strip():
                verb = line.split()[0].upper()
                if verb == "EHLO":
                    extra = ["STARTTLS"] if srv.mode == "starttls" and not secure else ["AUTH LOGIN PLAIN"] if srv.login else []
                    for x in ["test"] + extra[:-1]:
                        self.say("250-" + x)
                    self.say("250 " + (extra or ["OK"])[-1])
                elif verb == "STARTTLS":
                    self.say("220 go")
                    self.upgrade()
                    secure = True
                elif verb == "AUTH":
                    srv.logins.append((secure, line))
                    good = base64.b64decode(line.split()[2]).split(b"\0")[1:] == [x.encode() for x in srv.login]
                    user = good or None
                    self.say("235 ok" if good else "535 " + line)  # repeats the login, as a bad server might
                    if not good:
                        return  # Gmail also hangs up here
                elif verb == "MAIL" and srv.login and not user:
                    self.say("530 login first")
                elif verb == "RCPT" and "refused" in line:
                    self.say("550 no")
                elif verb == "DATA":
                    self.say("354 go")
                    data = []
                    while (part := self.rfile.readline()) != b".\r\n":
                        data.append(part)
                    srv.mail.append(b"".join(data).decode())
                    self.say("250 ok")
                elif verb == "QUIT":
                    self.say("221 bye")
                    return
                else:
                    self.say("250 ok")
        except OSError:
            pass  # the client gave up, for example over the certificate


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, address=("127.0.0.1", 0), mode="none", login=None, cert=None):
        self.mode, self.login, self.mail, self.logins = mode, login, [], []
        if cert:
            self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.tls.load_cert_chain(cert)
        super().__init__(address, Handler)


if __name__ == "__main__":
    class ToFile(list):
        def append(self, text):
            with open(sys.argv[3], "a") as fh:
                fh.write(text + "\n=====\n")

    server = Server((sys.argv[1], int(sys.argv[2])))
    server.mail = ToFile()
    server.serve_forever()
