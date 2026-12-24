#----------------------------------------------------------------------
# 웹 화면에서 올린 파일 두기 · 지우기, 재생 표 (DA-024 FR-008 ~ 013)
# - 받는 동안 바로 디스크에 쓴다. 메모리에는 한 조각(1MB)만 둔다
# - 저장할 이름은 서버가 정한다. 사용자가 준 이름은 화면과 색인 제목에만 쓴다
# - 폴더 : <upload_dir>/tmp = 받는 중 · 질문으로만 쓸 파일,  <upload_dir>/keep = 그 안에서 찾으려고 보관하는 파일
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# uploads = Uploads(folder='/…/uploads', max_bytes=2_000_000_000, total_bytes=20_000_000_000)
# saved = await uploads.receive(chunks=request.stream(), name='회의.mp4', extensions=['.mp4'])
# path = uploads.keep(saved.file_id)       # 그 안에서 찾을 파일이면 보관 폴더로
# uploads.drop(saved.file_id)              # 질문으로만 쓴 파일이면 지움
#--------------------------------------------------------------------------------
import asyncio
import hashlib
import os
import secrets
import shutil
import time
from dataclasses import dataclass

from da_core import canonical_path, is_same_or_under, nfc

__all__ = ["PLAY_TYPES", "PlayTickets", "UploadError", "UploadedFile", "Uploads", "is_seek_rough"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
BUFFER_BYTES = 1024 * 1024              # 이만큼 모아 한 번에 씀
SPARE_BYTES = 1024 * 1024 * 1024        # 디스크에 늘 남겨 둘 자리 (1GB)
OLD_SEC = 24 * 3600                     # 앞 실행이 남긴 임시 파일은 하루가 지나면 지움 (다른 화면이 쓰는 중일 수 있어 바로는 안 지움)
MAX_NAME_CHARS = 120
TICKET_SEC = 6 * 3600                   # 재생 표의 기한 (긴 회의도 끝까지 볼 수 있게)
MAX_TICKETS = 200
# 브라우저가 재생할 수 있는 형식 → 내줄 때의 종류. 여기 없는 형식은 내주지 않음 (HTML 등이 화면으로 열리지 않게)
PLAY_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm",
              ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav",
              ".flac": "audio/flac", ".ogg": "audio/ogg", ".opus": "audio/ogg"}


# 사용자에게 그대로 보일 까닭 (status = HTTP 상태)
class UploadError(Exception):
    def __init__(self, message:str, status:int=400):
        super().__init__(message)
        self.status = status


@dataclass
class UploadedFile:
    file_id:str                         # 'u_…' (화면이 이 번호로만 가리킴)
    path:str                            # 디스크의 자리 (화면에 보내지 않음)
    name:str                            # 사용자가 준 이름 '회의.mp4'
    extension:str                       # '.mp4'
    size:int
    sha256:str
    made_at:float


#----------------------------------------------------------------------
# 사용자가 준 이름 다듬기 => 경로를 떼고 보이지 않는 글자를 뺌
# -in : name = 'C:\\자료\\회의.mp4'  → -out: '회의.mp4' (남는 것이 없으면 '이름 없음')
#----------------------------------------------------------------------
def clean_name(name:str)->str:
    base = nfc(name).replace("\\", "/").split("/")[-1]
    visible = "".join(letter for letter in base if letter.isprintable()).strip()
    if len(visible) > MAX_NAME_CHARS:                               # 확장자는 남김
        stem, extension = os.path.splitext(visible)
        visible = stem[:MAX_NAME_CHARS - len(extension)] + extension
    if visible == "":
        return "이름 없음"
    return visible


#######################################################################################################
# 올린 파일
#######################################################################################################
class Uploads:

    # -in : folder = 두는 폴더, max_bytes = 파일 하나의 상한, total_bytes = 폴더 전체의 상한
    def __init__(self, folder:str, max_bytes:int, total_bytes:int):
        assert folder, f'folder is empty'
        self.folder = folder
        self.temp_dir = os.path.join(folder, "tmp")
        self.keep_dir = os.path.join(folder, "keep")
        self.max_bytes = max_bytes
        self.total_bytes = total_bytes
        self.files:dict[str, UploadedFile] = {}

    # 폴더 만들기 (본인만 볼 수 있게) + 앞 실행이 남긴 임시 파일 치우기
    def prepare(self):
        for folder in [self.folder, self.temp_dir, self.keep_dir]:
            os.makedirs(folder, mode=0o700, exist_ok=True)
        for name in os.listdir(self.temp_dir):
            path = os.path.join(self.temp_dir, name)
            is_old = os.path.isfile(path) and time.time() - os.path.getmtime(path) > OLD_SEC
            if is_old:
                os.remove(path)

    # 두 폴더에 든 파일 크기의 합
    def used_bytes(self)->int:
        total = 0
        for folder in [self.temp_dir, self.keep_dir]:
            if not os.path.isdir(folder):
                continue
            for entry in os.scandir(folder):
                if entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
        return total

    #------------------------------------------------------------------
    # 더 받아도 되는지 => 안 되면 UploadError
    # -in : size = 받을(받은) 크기, max_bytes = 파일 하나의 상한, used = 이미 쓴 크기
    #------------------------------------------------------------------
    def check_room(self, size:int, max_bytes:int, used:int):
        if size > max_bytes:
            raise UploadError(f'파일이 너무 큽니다 (상한 {max_bytes // (1024 * 1024):,}MB)', status=413)
        if used + size > self.total_bytes:
            raise UploadError(f'올린 파일을 두는 곳이 가득 찼습니다 (상한 {self.total_bytes // (1024 * 1024):,}MB). '
                              "[색인] 탭에서 안 쓰는 올린 파일을 지워 주세요", status=507)
        if shutil.disk_usage(self.temp_dir).free - size < SPARE_BYTES:
            raise UploadError("디스크에 남은 자리가 모자랍니다", status=507)

    #------------------------------------------------------------------
    # 파일 받기 => 조각이 오는 대로 디스크에. 끊기거나 상한을 넘으면 받다 만 파일을 지운다
    # -in : chunks = 바이트 조각을 차례로 주는 비동기 반복자, name = '회의.mp4', extensions = 받을 수 있는 형식
    # -option : size_hint = 보내는 쪽이 알린 크기 (0 = 모름) => 다 받기 전에 거절할 수 있음
    # -option : max_bytes = 파일 하나의 상한 (0 = 이 객체의 값)
    # -option : on_size = 받은 크기를 받는 함수
    # -out: UploadedFile (안 되면 UploadError)
    #------------------------------------------------------------------
    async def receive(self, chunks, name:str, extensions:list[str], size_hint:int=0, max_bytes:int=0, on_size=None)->UploadedFile:
        shown_name = clean_name(name)
        extension = os.path.splitext(shown_name)[1].lower()
        if extension not in extensions:
            raise UploadError(f'받을 수 없는 형식입니다: {extension or "(확장자 없음)"}', status=415)
        if max_bytes == 0:
            max_bytes = self.max_bytes
        try:
            self.prepare()
            used = await asyncio.to_thread(self.used_bytes)
            self.check_room(size=size_hint, max_bytes=max_bytes, used=used)
        except OSError as e:
            raise UploadError(f'올린 파일을 둘 폴더를 쓸 수 없습니다: {e.strerror}', status=507) from e

        file_id = "u_" + secrets.token_hex(12)
        path = os.path.join(self.temp_dir, file_id + extension)
        digest = hashlib.sha256()
        size = 0
        is_done = False
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as f:
                buffer = bytearray()

                # 모은 조각을 쓰기 (별도 스레드 => 큰 파일을 받는 동안 다른 화면이 멈추지 않게)
                def write_out(data:bytes):
                    f.write(data)
                    digest.update(data)

                async for chunk in chunks:
                    buffer.extend(chunk)
                    size += len(chunk)
                    if len(buffer) >= BUFFER_BYTES:
                        self.check_room(size=size, max_bytes=max_bytes, used=used)
                        await asyncio.to_thread(write_out, bytes(buffer))
                        buffer.clear()
                        if on_size is not None:
                            on_size(size)
                self.check_room(size=size, max_bytes=max_bytes, used=used)
                write_out(bytes(buffer))
            if size == 0:
                raise UploadError("빈 파일입니다")
            is_done = True
        except OSError as e:
            raise UploadError(f'파일을 쓰지 못했습니다: {e.strerror}', status=507) from e
        finally:                                                    # 끊김 · 상한 · 취소 모두
            if not is_done and os.path.exists(path):
                os.remove(path)
        saved = UploadedFile(file_id=file_id, path=path, name=shown_name, extension=extension, size=size,
                             sha256=digest.hexdigest(), made_at=time.time())
        self.files[file_id] = saved
        return saved

    # 번호로 찾기 (없으면 UploadError)
    def get(self, file_id:str)->UploadedFile:
        saved = self.files.get(file_id)
        if saved is None or not os.path.isfile(saved.path):
            raise UploadError("올린 파일이 없습니다. 다시 올려 주세요", status=404)
        return saved

    #------------------------------------------------------------------
    # 보관 폴더로 옮기기 => 이름은 내용 지문. 같은 파일이 있으면 그것을 쓰고 새로 받은 것은 지움
    # -out: path:str = 보관한 파일의 진짜 경로
    #------------------------------------------------------------------
    def keep(self, file_id:str)->str:
        saved = self.get(file_id)
        kept_path = os.path.join(self.keep_dir, saved.sha256[:40] + saved.extension)
        if os.path.exists(kept_path):
            os.remove(saved.path)
        else:
            os.replace(saved.path, kept_path)
        del self.files[file_id]
        return canonical_path(kept_path)

    # 받은 파일 지우기 (이미 없으면 그냥 넘어감)
    def drop(self, file_id:str):
        saved = self.files.pop(file_id, None)
        if saved is not None and os.path.exists(saved.path):
            os.remove(saved.path)

    # 화면을 끌 때 => 아직 쓰지 않은 임시 파일 모두
    def drop_all(self):
        for file_id in list(self.files):
            self.drop(file_id)

    # 우리가 보관한 파일인지 (진짜 경로로)
    def is_kept(self, path:str)->bool:
        return is_same_or_under(canonical_path(path), canonical_path(self.keep_dir)) and path != self.keep_dir

    # 보관한 파일 지우기 => 보관 폴더 밖의 파일은 건드리지 않음
    def remove_kept(self, path:str):
        if self.is_kept(path) and os.path.isfile(path):
            os.remove(path)


#######################################################################################################
# 재생 표 — <video> 는 토큰 머리를 붙일 수 없어, 파일 하나에만 쓰고 기한이 있는 표를 만들어 줌 (FR-012)
#######################################################################################################
class PlayTickets:

    # -option : lifetime_sec = 표의 기한
    def __init__(self, lifetime_sec:float=TICKET_SEC):
        self.lifetime_sec = lifetime_sec
        self.tickets:dict[str, tuple[str, float]] = {}              # 표 → (파일 경로, 끝나는 시각)

    #------------------------------------------------------------------
    # 표 만들기
    # -in : path = 색인에 적힌 원본 경로 (권한은 부르는 쪽이 먼저 확인)
    # -out: ticket:str (재생할 수 없으면 UploadError)
    #------------------------------------------------------------------
    def issue(self, path:str)->str:
        self._check_file(path)
        now = time.monotonic()
        alive = {ticket: item for ticket, item in self.tickets.items() if item[1] > now}
        while len(alive) >= MAX_TICKETS:                            # 가장 먼저 만든 것부터 버림
            alive.pop(next(iter(alive)))
        ticket = secrets.token_urlsafe(24)
        alive[ticket] = (path, now + self.lifetime_sec)
        self.tickets = alive
        return ticket

    # 표로 파일 찾기 -out: (path, media_type) (없는 표 · 지난 표면 UploadError)
    def open(self, ticket:str)->tuple[str, str]:
        item = self.tickets.get(ticket)
        if item is None or item[1] <= time.monotonic():
            raise UploadError("재생 표가 없거나 기한이 지났습니다", status=403)
        return item[0], self._check_file(item[0])

    # 재생할 수 있는 형식인지 · 원본이 그대로 있는지 -out: media_type:str
    @staticmethod
    def _check_file(path:str)->str:
        media_type = PLAY_TYPES.get(os.path.splitext(path)[1].lower())
        if media_type is None:
            raise UploadError("브라우저가 재생하지 못하는 형식입니다", status=415)
        if not os.path.isfile(path):
            raise UploadError("원본 파일이 없습니다 (옮겼거나 지움)", status=404)
        if canonical_path(path) != nfc(path):                       # 색인한 뒤 바로가기로 바뀌었으면 다른 파일이 나갈 수 있음
            raise UploadError("원본 파일의 자리가 바뀌었습니다. 다시 색인해 주세요", status=404)
        return media_type

#######################################################################################################
# 재생 자리가 어긋나는 mp3 알아보기 => 압축률이 바뀌는데(VBR) 길이 정보가 없으면, 브라우저가 자리를 크기로 어림해 몇 분까지 어긋남
#######################################################################################################
MP3_BITRATES = {True: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],        # MPEG1 Layer3 (kbps)
                False: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]}           # MPEG2 · 2.5 Layer3
MP3_RATES = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}
MP3_CHECK_BYTES = 256 * 1024            # 앞의 이만큼만 봄 (말소리로 30초 넘는 길이)


# -in : path = '/…/회의.mp3' -out: bool = 자리가 크게 어긋날 수 있는지 (mp3 가 아니거나 읽지 못하면 False)
def is_seek_rough(path:str)->bool:
    if os.path.splitext(path)[1].lower() != ".mp3":
        return False
    try:
        with open(path, "rb") as f:
            head = f.read(10)
            tag_size = 0
            if head[:3] == b"ID3" and len(head) == 10:              # 맨 앞의 곡 정보(그림이 들어 클 수 있음)는 건너뜀
                tag_size = 10 + (head[6] << 21 | head[7] << 14 | head[8] << 7 | head[9])
            f.seek(tag_size)
            data = f.read(MP3_CHECK_BYTES)
    except OSError:
        return False

    # 소리 조각(frame)을 차례로 밟으며 압축률을 모음
    bitrates:set[int] = set()
    at = 0
    while at + 4 <= len(data):
        version, layer = (data[at + 1] >> 3) & 3, (data[at + 1] >> 1) & 3
        bitrate_no, rate_no = data[at + 2] >> 4, (data[at + 2] >> 2) & 3
        is_frame = data[at] == 0xFF and data[at + 1] >= 0xE0 and version != 1 and layer == 1 and 0 < bitrate_no < 15 and rate_no < 3
        if not is_frame:
            at += 1
            continue
        is_mpeg1 = version == 3
        bitrate = MP3_BITRATES[is_mpeg1][bitrate_no]
        size = (144 if is_mpeg1 else 72) * bitrate * 1000 // MP3_RATES[version][rate_no] + ((data[at + 2] >> 1) & 1)
        if len(bitrates) == 0:
            first = data[at:at + size]
            if b"Xing" in first or b"Info" in first or b"VBRI" in first:                          # 길이 정보가 있음
                return False
        bitrates.add(bitrate)
        at += size
    return len(bitrates) > 1
