#----------------------------------------------------------------------
# 한글 · 엑셀 표본의 내용 해시 (MC-008 · DA-009) — deepagent 와 커넥터가 같은 파일을 만드는지 견줄 때 씀
# - zip 을 풀어 (부분 이름, 내용)을 순서대로 이어 해시한다
#   => 압축 결과는 zlib 판마다 조금 다를 수 있어 압축된 bytes 대신 푼 내용으로 견준다
# - 같은 파일이 커넥터 mpower-connector/tests/office_hash.py 에도 있다 (서로 import 하지 않으려고 복사)
#
# 호출 예시
# from office_hash import content_hash
# content_hash(data)      # 'a3f…' (64자)
#----------------------------------------------------------------------
import hashlib
import io
import zipfile


#----------------------------------------------------------------------
# 파일 내용 → 해시
# -in : data = .hwpx · .xlsx 파일 내용 (zip)
# -out: str = sha256 16진수
#----------------------------------------------------------------------
def content_hash(data:bytes)->str:
    digest = hashlib.sha256()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():                     # 순서도 같아야 함 (mimetype 이 맨 앞)
            digest.update(info.filename.encode("utf-8") + b"\0")
            digest.update(str(info.compress_type).encode("ascii") + b"\0")
            digest.update(archive.read(info.filename) + b"\0")
    return digest.hexdigest()
