#----------------------------------------------------------------------
# 화면이 바뀌었는지 보기 (plan Phase 0) — 마우스 클릭을 엿듣지 않고 그림만 견준다
# - 크게 바뀜(large) : 화면을 옮김 · 대화창이 뜸
# - 조금 바뀜(small) : 체크 표시 · 글자 입력일 수도, 마우스를 올려 색이 변한 것 · 시계일 수도 있음
#                     => 부르는 쪽(loop)이 단추 목록의 상태까지 견주어 가린다
#----------------------------------------------------------------------
from PIL import Image, ImageChops

from .types import ScreenElement

__all__ = ["inside", "changed_cells", "CURSOR_CELLS", "shrink", "compare", "is_settled", "elements_key"]

CELL = 4                            # 가로세로 4점을 한 칸으로 줄여 견줌
LEVEL = 20                          # 밝기가 이만큼(0~255) 넘게 달라진 칸만 셈
SMALL_CELLS = 3                     # 이보다 적으면 그대로
CURSOR_CELLS = 30                   # 멈췄는지 볼 때 이만큼은 봐줌 (깜박이는 입력 커서. 배율 200% 까지)
LARGE_RATIO = 0.03                  # 화면의 3% 가 넘으면 크게 바뀜


# 견주기 좋게 줄인 흑백 그림
def shrink(image:Image.Image)->Image.Image:
    return image.convert("L").reduce(CELL)


# 줄인 그림에서 그 자리의 안쪽만 => 누르기만 해도 바뀌는 테두리는 뺌
# -in : small = shrink 결과, box = (왼쪽, 위, 오른쪽, 아래) 창 안의 점
def inside(small:Image.Image, box:tuple)->Image.Image:
    left, top, right, bottom = [value // CELL for value in box]
    return small.crop((left + 2, top + 2, max(left + 3, right - 2), max(top + 3, bottom - 2)))


# 많이 달라진 칸 수
def changed_cells(before:Image.Image, after:Image.Image)->int:
    histogram = ImageChops.difference(before, after).histogram()
    return sum(histogram[LEVEL + 1:])


# 화면이 멈췄는지 => 커서가 깜박이는 것은 멈춘 것으로 봄
def is_settled(before:Image.Image, after:Image.Image)->bool:
    return before.size == after.size and changed_cells(before, after) <= CURSOR_CELLS


#----------------------------------------------------------------------
# 줄인 그림 둘 견주기
# -out: 'same' | 'small' | 'large' (크기가 달라졌으면 large)
#----------------------------------------------------------------------
def compare(before:Image.Image, after:Image.Image)->str:
    if before.size != after.size:
        return "large"
    changed = changed_cells(before, after)
    if changed < SMALL_CELLS:
        return "same"
    if changed > before.width * before.height * LARGE_RATIO:
        return "large"
    return "small"


# 단추 목록의 이름 · 상태 · 자리 => 이것이 같으면 할 일이 달라지지 않은 것으로 봄
def elements_key(elements:list[ScreenElement])->tuple:
    return tuple((element.role, element.name, element.state, element.box) for element in elements)
