#----------------------------------------------------------------------
# 파일 안전 검사 표본 만들기 (DA-039) — 해롭지 않은 매크로(MsgBox)와 암호 걸린 파일
# - tests/samples/scan 의 파일은 LibreOffice 가 저장한 것 (tests/samples/scan/README.md). 나머지는 여기서 그때그때 만듦
# - 의심 매크로 표본은 글만 있고 어디서도 실행하지 않는다 (진짜 주소 · 명령 없음)
#----------------------------------------------------------------------
import io
import os
import struct
import zipfile
import zlib

SCAN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples", "scan")
PLAIN_MACRO = 'Attribute VB_Name = "Module1"\r\nSub Hello()\r\n    MsgBox "안녕하세요"\r\nEnd Sub\r\n'
BAD_MACRO = 'Attribute VB_Name = "Module1"\r\nSub AutoOpen()\r\n    Dim s\r\n    Set s = CreateObject _\r\n        ("시험용.없는것")\r\nEnd Sub\r\n'


#----------------------------------------------------------------------
# VBA 압축 => 모두 '글자 그대로' 로 적음 ([MS-OVBA] 2.4.1)
#----------------------------------------------------------------------
def compress(text:str)->bytes:
    data = text.encode("cp949")
    result = b"\x01"
    for start in range(0, len(data), 3000):
        part = data[start:start + 3000]
        body = b"".join(b"\x00" + part[index:index + 8] for index in range(0, len(part), 8))
        result += struct.pack("<H", 0xB000 | (len(body) + 2 - 3)) + body
    return result


#----------------------------------------------------------------------
# OLE 상자 쓰기 -in : streams = {'VBA/Module1': bytes} (작은 흐름은 작은 칸에) -out: bytes. 출처 : [MS-CFB]
#----------------------------------------------------------------------
def make_ole(streams:dict[str, bytes])->bytes:
    # 1) 폴더 나무 => 이름은 길이 → 글자 순서로 한 줄(오른쪽으로만 이어짐)
    entries:list = [{"name": "Root Entry", "type": 5, "children": {}}]
    for path, data in streams.items():
        node = entries[0]
        parts = path.split("/")
        for depth, part in enumerate(parts):
            if part not in node["children"]:
                child = {"name": part, "type": 2 if depth == len(parts) - 1 else 1, "children": {}, "data": data if depth == len(parts) - 1 else b""}
                node["children"][part] = child
                entries.append(child)
            node = node["children"][part]
    for index, entry in enumerate(entries):
        entry.update({"id": index, "right": 0xFFFFFFFF, "child": 0xFFFFFFFF, "start": 0xFFFFFFFE, "size": len(entry.get("data", b""))})
    for entry in entries:
        ordered = sorted(entry["children"].values(), key=lambda child: (len(child["name"]), child["name"].upper()))
        if ordered:
            entry["child"] = ordered[0]["id"]
        for left, right in zip(ordered, ordered[1:]):
            left["right"] = right["id"]

    # 2) 흐름을 칸에 나눠 담기 (4096 보다 작으면 64바이트 작은 칸)
    sectors:list = []; fat:list = []; mini = b""; mini_fat:list = []

    def put(data:bytes)->int:
        first = len(sectors)
        count = (len(data) + 511) // 512
        for index in range(count):
            sectors.append(data[index * 512:(index + 1) * 512].ljust(512, b"\0"))
            fat.append(first + index + 1 if index < count - 1 else 0xFFFFFFFE)
        return first
    for entry in entries[1:]:
        data = entry["data"]
        if entry["type"] != 2 or len(data) == 0:
            continue
        if len(data) >= 4096:
            entry["start"] = put(data)
            continue
        first, count = len(mini_fat), (len(data) + 63) // 64
        entry["start"] = first
        mini += data.ljust(count * 64, b"\0")
        mini_fat += [first + index + 1 for index in range(count - 1)] + [0xFFFFFFFE]
    if mini:
        entries[0]["start"], entries[0]["size"] = put(mini), len(mini)
    mini_bytes = b"".join(struct.pack("<I", value) for value in mini_fat)
    mini_count = (len(mini_bytes) + 511) // 512
    mini_start = put(mini_bytes.ljust(mini_count * 512, b"\xff")) if mini_fat else 0xFFFFFFFE

    # 3) 폴더 목록 · 칸 이음표 · 머리표
    folder = b""
    for entry in entries:
        name = (entry["name"] + "\0").encode("utf-16-le")
        folder += name.ljust(64, b"\0") + struct.pack("<HBBIII", len(name), entry["type"], 1, 0xFFFFFFFF, entry["right"], entry["child"])
        folder += b"\0" * 36 + struct.pack("<IQ", entry["start"], entry["size"])
    folder_start = put(folder)
    fat_count = 1
    while fat_count * 128 < len(fat) + fat_count:
        fat_count += 1
    fat_start = len(sectors)
    table = (fat + [0xFFFFFFFD] * fat_count + [0xFFFFFFFF] * 128 * fat_count)[:128 * fat_count]
    header = bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 6
    header += struct.pack("<IIIIIIIII", 0, fat_count, folder_start, 0, 4096, mini_start, mini_count, 0xFFFFFFFE, 0)
    header += b"".join(struct.pack("<I", fat_start + index if index < fat_count else 0xFFFFFFFF) for index in range(109))
    return header + b"".join(sectors) + b"".join(struct.pack("<I", value) for value in table)


#----------------------------------------------------------------------
# VBA 저장소의 흐름들 (dir 은 모듈 이름과 자리만 적은 가장 작은 것) -in : root = 'Macros/' | '_VBA_PROJECT_CUR/' | ''
#----------------------------------------------------------------------
def vba_streams(macro:str=PLAIN_MACRO, root:str="")->dict[str, bytes]:
    def record(number:int, data:bytes)->bytes:
        return struct.pack("<HI", number, len(data)) + data
    name = b"Module1"
    wide = name.decode().encode("utf-16-le")
    parts = [record(0x01, struct.pack("<I", 1)), record(0x02, struct.pack("<I", 0x409)), record(0x14, struct.pack("<I", 0x409)), record(0x03, struct.pack("<H", 949)),
             record(0x04, b"VBAProject"), record(0x05, b"") + record(0x40, b""), record(0x06, b"") + record(0x3D, b""), record(0x07, struct.pack("<I", 0)),
             record(0x08, struct.pack("<I", 0)), struct.pack("<HIIH", 0x09, 4, 1, 1), record(0x0C, b"") + record(0x3C, b""),
             record(0x0F, struct.pack("<H", 1)), record(0x13, struct.pack("<H", 0xFFFF)),
             record(0x19, name), record(0x47, wide), record(0x1A, name) + record(0x32, wide), record(0x1C, b"") + record(0x48, b""), record(0x31, struct.pack("<I", 0)),
             record(0x1E, struct.pack("<I", 0)), record(0x2C, struct.pack("<H", 0xFFFF)), record(0x21, b""), record(0x2B, b""), record(0x10, b"")]
    folder = b"".join(parts)
    packed = b"\x01"
    body = b"".join(b"\x00" + folder[index:index + 8] for index in range(0, len(folder), 8))
    packed += struct.pack("<H", 0xB000 | (len(body) + 2 - 3)) + body
    return {f'{root}VBA/dir': packed, f'{root}VBA/_VBA_PROJECT': b"\xcc\x61\xff\xff\x00\x00\x00", f'{root}VBA/Module1': compress(macro),
            f'{root}PROJECT': b'ID="{00000000-0000-0000-0000-000000000000}"\r\nModule=Module1\r\nName="VBAProject"\r\n'}


# 옛 엑셀의 시트 목록만 든 흐름 -in : kind = 0(보통) | 1(Excel 4.0 매크로) | 6(VBA), has_password = 암호 레코드를 넣음
def xls_stream(kind:int=0, has_password:bool=False)->bytes:
    def record(number:int, data:bytes)->bytes:
        return struct.pack("<HH", number, len(data)) + data
    result = record(0x0809, struct.pack("<HHHHII", 0x0600, 0x0005, 0x0DBB, 0x07CC, 0, 6))
    if has_password:
        result += record(0x002F, b"\x01\x00" + b"\0" * 52)
    return result + record(0x0085, struct.pack("<IBBBB", 0, 0, kind, 2, 0) + b"S1") + record(0x000A, b"")


# 옛 파워포인트의 문서 흐름 => 매크로는 압축한 OLE 로 안에 들어 있음
def ppt_stream(macro:str="")->bytes:
    info = struct.pack("<HHI", 0x0002, 0x0400, 12) + struct.pack("<III", 1, 1 if macro else 0, 2)
    result = struct.pack("<HHI", 0x001F, 0x03FF, len(info)) + info
    if macro:
        inner = make_ole(vba_streams(macro))
        body = struct.pack("<I", len(inner)) + zlib.compress(inner)
        result += struct.pack("<HHI", 0x0010, 0x1011, len(body)) + body
    return result


# zip 문서 -in : parts = {'xl/vbaProject.bin': bytes}, types = 종류표에 더 적을 글
def make_zip(parts:dict[str, bytes], types:str="")->bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", f'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{types}</Types>')
        for name, data in parts.items():
            archive.writestr(name, data)
    return buffer.getvalue()


# 한글 5.0 머리 -in : flags = 1(압축) | 2(암호) | 4(배포용) | 16(DRM)
def make_hwp(flags:int)->bytes:
    return make_ole({"FileHeader": b"HWP Document File".ljust(32, b"\0") + struct.pack("<II", 0x05000300, flags) + b"\0" * 216, "DocInfo": b"x" * 100})


#----------------------------------------------------------------------
# 표본 모두 쓰기 -in : folder = 빈 폴더
# -out: {파일 이름: (걸려야 하는 종류 | '', 근거 코드)}
#----------------------------------------------------------------------
def write_samples(folder:str)->dict[str, tuple[str, str]]:
    vba = make_ole(vba_streams())
    made = {
        "매크로.doc": (make_ole({"WordDocument": b"\xec\xa5" + b"\0" * 600, **vba_streams(root="Macros/")}), "macro_found", "vba_storage"),
        "매크로.xls": (make_ole({"Workbook": xls_stream(), **vba_streams(root="_VBA_PROJECT_CUR/")}), "macro_found", "vba_storage"),
        "매크로.ppt": (make_ole({"PowerPoint Document": ppt_stream(PLAIN_MACRO)}), "macro_found", "vba_storage"),
        "매크로4.xls": (make_ole({"Workbook": xls_stream(kind=1)}), "macro_found", "xlm_sheet"),
        "매크로.docm": (make_zip({"word/document.xml": b"<w/>", "word/vbaProject.bin": vba}), "macro_found", "vba_storage"),
        "이름만 바꾼.docx": (make_zip({"word/document.xml": b"<w/>", "word/vbaProject.bin": vba}), "macro_found", "vba_storage"),
        "부품 이름을 바꾼.xlsx": (make_zip({"xl/theme.bin": vba}, types='<Override PartName="/xl/theme.bin" ContentType="application/vnd.ms-office.vbaProject"/>'), "macro_found", "vba_storage"),
        "매크로 시트.xlsm": (make_zip({"xl/macrosheets/sheet1.xml": b"<x/>"}), "macro_found", "xlm_sheet"),
        "암호.xls": (make_ole({"Workbook": xls_stream(has_password=True)}), "encrypted", "xls_password"),
        "암호.ppt": (make_ole({"Current User": struct.pack("<HHIII", 0, 0x0FF6, 0x20, 0x14, 0xF3D1C4DF), "PowerPoint Document": ppt_stream()}), "encrypted", "ppt_password"),
        "암호.hwp": (make_hwp(0b11), "encrypted", "hwp_password"),
        "보안.hwp": (make_hwp(0b10001), "encrypted", "hwp_drm"),
        "암호.hwpx": (make_zip({"META-INF/manifest.xml": '<odf:manifest><odf:encryption-data odf:checksum-type="SHA256/1K"/></odf:manifest>'.encode()}), "encrypted", "hwpx_password"),
        "암호.pdf": (b"%PDF-1.6\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R/Encrypt 5 0 R>>\n%%EOF", "pdf_encrypted", "pdf_encrypt"),
        "보통.hwp": (make_hwp(0b1), "", ""),
        "배포용.hwp": (make_hwp(0b101), "", ""),
        "보통.xls": (make_ole({"Workbook": xls_stream()}), "", ""),
        "보통.ppt": (make_ole({"PowerPoint Document": ppt_stream()}), "", ""),
        "보통.docx": (make_zip({"word/document.xml": b"<w/>"}), "", ""),
        "보통.txt": ("매크로와 암호 이야기를 적은 보통 글 /Encrypt vbaProject.bin".encode(), "", ""),
        "보통.pdf": (b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF", "", ""),
    }
    for name, (data, _, _) in made.items():
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)
    return {name: (kind, code) for name, (_, kind, code) in made.items()}
