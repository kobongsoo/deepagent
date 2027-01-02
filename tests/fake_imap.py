#----------------------------------------------------------------------
# 가짜 회사 메일 서버 (DA-050 US4) — 이 컴퓨터 안에서만 도는 IMAP. 받은 명령을 모두 적어 둠
#--------------------------------------------------------------------------------
# 호출 예시
# with FakeImap() as server:
#     server.add(title='회의', received=NOW)
#     login = ImapLogin(vault=Vault(backend=MemoryKeyring()), context=server.context)
#--------------------------------------------------------------------------------
import datetime as dt
import ipaddress
import re
import socketserver
import ssl
import tempfile
import threading
from email.message import EmailMessage

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

USER, PASSWORD = "me@company.example", 'IMAP-SECRET "1'
_pem = None


# 시험용 인증서 (한 번만 만듦)
def _certificate()->bytes:
    global _pem
    if _pem is None:
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
        now = dt.datetime.now(dt.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
                .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=2))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False).sign(key, hashes.SHA256()))
        _pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM)
    return _pem


class FakeImap:

    def __init__(self, is_encrypted:bool=True):
        self.mails:dict = {}                    # 번호 → {'data', 'received', 'flags'}
        self.version = 7
        self.commands:list = []
        self.is_busy = self.is_locked = False   # 바쁨 · 비밀번호가 바뀜
        self.is_encrypted = is_encrypted
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    if outer.is_encrypted:
                        self.request = outer.server_context.wrap_socket(self.request, server_side=True)
                        self.rfile, self.wfile = self.request.makefile("rb"), self.request.makefile("wb", 0)
                    self.wfile.write(b"* OK ready\r\n")
                    while outer._answer(self.rfile, self.wfile):
                        pass
                except OSError:
                    pass

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = allow_reuse_address = True

        with tempfile.NamedTemporaryFile(suffix=".pem") as f:
            f.write(_certificate())
            f.flush()
            self.server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.server_context.load_cert_chain(f.name)
            self.context = ssl.create_default_context(cafile=f.name)
        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def add(self, title:str, received, sender:str="김대리 <kim@company.example>", to:str=USER, text:str="내일 회의를 4시로 옮겨도 될까요?", message_id:str="", flags:str="", file_bytes:int=0)->int:
        number = len(self.mails) + 11
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = sender, to, title
        message["Message-ID"] = message_id or f'<{number}@company.example>'
        message.set_content(text)
        if file_bytes > 0:
            message.add_attachment(b"x" * file_bytes, maintype="application", subtype="pdf", filename="견적서.pdf")
        self.mails[number] = {"data": message.as_bytes().replace(b"\n", b"\r\n"), "received": received, "flags": flags}
        return number

    # 명령 하나에 답하기 -out: 계속할지
    def _answer(self, reader, writer)->bool:
        line = reader.readline().decode().rstrip("\r\n")
        if line == "":
            return False
        tag, _, command = line.partition(" ")
        self.commands.append(command)
        upper = command.upper()
        say = lambda text: writer.write(text.encode() + b"\r\n")
        if upper == "CAPABILITY":
            say("* CAPABILITY IMAP4rev1")
        elif upper.startswith("LOGIN"):
            if self.is_busy:
                say(f'{tag} NO [UNAVAILABLE] try later')
                return True
            quoted = PASSWORD.replace('"', '\\"')
            if self.is_locked or command != f'LOGIN {USER} "{quoted}"':
                say(f'{tag} NO login failed for {USER}')
                return True
        elif upper.startswith("EXAMINE"):
            say(f'* {len(self.mails)} EXISTS')
            say(f'* OK [UIDVALIDITY {self.version}] ok')
        elif upper.startswith("UID SEARCH SINCE"):
            day = dt.datetime.strptime(command.split()[-1], "%d-%b-%Y").date()
            say("* SEARCH " + " ".join(str(number) for number, mail in self.mails.items() if mail["received"].date() >= day))
        elif upper.startswith("UID FETCH"):
            wanted = {int(number) for number in command.split()[2].split(",")}
            for place, (number, mail) in enumerate(self.mails.items(), start=1):
                if number in wanted:
                    self._send_mail(writer=writer, place=place, number=number, mail=mail, command=command)
        elif upper == "LOGOUT":
            say("* BYE")
            say(f'{tag} OK')
            return False
        else:
            say(f'{tag} BAD unknown')
            return True
        say(f'{tag} OK done')
        return True

    def _send_mail(self, writer, place:int, number:int, mail:dict, command:str):
        head = f'* {place} FETCH (UID {number} INTERNALDATE "{mail["received"]:%d-%b-%Y %H:%M:%S %z}" FLAGS ({mail["flags"]})'
        part = re.search(r"BODY\.PEEK\[\]<0\.(\d+)>", command)
        if part is None:
            writer.write(head.encode() + b")\r\n")
            return
        data = mail["data"][:int(part[1])]
        writer.write(f'{head} BODY[]<0> {{{len(data)}}}\r\n'.encode() + data + b")\r\n")
