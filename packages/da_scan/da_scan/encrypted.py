#----------------------------------------------------------------------
# 암호 엔진 (DA-039) — 열람 암호가 걸린 파일을 표시 칸으로 가린다. 풀어 보지 않는다
# - 출처 : [MS-OFFCRYPTO](OOXML) · [MS-DOC] 2.5.2 · [MS-XLS] 2.4.117 · [MS-PPT] 2.3.2 · 한글 문서 파일 형식 5.0 (FileHeader)
#----------------------------------------------------------------------
import mmap
import re
import struct
import zipfile

import olefile                                          # pip install olefile

__all__ = ["find_encryption"]

PDF_ENCRYPT = re.compile(rb"/Encrypt\s*(?:\d+\s+\d+\s+R|<<)")
PPT_ENCRYPTED = 0xF3D1C4DF                              # 'Current User' 흐름의 표시 (보통은 0xE391C05F)
MAX_MANIFEST_BYTES = 4 * 1024 * 1024


#----------------------------------------------------------------------
# -in : path = 파일, form = sniff 결과
# -out: (코드들, is_pdf) (['ooxml_encrypted'], False) | (['pdf_encrypt'], True) | ([], False)
#----------------------------------------------------------------------
def find_encryption(path:str, form:str)->tuple[list[str], bool]:
    if form == "ole":
        return _find_in_ole(path), False
    if form == "zip":
        return _find_in_zip(path), False
    if form == "pdf":
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return (["pdf_encrypt"], True) if PDF_ENCRYPT.search(data) is not None else ([], False)
    return [], False


def _find_in_ole(path:str)->list[str]:
    ole = olefile.OleFileIO(path)
    try:
        # 1) 암호 걸린 docx · xlsx · pptx 는 zip 이 아니라 OLE 상자에 담김
        if ole.exists("EncryptedPackage"):
            return ["ooxml_encrypted"]

        # 2) 한글 5.0 => 속성 칸의 비트 (1 = 암호, 4 = DRM). 배포용 문서(2)는 읽을 수 있으므로 넘김
        if ole.exists("FileHeader"):
            header = ole.openstream("FileHeader").read(40)
            if header.startswith(b"HWP Document File") and len(header) == 40:
                flags = struct.unpack_from("<I", header, 36)[0]
                if flags & 0b10:
                    return ["hwp_password"]
                if flags & 0b10000:
                    return ["hwp_drm"]
            return []

        # 3) 옛 Office
        if ole.exists("WordDocument"):
            head = ole.openstream("WordDocument").read(12)
            if len(head) == 12 and struct.unpack_from("<H", head, 10)[0] & 0x0100:
                return ["doc_password"]
        for name in ["Workbook", "Book"]:
            if ole.exists(name) and _has_file_pass(ole.openstream(name)):
                return ["xls_password"]
        if ole.exists("Current User"):
            head = ole.openstream("Current User").read(16)
            if len(head) == 16 and struct.unpack_from("<I", head, 12)[0] == PPT_ENCRYPTED:
                return ["ppt_password"]
        return []
    finally:
        ole.close()


# xls 의 첫 묶음에 암호 레코드(FILEPASS 0x002F)가 있는지
def _has_file_pass(stream)->bool:
    while True:
        header = stream.read(4)
        if len(header) < 4:
            return False
        record_id, size = struct.unpack("<HH", header)
        if record_id == 0x002F:
            return True
        if record_id == 0x000A:
            return False
        stream.read(size)


# zip 항목의 암호 표시, hwpx 의 암호 정보
def _find_in_zip(path:str)->list[str]:
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if info.flag_bits & 1:
                return ["zip_password"]
            if info.filename.lower() == "meta-inf/manifest.xml":
                with archive.open(info) as f:
                    if b"encryption-data" in f.read(MAX_MANIFEST_BYTES).replace(b"\x00", b""):
                        return ["hwpx_password"]
    return []
