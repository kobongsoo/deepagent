#----------------------------------------------------------------------
# 도구 블록 등록 — 설정에 적힌 블록을 불러와 도구를 만든다
# - 새 블록을 더할 때 이 파일은 고치지 않는다 ([tools].enabled 와 [tools.이름].block 만 적으면 됨)
#----------------------------------------------------------------------
import importlib
from dataclasses import dataclass
from typing import Any, Callable

from da_core import BlockContext, BlockInfo, ConfigError, ToolBlock

__all__ = ["LoadedBlock", "load_blocks", "block_infos"]


# 불러온 블록 하나
@dataclass
class LoadedBlock:
    info:BlockInfo
    block:ToolBlock
    tools:list


#----------------------------------------------------------------------
# 'da_tool_rag:RagToolBlock' → 블록 객체
#----------------------------------------------------------------------
# [bong][2026-12-27] -in : settings = [tools.이름] 절 => 도구 목록(info)을 묻기 전에 블록에 알려 줌 (DA-030)
def _import_block(name:str, location:str, settings:dict)->ToolBlock:
    if ":" not in location:
        raise ConfigError(f'[tools.{name}].block 은 "모듈:클래스" 모양이어야 함:{location!r}')
    module_name, class_name = location.split(":", 1)
    try:
        module = importlib.import_module(module_name)
        block_class = getattr(module, class_name)
    except (ImportError, AttributeError) as e:
        raise ConfigError(f'블록을 불러올 수 없음:[tools.{name}] {location} — {e}') from e
    block = block_class()
    block.configure(settings)
    return block


#----------------------------------------------------------------------
# [bong][2026-12-23] 켜진 블록이 알리는 도구 목록만 보기 (도구는 만들지 않음, DA-017)
# -out: {'rag': BlockInfo, …}
#----------------------------------------------------------------------
def block_infos(tools_config:dict)->dict[str, BlockInfo]:
    infos:dict = {}
    for name in tools_config["enabled"]:
        settings = tools_config.get(name)
        if settings is None or "block" not in settings:
            raise ConfigError(f'[tools.{name}].block 이 없음')
        infos[name] = _import_block(name=name, location=settings["block"], settings=settings).info()
    return infos


# [bong][2026-12-30] 설정에 있는 모든 블록의 도구 이름 (DA-037) => 지금 꺼 둔 도구에 훅을 걸어 두어도 오타로 보지 않게
def tool_names(tools_config:dict)->list[str]:
    names = [name for name, settings in tools_config.items() if isinstance(settings, dict) and "block" in settings]
    infos = block_infos({**tools_config, "enabled": names})
    return [spec.name for info in infos.values() for spec in info.tools]


#----------------------------------------------------------------------
# 켜진 블록 모두 불러오기
# -in : tools_config = 설정 [tools] 절 {"enabled": ["rag"], "rag": {"block": …}}
# -in : ports = {"doc_search": …, "doc_indexer": …}
# -in : groups · index_groups = ACL 그룹, notify = 진행 알림 함수
# -out: blocks:list[LoadedBlock] (이름이 겹치거나 포트가 없으면 ConfigError)
#----------------------------------------------------------------------
# [bong][2026-12-21] -option : read_only = True 면 읽기 도구가 하나도 없는 블록은 만들지 않음 (DA-011)
# => 예약 실행(launchd)에서 저장 블록이 만들 때 ~/Documents 를 열다가 macOS 개인정보 보호에 막혀 멈췄음
def load_blocks(tools_config:dict, ports:dict[str, Any], groups:list[str], index_groups:list[str],
                notify:Callable[[str], None], read_only:bool=False)->list[LoadedBlock]:
    blocks:list = []
    owner_by_tool:dict = {}                         # 도구 이름 → 블록 이름 (겹침 확인용)

    for name in tools_config["enabled"]:
        settings = tools_config.get(name)
        if settings is None or "block" not in settings:
            raise ConfigError(f'[tools.{name}].block 이 없음')
        block = _import_block(name=name, location=settings["block"], settings=settings)
        info = block.info()
        has_read_tool = any(tool_spec.side_effect == "read" for tool_spec in info.tools)
        if read_only and not has_read_tool:
            continue

        # 1) 필요한 포트가 있는지
        for port_name in info.ports:
            if port_name not in ports:
                raise ConfigError(f'블록 {name} 에 필요한 포트가 없음:{port_name}')

        # 2) 도구 이름이 겹치는지
        for tool_spec in info.tools:
            if tool_spec.name in owner_by_tool:
                raise ConfigError(f'도구 이름이 겹침:{tool_spec.name} (블록 {owner_by_tool[tool_spec.name]} · {name})')
            owner_by_tool[tool_spec.name] = name

        # 3) 블록이 요구한 포트만 넣어 도구 만들기
        block_ports:dict = {}
        for port_name in info.ports:
            block_ports[port_name] = ports[port_name]
        for port_name in info.optional_ports:           # [bong][2026-12-30] 있으면 쓰는 포트 (DA-039)
            if ports.get(port_name) is not None:
                block_ports[port_name] = ports[port_name]
        context = BlockContext(settings=settings, ports=block_ports, groups=groups, index_groups=index_groups,
                               notify=notify)
        tools = block.build_tools(context)

        # 4) 알린 이름과 실제 도구가 같은지 => 부작용 표시가 빠진 도구가 몰래 끼지 못하게
        declared_names = sorted(tool_spec.name for tool_spec in info.tools)
        built_names = sorted(tool.name for tool in tools)
        if declared_names != built_names:
            raise ConfigError(f'블록 {name} 의 도구 목록이 다름: 알림 {declared_names}, 실제 {built_names}')
        blocks.append(LoadedBlock(info=info, block=block, tools=tools))
    return blocks
