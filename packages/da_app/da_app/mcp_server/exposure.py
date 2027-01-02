#----------------------------------------------------------------------
# 내보낼 도구 고르기 (DA-017 FR-002)
# - 허용 목록에 있고, 읽기 도구이고, 내보내기 금지 도구가 아닌 것만
# - 읽기 표시만 믿지 않는다 => bash(폴더 둘러보기) · mpower_*(브라우저 허락이 필요한 연결)도 읽기 도구라서
#----------------------------------------------------------------------
from dataclasses import dataclass, field

from da_core import BlockInfo

__all__ = ["Exposure", "select_exposed"]

FORBIDDEN_NAMES = ["bash", "look_video", "survey_documents"]     # [bong][2026-12-27] look_video : 동영상 장면은 이 화면 안에서만 (DA-030 FR-014)
FORBIDDEN_PREFIX = "mpower_"
SIDE_EFFECT_TEXTS = {"write": "쓰기", "external": "외부로 보냄"}


@dataclass
class Exposure:
    exposed:list[str] = field(default_factory=list)             # 내보낼 도구 이름
    skipped:list[tuple[str, str]] = field(default_factory=list) # (이름, 내보내지 않는 이유)
    blocks:list[str] = field(default_factory=list)              # 내보낼 도구가 든 블록 이름 => 이것만 불러옴


#----------------------------------------------------------------------
# -in : infos = {'rag': BlockInfo, …} (켜진 블록들), allow_list = 설정 [mcp_server].tools
# -out: Exposure
#----------------------------------------------------------------------
def select_exposed(infos:dict[str, BlockInfo], allow_list:list[str])->Exposure:
    # 1) 도구 이름 → (블록 이름, 부작용)
    known:dict = {}
    for block_name, info in infos.items():
        for spec in info.tools:
            known[spec.name] = (block_name, spec.side_effect)

    # 2) 허용 목록을 차례로 봄
    result = Exposure()
    for name in dict.fromkeys(allow_list):                      # 두 번 적은 이름은 한 번만
        if name in FORBIDDEN_NAMES or name.startswith(FORBIDDEN_PREFIX):
            result.skipped.append((name, "내보내기 금지 도구"))
            continue
        if name not in known:
            result.skipped.append((name, "켜진 블록에 없음"))
            continue
        block_name, side_effect = known[name]
        if side_effect != "read":
            result.skipped.append((name, SIDE_EFFECT_TEXTS.get(side_effect, side_effect)))
            continue
        result.exposed.append(name)
        if block_name not in result.blocks:
            result.blocks.append(block_name)
    return result
