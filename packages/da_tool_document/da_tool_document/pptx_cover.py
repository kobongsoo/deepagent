#----------------------------------------------------------------------
# 양식 표지의 빈 자리 찾기 (DA-009 US14)
# - 표지의 제목 · 부제 · 회사 이름을 가리지 않는 가장 큰 네모에 새로 만든 그림을 놓음
# - 양식의 표지에는 배경 그림 속에 견본 삽화가 그려진 것이 많음 => 그 자리에서 무늬가 가장 많은 곳(삽화)을 덮게 함
#
# 호출 예시
# place = find_picture_place(width=842, height=595, taken=[(108, 159, 317, 260)], ground=배경그림, ratio=1.0)     # (395.0, 113.0, 369.0, 369.0) 또는 None
#----------------------------------------------------------------------
import io
import math

from PIL import Image, ImageFilter                 # pip install pillow

__all__ = ["find_picture_place"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MARGIN = 0.04                                 # 화면 가장자리에서 띄우는 몫
GAP = 20                                      # 글과 그림 사이 (pt)
MAX_HEIGHT = 0.62                             # 그림 높이의 상한 (화면에 대한 비율)
MIN_HEIGHT = 0.3                              # 이보다 작아지면 표지에 놓지 않음
MAP_SIZE = (168, 120)                          # 배경 그림을 이 크기로 줄여 무늬를 셈
COVERED = 0.9995                              # 무늬를 이만큼 덮으면 다 덮은 것으로 봄 (낮추면 삽화 끝이 그림 옆으로 비어져 나옴)
STEP = 10                                     # 놓을 곳을 이 간격으로 옮겨 가며 견줌 (pt)


# 배경 그림 → 점마다의 무늬 세기 (못 읽으면 None)
def _read_edges(ground:bytes | None):
    if ground is None:
        return None
    try:
        with Image.open(io.BytesIO(ground)) as image:
            small = image.convert("L").resize(MAP_SIZE)
            return small.filter(ImageFilter.FIND_EDGES).load()
    except Exception:                                       # wmf · emf 처럼 못 여는 그림
        return None


# 네모 안의 무늬를 모두 더함 -in : box = (왼쪽, 위, 너비, 높이)
def _busy_amount(edges, box:tuple, width:float, height:float)->float:
    if edges is None:
        return 0
    # 조금만 걸친 칸은 덮지 못한 것으로 봄 => 왼쪽 · 위는 올리고 오른쪽 · 아래는 버림
    first_x, last_x = math.ceil(box[0] / width * MAP_SIZE[0]), int((box[0] + box[2]) / width * MAP_SIZE[0])
    first_y, last_y = math.ceil(box[1] / height * MAP_SIZE[1]), int((box[1] + box[3]) / height * MAP_SIZE[1])
    total = 0
    for x in range(max(first_x, 1), min(last_x, MAP_SIZE[0] - 1)):
        for y in range(max(first_y, 1), min(last_y, MAP_SIZE[1] - 1)):
            total += edges[x, y]
    return total


#----------------------------------------------------------------------
# 그림을 놓을 자리
# -in : width, height = 화면 크기 (pt), taken = 가리면 안 되는 글의 자리들 [(왼쪽, 위, 오른쪽, 아래), …]
# -in : ground = 배경 그림 파일 내용 (없으면 None), ratio = 그림의 너비 / 높이
# -out: (왼쪽, 위, 너비, 높이) (넉넉한 자리가 없으면 None)
#----------------------------------------------------------------------
def find_picture_place(width:float, height:float, taken:list, ground:bytes | None, ratio:float)->tuple | None:
    left, top, right, bottom = width * MARGIN, height * MARGIN, width * (1 - MARGIN), height * (1 - MARGIN)
    # 1) 빈 자리 후보 => 글의 오른쪽 · 왼쪽 · 아래 · 위
    rooms = [(left, top, right, bottom)]
    if len(taken) > 0:
        rooms = [(max(box[2] for box in taken) + GAP, top, right, bottom), (left, top, min(box[0] for box in taken) - GAP, bottom),
                 (left, max(box[3] for box in taken) + GAP, right, bottom), (left, top, right, min(box[1] for box in taken) - GAP)]
    best, best_height = None, 0.0
    for room in rooms:
        shown = min(room[3] - room[1], (room[2] - room[0]) / ratio, height * MAX_HEIGHT)
        if shown > best_height:
            best, best_height = room, shown
    if best is None or best_height < height * MIN_HEIGHT:
        return None

    # 2) 그 안에서 견본 삽화를 가장 많이 덮는 곳. 비슷하면 가운데에 가까운 곳
    size = (best_height * ratio, best_height)
    edges = _read_edges(ground)
    middle = ((best[0] + best[2] - size[0]) / 2, (best[1] + best[3] - size[1]) / 2)
    places = [middle]
    for x_step in range(int((best[2] - best[0] - size[0]) // STEP) + 1):
        for y_step in range(int((best[3] - best[1] - size[1]) // STEP) + 1):
            places.append((best[0] + x_step * STEP, best[1] + y_step * STEP))
    amounts = {place: _busy_amount(edges, box=(*place, *size), width=width, height=height) for place in places}
    enough = max(amounts.values()) * COVERED
    chosen = min([place for place in places if amounts[place] >= enough], key=lambda place: abs(place[0] - middle[0]) + abs(place[1] - middle[1]))
    return (*chosen, *size)
