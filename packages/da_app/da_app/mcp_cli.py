#----------------------------------------------------------------------
# deepagent mcp serve (DA-017) — 다른 AI 클라이언트가 이 명령을 띄워 검색 · 근거 도구를 쓴다
# - 종료 코드 : 0 정상 · 1 설정 때문에 켜지 않음 · 2 저장소 연결 실패
# - stdout 은 MCP 통신용이라 알림은 모두 stderr
# - [bong][2026-12-24] [mcp_server].transport = "http" 면 사내망 HTTP 로 (US4). 켜 두면 여러 클라이언트가 주소 · 토큰으로 붙음
#----------------------------------------------------------------------
import asyncio
import sys

from .app import App, view_groups
from .mcp_server import (CallLimiter, McpRefused, build_mcp_server, check_mcp_clients, http_settings, mcp_settings, open_listener,
                         select_exposed, serve_http, serve_stdio)
from .registry import block_infos

__all__ = ["run_mcp"]


#----------------------------------------------------------------------
# -in : config = 설정, recorder = JsonlRecorder, notify = 알림 함수(stderr)
# -out: 종료 코드 (저장소에 못 붙으면 PortError → main 이 2 로)
#----------------------------------------------------------------------
def run_mcp(config:dict, recorder, notify)->int:
    http:dict | None = None                             # HTTP 로 켤 때의 주소 · 포트 · 토큰 · 열어 둔 소켓
    try:
        check_mcp_clients(config)
        settings = mcp_settings(config)
        exposure = select_exposed(infos=block_infos(config["tools"]), allow_list=settings["tools"])
        skipped = ", ".join(f'{name}({reason})' for name, reason in exposure.skipped)
        if skipped != "":
            notify(f'내보내지 않음: {skipped}')
        if len(exposure.exposed) == 0:
            raise McpRefused("내보낼 도구가 없습니다 ([mcp_server].tools)")
        if settings["transport"] == "http":             # [bong][2026-12-24] US4
            http = http_settings(config)
            http["listener"] = open_listener(host=http["host"], port=http["port"])
    except McpRefused as e:
        print(f'[error]{e}', file=sys.stderr)
        return 1
    try:
        asyncio.run(_serve(config=config, settings=settings, exposure=exposure, recorder=recorder, notify=notify, http=http))
    finally:
        if http is not None:
            http["listener"].close()                    # 저장소에 못 붙어 끝날 때도 포트를 놓음
    return 0


# -option : http = {'host', 'port', 'token', 'listener'} (None 이면 stdio)
async def _serve(config:dict, settings:dict, exposure, recorder, notify, http:dict | None=None):
    app = App(config=config, notify=notify)
    try:
        await app.store.ping()                          # 처음부터 못 쓰는 상태면 켜지 않음
        # 내보낼 도구가 든 블록만 불러옴 => 저장 · 둘러보기 · 문서중앙화 블록은 만들지도 않음
        without = [name for name in config["tools"]["enabled"] if name not in exposure.blocks]
        tools:list = []
        specs:dict = {}
        for loaded in app.load_blocks(without=without, read_only=True):
            for tool in loaded.tools:
                if tool.name in exposure.exposed:
                    tools.append(tool)
            specs.update({spec.name: spec for spec in loaded.info.tools})
        groups = view_groups(config.get("acl", {}).get("groups", ["all"]))
        notify(f'MCP 서버({settings["transport"]}) · 내보냄: {", ".join(exposure.exposed)} · 검색 범위: {", ".join(groups)}')
        server = build_mcp_server(tools=tools, limiter=CallLimiter(settings["max_calls_per_minute"]), recorder=recorder, notify=notify,
                                  hooks=app.make_hook_gate(), specs=specs)              # [bong][2026-12-30] DA-037
        if http is None:
            await serve_stdio(server)
            return
        url_host = f'[{http["host"]}]' if ":" in http["host"] else http["host"]
        notify(f'주소: http://{url_host}:{http["port"]}/mcp · 머리에 Authorization: Bearer <토큰> 필요 · 끝내려면 Ctrl+C')
        if http["host"] not in ["127.0.0.1", "::1", "localhost"]:
            notify("[주의] 암호화하지 않는 HTTP 입니다. 토큰과 문서 글이 그대로 오가므로 믿는 사내망에서만 쓰거나 앞에 HTTPS 프록시를 두세요")
        await serve_http(server=server, notify=notify, **http)
    finally:
        await app.aclose()
