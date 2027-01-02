#----------------------------------------------------------------------
# 메일 연결 열쇠 두는 곳 (DA-050 FR-003) — 운영체제의 비밀 보관함만 씀 (맥 키체인 · 윈도우 자격 증명 · 리눅스 비밀 서비스)
# - 설치 : pip install keyring==25.7.0 (MIT)
# - 보관함을 쓸 수 없으면 파일에 대신 적지 않고 거부한다
#--------------------------------------------------------------------------------
# 호출 예시
# vault = Vault();  vault.put('gmail', {'refresh_token': '…'});  vault.get('gmail');  vault.drop('gmail')
#--------------------------------------------------------------------------------
import json

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from da_core import PortError

__all__ = ["Vault"]

SERVICE = "deepagent-mail"
SAFE_BACKENDS = ("keyring.backends.macOS", "keyring.backends.Windows", "keyring.backends.SecretService", "keyring.backends.kwallet", "keyring.backends.libsecret")


class Vault:

    # -option : backend = 시험에서 바꿔 넣는 보관함 (default=None → 운영체제의 것)
    def __init__(self, backend=None):
        self._backend = backend

    # 쓸 보관함 고르기 => 파일에 적는 방식이나 빈 보관함이면 PortError
    def _open(self):
        if self._backend is not None:
            return self._backend
        found = keyring.get_keyring()
        for backend in getattr(found, "backends", [found]):           # 여럿을 묶은 것이면 그 안에서
            if type(backend).__module__.startswith(SAFE_BACKENDS):
                return backend
        raise PortError("vault", "운영체제의 비밀 보관함을 쓸 수 없어 연결하지 않습니다 (열쇠를 파일에 적지 않습니다)")

    def get(self, name:str)->dict | None:
        try:
            text = self._open().get_password(SERVICE, name)
        except KeyringError as e:
            raise PortError("vault", f'비밀 보관함을 열지 못했습니다 ({type(e).__name__})') from None
        return None if not text else json.loads(text)

    def put(self, name:str, value:dict):
        try:
            self._open().set_password(SERVICE, name, json.dumps(value))
        except KeyringError as e:
            raise PortError("vault", f'비밀 보관함에 넣지 못했습니다 ({type(e).__name__})') from None

    def drop(self, name:str):
        try:
            self._open().delete_password(SERVICE, name)
        except PasswordDeleteError:             # 이미 없음
            pass
        except KeyringError as e:
            raise PortError("vault", f'비밀 보관함에서 지우지 못했습니다 ({type(e).__name__})') from None
