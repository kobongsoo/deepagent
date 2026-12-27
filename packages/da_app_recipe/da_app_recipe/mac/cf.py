#----------------------------------------------------------------------
# 맥의 기본 기능을 파이썬에서 부르는 얇은 층 (DA-029) — 새 라이브러리 없이 ctypes 만 씀
# - 접근성(AX) : 창 안의 단추 · 칸의 이름을 읽고 누름      - CoreGraphics : 창 하나만 찍기, 마우스 한 번 누르기
# - 출처 : https://developer.apple.com/documentation/applicationservices/axuielement_h
# - 키보드를 흉내 내는 함수는 일부러 두지 않는다 => Enter 가 가서 메시지가 보내지는 일이 없게 (FR-011)
#----------------------------------------------------------------------
import ctypes
import ctypes.util
from ctypes import POINTER, byref, c_bool, c_char_p, c_double, c_float, c_int, c_int32, c_long, c_size_t, c_uint32, c_void_p

__all__ = ["CGPoint", "CGSize", "CGRect", "Ref", "cf_text", "to_python", "read_attributes", "read_attribute", "set_attribute", "do_action",
           "app_element", "window_list", "window_picture", "element_at", "move_pointer", "click_point", "main_program_path", "running_pids", "has_ax_permission",
           "has_picture_permission", "is_same", "is_screen_locked"]

FRAMEWORKS = "/System/Library/Frameworks"
CF = ctypes.CDLL(f'{FRAMEWORKS}/CoreFoundation.framework/CoreFoundation')
AX = ctypes.CDLL(f'{FRAMEWORKS}/ApplicationServices.framework/ApplicationServices')
CG = ctypes.CDLL(f'{FRAMEWORKS}/CoreGraphics.framework/CoreGraphics')
PROC = ctypes.CDLL("/usr/lib/libproc.dylib")

UTF8 = 0x08000100                       # kCFStringEncodingUTF8
AX_TIMEOUT_SEC = 3.0                    # 프로그램 하나가 답하지 않을 때 기다리는 시간


class CGPoint(ctypes.Structure):
    _fields_ = [("x", c_double), ("y", c_double)]


class CGSize(ctypes.Structure):
    _fields_ = [("width", c_double), ("height", c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]


# 함수의 인자와 답의 모양 (적지 않으면 64비트 주소가 잘림)
def _shape(library, name:str, answer, *arguments):
    function = getattr(library, name)
    function.restype = answer
    function.argtypes = list(arguments)


for _name, _answer, _arguments in [
        ("CFRelease", None, [c_void_p]), ("CFRetain", c_void_p, [c_void_p]), ("CFGetTypeID", c_size_t, [c_void_p]), ("CFEqual", c_bool, [c_void_p, c_void_p]),
        ("CFStringCreateWithCString", c_void_p, [c_void_p, c_char_p, c_uint32]), ("CFStringGetLength", c_long, [c_void_p]),
        ("CFStringGetCString", c_bool, [c_void_p, c_void_p, c_long, c_uint32]), ("CFStringGetTypeID", c_size_t, []),
        ("CFBooleanGetTypeID", c_size_t, []), ("CFBooleanGetValue", c_bool, [c_void_p]), ("CFNumberGetTypeID", c_size_t, []),
        ("CFNumberGetValue", c_bool, [c_void_p, c_int, c_void_p]), ("CFArrayGetTypeID", c_size_t, []), ("CFArrayGetCount", c_long, [c_void_p]),
        ("CFArrayGetValueAtIndex", c_void_p, [c_void_p, c_long]), ("CFArrayCreate", c_void_p, [c_void_p, c_void_p, c_long, c_void_p]),
        ("CFDictionaryGetTypeID", c_size_t, []), ("CFDictionaryGetValue", c_void_p, [c_void_p, c_void_p]),
        ("CFDataGetLength", c_long, [c_void_p]), ("CFDataGetBytePtr", c_void_p, [c_void_p])]:
    _shape(CF, _name, _answer, *_arguments)
for _name, _answer, _arguments in [
        ("AXIsProcessTrusted", c_bool, []), ("AXUIElementCreateApplication", c_void_p, [c_int32]), ("AXUIElementGetTypeID", c_size_t, []),
        ("AXUIElementCopyAttributeValue", c_int32, [c_void_p, c_void_p, POINTER(c_void_p)]),
        ("AXUIElementCopyMultipleAttributeValues", c_int32, [c_void_p, c_void_p, c_uint32, POINTER(c_void_p)]),
        ("AXUIElementSetAttributeValue", c_int32, [c_void_p, c_void_p, c_void_p]), ("AXUIElementPerformAction", c_int32, [c_void_p, c_void_p]),
        ("AXUIElementCreateSystemWide", c_void_p, []), ("AXUIElementCopyElementAtPosition", c_int32, [c_void_p, c_float, c_float, POINTER(c_void_p)]),
        ("AXUIElementSetMessagingTimeout", c_int32, [c_void_p, c_float]), ("AXValueGetTypeID", c_size_t, []), ("AXValueGetType", c_uint32, [c_void_p]),
        ("AXValueGetValue", c_bool, [c_void_p, c_uint32, c_void_p])]:
    _shape(AX, _name, _answer, *_arguments)
for _name, _answer, _arguments in [
        ("CGPreflightScreenCaptureAccess", c_bool, []), ("CGSessionCopyCurrentDictionary", c_void_p, []), ("CGWindowListCopyWindowInfo", c_void_p, [c_uint32, c_uint32]),
        ("CGWindowListCreateImage", c_void_p, [CGRect, c_uint32, c_uint32, c_uint32]), ("CGRectMakeWithDictionaryRepresentation", c_bool, [c_void_p, POINTER(CGRect)]),
        ("CGImageGetWidth", c_size_t, [c_void_p]), ("CGImageGetHeight", c_size_t, [c_void_p]), ("CGImageGetBytesPerRow", c_size_t, [c_void_p]),
        ("CGImageGetBitsPerPixel", c_size_t, [c_void_p]), ("CGImageGetDataProvider", c_void_p, [c_void_p]), ("CGDataProviderCopyData", c_void_p, [c_void_p]),
        ("CGImageRelease", None, [c_void_p]), ("CGWarpMouseCursorPosition", c_int32, [CGPoint]),
        ("CGEventCreate", c_void_p, [c_void_p]), ("CGEventGetLocation", CGPoint, [c_void_p]),
        ("CGEventCreateMouseEvent", c_void_p, [c_void_p, c_uint32, CGPoint, c_uint32]), ("CGEventPost", None, [c_uint32, c_void_p]),
        ("CGEventSetIntegerValueField", None, [c_void_p, c_uint32, ctypes.c_int64])]:
    _shape(CG, _name, _answer, *_arguments)
_shape(PROC, "proc_listallpids", c_int, c_void_p, c_int)
_shape(PROC, "proc_pidpath", c_int, c_int, c_void_p, c_uint32)

CF_TRUE = c_void_p.in_dll(CF, "kCFBooleanTrue")
ARRAY_CALLBACKS = ctypes.addressof(c_void_p.in_dll(CF, "kCFTypeArrayCallBacks"))
AX_POINT, AX_SIZE = 1, 2                # AXValue 의 종류
NUMBER_DOUBLE = 13                      # kCFNumberDoubleType


#----------------------------------------------------------------------
# 맥의 물건을 가리키는 손잡이 => 파이썬이 다 쓰면 저절로 놓아 줌
#----------------------------------------------------------------------
class Ref:
    __slots__ = ("pointer",)

    # -option : is_owned = 이미 내 몫으로 받은 것 (이름에 Create · Copy 가 든 함수의 답)
    def __init__(self, pointer:int, is_owned:bool=True):
        assert pointer, "pointer is empty"
        self.pointer = pointer if is_owned else CF.CFRetain(pointer)

    def __del__(self):
        CF.CFRelease(self.pointer)


def cf_text(text:str)->Ref:
    return Ref(CF.CFStringCreateWithCString(None, text.encode("utf-8"), UTF8))


_NAMES:dict = {}                        # 속성 이름은 되풀이해 쓰므로 한 번만 만듦


def _name(text:str)->int:
    if text not in _NAMES:
        _NAMES[text] = cf_text(text)
    return _NAMES[text].pointer


# 맥의 글 → 파이썬 글
def _text(pointer:int)->str:
    size = CF.CFStringGetLength(pointer) * 4 + 1
    buffer = ctypes.create_string_buffer(size)
    if not CF.CFStringGetCString(pointer, buffer, size, UTF8):
        return ""
    return buffer.value.decode("utf-8", errors="replace")


#----------------------------------------------------------------------
# 맥의 값 → 파이썬 값 (글 · 참거짓 · 수 · 목록 · 자리 · 크기 · 화면 요소). 모르는 것은 None
#----------------------------------------------------------------------
def to_python(pointer:int | None):
    if not pointer:
        return None
    kind = CF.CFGetTypeID(pointer)
    if kind == CF.CFStringGetTypeID():
        return _text(pointer)
    if kind == CF.CFBooleanGetTypeID():
        return bool(CF.CFBooleanGetValue(pointer))
    if kind == CF.CFNumberGetTypeID():
        number = c_double()
        CF.CFNumberGetValue(pointer, NUMBER_DOUBLE, byref(number))
        return number.value
    if kind == CF.CFArrayGetTypeID():
        return [to_python(CF.CFArrayGetValueAtIndex(pointer, index)) for index in range(CF.CFArrayGetCount(pointer))]
    if kind == AX.AXUIElementGetTypeID():
        return Ref(pointer, is_owned=False)
    if kind == AX.AXValueGetTypeID():
        value_kind = AX.AXValueGetType(pointer)
        if value_kind == AX_POINT:
            point = CGPoint()
            AX.AXValueGetValue(pointer, AX_POINT, byref(point))
            return (point.x, point.y)
        if value_kind == AX_SIZE:
            size = CGSize()
            AX.AXValueGetValue(pointer, AX_SIZE, byref(size))
            return (size.width, size.height)
    return None


#######################################################################################################
# 접근성
#######################################################################################################
def has_ax_permission()->bool:
    return bool(AX.AXIsProcessTrusted())                # 묻는 창을 띄우지 않고 보기만 함


# 두 손잡이가 같은 것을 가리키는지
def is_same(one:Ref, other:Ref)->bool:
    return bool(CF.CFEqual(one.pointer, other.pointer))


def app_element(pid:int)->Ref:
    element = Ref(AX.AXUIElementCreateApplication(pid))
    AX.AXUIElementSetMessagingTimeout(element.pointer, AX_TIMEOUT_SEC)
    return element


#----------------------------------------------------------------------
# 그 점을 누르면 받을 것 (없으면 None) => 다른 창에 가려진 곳을 누르지 않게
# => 창 목록의 앞뒤로 보면 안 됨. 독(Dock)이 화면 전체에 투명한 창을 깔아 두어 늘 가려진 것으로 나옴 (2026-12-25 에 봄)
#----------------------------------------------------------------------
def element_at(x:float, y:float)->Ref | None:
    whole = Ref(AX.AXUIElementCreateSystemWide())
    AX.AXUIElementSetMessagingTimeout(whole.pointer, AX_TIMEOUT_SEC)
    found = c_void_p()
    if AX.AXUIElementCopyElementAtPosition(whole.pointer, x, y, byref(found)) != 0 or not found.value:
        return None
    return Ref(found.value)


# 속성 하나 (없으면 None)
def read_attribute(element:Ref, name:str):
    found = c_void_p()
    if AX.AXUIElementCopyAttributeValue(element.pointer, _name(name), byref(found)) != 0 or not found.value:
        return None
    holder = Ref(found.value)                           # 다 읽을 때까지 놓지 않음
    return to_python(holder.pointer)


# 속성 여러 개를 한 번에 => 프로그램과 한 번만 주고받아 빠름 -out: {'AXRole': 'AXButton', …}
def read_attributes(element:Ref, names:tuple)->dict:
    pointers = (c_void_p * len(names))(*[_name(name) for name in names])
    wanted = Ref(CF.CFArrayCreate(None, pointers, len(names), ARRAY_CALLBACKS))
    found = c_void_p()
    if AX.AXUIElementCopyMultipleAttributeValues(element.pointer, wanted.pointer, 0, byref(found)) != 0 or not found.value:
        return {}
    holder = Ref(found.value)
    return dict(zip(names, to_python(holder.pointer)))


# 값 넣기 -in : value = 글 또는 True -out: 받아들였는지
def set_attribute(element:Ref, name:str, value:str | bool)->bool:
    if value is True:
        return AX.AXUIElementSetAttributeValue(element.pointer, _name(name), CF_TRUE) == 0
    holder = cf_text(value)                             # 건네는 동안 놓이지 않게 잡아 둠 => 한 줄로 쓰면 먼저 놓여 파이썬이 꺼짐
    return AX.AXUIElementSetAttributeValue(element.pointer, _name(name), holder.pointer) == 0


# 누르기 같은 동작 -in : name = 'AXPress' -out: 받아들였는지
def do_action(element:Ref, name:str)->bool:
    return AX.AXUIElementPerformAction(element.pointer, _name(name)) == 0


#######################################################################################################
# 프로그램
#######################################################################################################
def main_program_path(pid:int)->str:
    buffer = ctypes.create_string_buffer(4096)
    length = PROC.proc_pidpath(pid, buffer, 4096)
    return buffer.raw[:length].decode("utf-8", errors="replace") if length > 0 else ""


# 이 실행 파일로 떠 있는 것들 -out: [1234, …]
def running_pids(binary:str)->list[int]:
    many = (c_int * 20000)()
    count = PROC.proc_listallpids(many, ctypes.sizeof(many))
    return sorted(pid for pid in many[:count] if pid > 0 and main_program_path(pid) == binary)


#######################################################################################################
# 창 찍기 · 마우스
#######################################################################################################
def has_picture_permission()->bool:
    return bool(CG.CGPreflightScreenCaptureAccess())    # 묻는 창을 띄우지 않고 보기만 함


# 맥 화면이 잠겨 있는지 => 잠긴 동안에는 창을 읽거나 누를 수 없음
def is_screen_locked()->bool:
    pointer = CG.CGSessionCopyCurrentDictionary()
    if not pointer:                                     # 화면이 없는 접속
        return True
    holder = Ref(pointer)
    return to_python(CF.CFDictionaryGetValue(holder.pointer, _name("CGSSessionScreenIsLocked"))) is True


#----------------------------------------------------------------------
# 이 프로그램의 보이는 창들 => 다른 프로그램 창의 제목은 읽지 않음
# -out: [(창 번호, (왼쪽, 위, 오른쪽, 아래)), …] 앞에 있는 것부터
#----------------------------------------------------------------------
def window_list(pid:int)->list[tuple]:
    windows:list = []
    pointer = CG.CGWindowListCopyWindowInfo(1 | 16, 0)  # 화면에 보이는 것만, 바탕 화면은 뺌
    if not pointer:
        return windows
    holder = Ref(pointer)
    for index in range(CF.CFArrayGetCount(holder.pointer)):
        row = CF.CFArrayGetValueAtIndex(holder.pointer, index)
        if to_python(CF.CFDictionaryGetValue(row, _name("kCGWindowOwnerPID"))) != pid:
            continue
        rect = CGRect()
        if CG.CGRectMakeWithDictionaryRepresentation(CF.CFDictionaryGetValue(row, _name("kCGWindowBounds")), byref(rect)):
            number = int(to_python(CF.CFDictionaryGetValue(row, _name("kCGWindowNumber"))))
            left, top = rect.origin.x, rect.origin.y
            windows.append((number, (left, top, left + rect.size.width, top + rect.size.height)))
    return windows


# 창 하나만 찍기 (다른 창이 가려도 그 창만 나옴) -out: PIL 그림 | None = 찍지 못함
def window_picture(number:int):
    from PIL import Image                               # pip install pillow
    nowhere = CGRect(CGPoint(float("inf"), float("inf")), CGSize(0, 0))          # CGRectNull = 창 크기 그대로
    pointer = CG.CGWindowListCreateImage(nowhere, 8, number, 1)                  # 8 = 이 창만, 1 = 그림자 빼기
    if not pointer:
        return None
    try:
        data = Ref(CG.CGDataProviderCopyData(CG.CGImageGetDataProvider(pointer)))
        size = (CG.CGImageGetWidth(pointer), CG.CGImageGetHeight(pointer))
        raw = ctypes.string_at(CF.CFDataGetBytePtr(data.pointer), CF.CFDataGetLength(data.pointer))
        if CG.CGImageGetBitsPerPixel(pointer) != 32:
            return None
        return Image.frombuffer("RGBA", size, raw, "raw", "BGRA", CG.CGImageGetBytesPerRow(pointer), 1).convert("RGB")
    finally:
        CG.CGImageRelease(pointer)


# [bong][2026-12-27] 지금 마우스 화살표의 자리 -out: (x, y)
def pointer_place()->tuple[float, float]:
    event = Ref(CG.CGEventCreate(None))
    place = CG.CGEventGetLocation(event.pointer)
    return place.x, place.y


# [bong][2026-12-27] 화살표를 옮기고 움직였다고도 알림 => 자리만 바꾸면 프로그램이 몰라서 말풍선이 그대로 남음
def slide_pointer(x:float, y:float):
    event = Ref(CG.CGEventCreateMouseEvent(None, 5, CGPoint(x, y), 0))
    CG.CGEventPost(0, event.pointer)


def move_pointer(x:float, y:float):
    CG.CGWarpMouseCursorPosition(CGPoint(x, y))


# 왼쪽 단추 한 번 누르기
# -option : times = 2 이면 두 번 누르기 [bong][2026-12-27]
def click_point(x:float, y:float, times:int=1):
    moves = [(5, 0)]                                    # 5 = 움직임, 1 = 누름, 2 = 뗌
    for number in range(1, times + 1):
        moves += [(1, number), (2, number)]             # 몇 번째 누름인지 함께 알려야 두 번 누르기로 받아들임
    for kind, number in moves:
        event = Ref(CG.CGEventCreateMouseEvent(None, kind, CGPoint(x, y), 0))
        if kind != 5:
            CG.CGEventSetIntegerValueField(event.pointer, 1, number)
        CG.CGEventPost(0, event.pointer)
