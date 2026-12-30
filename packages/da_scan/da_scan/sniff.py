#----------------------------------------------------------------------
# 파일 내용으로 형식 가리기 (DA-039) — 확장자는 믿지 않는다 (.docm 을 .docx 로 이름만 바꾼 파일이 있어서)
#----------------------------------------------------------------------
import zipfile

__all__ = ["sniff"]

OLE_HEAD = bytes.fromhex("d0cf11e0a1b11ae1")            # 옛 Office · hwp 5 · 암호 걸린 OOXML
PDF_SEARCH_BYTES = 1024                                 # PDF 머리표는 앞 1024바이트 안이면 됨


# -in : path = '/문서/견적서.xls' -out: 'ole' | 'zip' | 'pdf' | 'other'
def sniff(path:str)->str:
    with open(path, "rb") as f:
        head = f.read(PDF_SEARCH_BYTES)
    if head.startswith(OLE_HEAD):
        return "ole"
    if head.startswith(b"PK\x03\x04") or zipfile.is_zipfile(path):      # 앞에 다른 글자가 붙은 zip 도 Office 는 엶
        return "zip"
    if b"%PDF-" in head:
        return "pdf"
    return "other"
