#----------------------------------------------------------------------
# VBA 매크로 글 풀기와 의심 동작 찾기 (DA-039, macro = "suspicious" 일 때만)
# - 글은 메모리에서만 쓰고 버린다. 돌려주는 것은 정해진 근거 코드뿐
# - 출처 : [MS-OVBA] 2.4.1 Compression and Decompression (마이크로소프트 공개 규격)
# - oletools 를 쓰지 않는 이유 : 함께 깔리는 pcodedmp 가 GPL-3.0 이라 제품과 함께 줄 수 없음
#----------------------------------------------------------------------
import re

__all__ = ["decompress", "module_text", "suspicious_codes"]

MAX_TEXT_BYTES = 8 * 1024 * 1024                        # 모듈 하나의 상한
MODULE_START = b"\x00Attribut\x00e "                    # 압축된 모듈 글의 첫머리 ('Attribute ')

# 파일을 열거나 닫을 때 저절로 도는 이름
AUTO_NAMES = re.compile(r"\b(?:Auto_?(?:Exec|Open|Close|Exit|New|Activate|Deactivate)|Document_?(?:Open|Close|New|BeforeClose|Change)|DocumentBeforeSave|NewDocument"
                        r"|Workbook_(?:Open|Activate|Deactivate|Close|BeforeClose|BeforeSave|SheetActivate)|Worksheet_(?:Activate|Calculate|Change|SelectionChange)"
                        r"|App_(?:DocumentOpen|PresentationOpen|WorkbookOpen)|OnSlideShowPageChange|OnLoad|\w+_(?:Painted|GotFocus|LostFocus|MouseMove|MouseHover|Layout|Click|Change|Resize))\b", re.IGNORECASE)
# 파일 쓰기 · 지우기 · 내려받기
WRITE_WORDS = re.compile(r"\b(?:FileCopy|CopyFile|MoveFile|Kill|MkDir|RmDir|CreateTextFile|OpenTextFile|SaveToFile|WriteText|SaveAs\w*|SetAttr|SaveSetting|RegWrite"
                         r"|VirtualAlloc\w*|RtlMoveMemory|WriteProcessMemory|URLDownloadToFile\w*|ADODB\.Stream)\b|\bFor\s+(?:Write|Append|Binary|Output|Random)\b", re.IGNORECASE)
# 다른 프로그램 실행 · 외부 함수
EXECUTE_WORDS = re.compile(r"\b(?:Shell\w*|CreateObject|GetObject|CreateProcess\w*|CreateThread|ShellExecute\w*|WinExec|SendKeys|MacScript|AppleScriptTask|FollowHyperlink|ExecuteExcel4Macro|CallByName)\b"
                           r"|\bDeclare\s+(?:PtrSafe\s+)?(?:Function|Sub)\b", re.IGNORECASE)


#----------------------------------------------------------------------
# 압축 풀기 -in : data = 0x01 로 시작하는 압축 묶음 -out: bytes (모양이 틀리면 ValueError)
#----------------------------------------------------------------------
def decompress(data:bytes)->bytes:
    if len(data) == 0 or data[0] != 1:
        raise ValueError("VBA 압축 머리표가 아님")
    result = bytearray()
    position = 1
    while position + 2 <= len(data):
        # 1) 조각 머리 => 크기(12비트) · 표시(3비트, 늘 3) · 압축했는지(1비트)
        header = int.from_bytes(data[position:position + 2], "little")
        if (header >> 12) & 7 != 3:
            break                                       # 묶음이 끝나고 다른 자료가 이어짐
        chunk_end = min(position + (header & 0x0FFF) + 3, len(data))
        is_compressed = header >> 15 == 1
        position += 2
        chunk_start = len(result)
        if not is_compressed:
            result += data[position:position + 4096]
            position = chunk_end
            continue

        # 2) 표시 한 글자가 뒤 8개의 종류를 알림 (0 = 글자 그대로, 1 = 앞에 나온 곳 베끼기)
        while position < chunk_end:
            flags = data[position]
            position += 1
            for bit in range(8):
                if position >= chunk_end:
                    break
                if (flags >> bit) & 1 == 0:
                    result.append(data[position])
                    position += 1
                    continue
                token = int.from_bytes(data[position:position + 2], "little")
                position += 2
                written = len(result) - chunk_start
                if written == 0:
                    raise ValueError("VBA 압축이 깨짐")
                offset_bits = max((written - 1).bit_length(), 4)            # 지금까지 푼 길이에 따라 자리 수가 달라짐
                length_bits = 16 - offset_bits
                length = (token & ((1 << length_bits) - 1)) + 3
                offset = (token >> length_bits) + 1
                if offset > written:
                    raise ValueError("VBA 압축이 깨짐")
                for _ in range(length):
                    result.append(result[-offset])
        if len(result) > MAX_TEXT_BYTES:
            raise ValueError("VBA 글이 너무 큼")
    return bytes(result)


# 모듈 흐름에서 글 꺼내기 -out: 글 | None (글이 없음 => 지워 숨긴 매크로일 수 있음)
def module_text(stream:bytes)->str | None:
    start = stream.find(MODULE_START)
    if start < 3:
        return None
    try:
        return decompress(stream[start - 3:]).decode("latin-1")             # 찾는 낱말은 모두 영문
    except ValueError:
        return None


#----------------------------------------------------------------------
# 의심 판정 => 저절로 돌고 + (쓰거나 실행함) 이면 의심. 글을 읽지 못한 모듈이 있으면 그것도 의심
# -in : texts = 모듈 글들 (읽지 못한 것은 None) -out: ['autoexec', 'write'] | ['unreadable'] | [] (의심 아님)
#----------------------------------------------------------------------
def suspicious_codes(texts:list)->list[str]:
    readable = [re.sub(r"[ \t]+_\r?\n[ \t]*", " ", text) for text in texts if text is not None]         # 줄 이음(_)을 한 줄로
    if len(readable) < len(texts) or len(texts) == 0:
        return ["unreadable"]
    joined = "\n".join(readable)
    codes:list = []
    if WRITE_WORDS.search(joined) is not None:
        codes.append("write")
    if EXECUTE_WORDS.search(joined) is not None:
        codes.append("execute")
    if AUTO_NAMES.search(joined) is None or len(codes) == 0:
        return []
    return ["autoexec"] + codes
