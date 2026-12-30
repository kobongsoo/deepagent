#----------------------------------------------------------------------
# 색인 도구 블록 — index_documents (파일 · 폴더를 말하면 MongoDB 에 색인)
# - 텍스트 추출 → 청킹 → 벡터 생성 → 저장은 DocIndexer 포트(da_index)가 한다 (CLI index 와 같은 코드)
# - DB · ACL 그룹 · 문서 삭제는 도구 인자에 없다 => 모델이 정할 수 없게
#----------------------------------------------------------------------
from langchain_core.tools import tool      # pip install langchain-core

from da_core import BlockContext, BlockInfo, IndexReport, ToolBlock, ToolSpec, canonical_path, find_existing_path, is_network_path, network_place, nfc

from .user_paths import is_path_from_user

__all__ = ["IndexToolBlock", "format_report"]

MAX_FAILURES_SHOWN = 10             # 모델에 알려 줄 실패 수


#----------------------------------------------------------------------
# 색인 보고를 사람이 읽을 글로
#----------------------------------------------------------------------
def format_report(report:IndexReport)->str:
    lines:list = [f'경로: {report.path}',
                  f'대상 {report.total}건 — 새로 {report.added}건, 변경 {report.updated}건, '
                  f'바뀌지 않아 건너뜀 {report.skipped}건, 실패 {len(report.failed)}건',
                  f'저장한 청크 {report.chunks}개, 걸린 시간 {report.elapsed_sec}초']
    if len(report.excluded) > 0:        # [bong][2026-12-19] 문서중앙화 색인 (DA-006)
        lines.append("색인하지 않음: " + ", ".join(f'{reason} {count}건' for reason, count in report.excluded.items()))
    if report.moved > 0:
        lines.append(f'위치만 고친 문서 {report.moved}건')
    if report.removed > 0:
        lines.append(f'사라져서 지운 문서 {report.removed}건')
    if len(report.titles) > 0:
        lines.append("색인한 문서: " + ", ".join(report.titles))
    for failure in report.failed[:MAX_FAILURES_SHOWN]:
        lines.append(f'실패: {failure.path} — {failure.reason}')
    if len(report.failed) > MAX_FAILURES_SHOWN:
        lines.append(f'(실패 {len(report.failed) - MAX_FAILURES_SHOWN}건 더 있음)')
    # [bong][2026-12-30] 안전 검사로 건너뛴 파일 (DA-039)
    if len(report.blocked) > 0:
        lines.append(f'안전 검사로 건너뜀 {len(report.blocked)}건')
    for blocked in report.blocked[:MAX_FAILURES_SHOWN]:
        lines.append(f'건너뜀: {blocked.path} — {blocked.reason}')
    if len(report.blocked) > MAX_FAILURES_SHOWN:
        lines.append(f'(건너뜀 {len(report.blocked) - MAX_FAILURES_SHOWN}건 더 있음)')
    lines += report.notices
    if report.stopped:
        lines.append(f'끝까지 하지 못함: {report.stopped}')
    if not report.searchable:
        lines.append("저장은 됐지만 아직 검색에 나타나지 않음 (잠시 뒤 다시 검색)")
    return "\n".join(lines)


class IndexToolBlock(ToolBlock):

    def __init__(self):
        self.indexer = None                 # build_tools 에서 받음
        self.confirm_over_files = 100       # 파일이 이보다 많으면 먼저 물음

    def info(self)->BlockInfo:
        index_spec = ToolSpec(name="index_documents", side_effect="write", outside_time_budget=True,
                              for_subagents=False)
        return BlockInfo(name="index", description="문서 · 폴더 색인", ports=["doc_indexer"], tools=[index_spec])

    def prompt_rules(self)->str:
        return ("- 사용자가 파일이나 폴더를 인덱싱(색인 · 등록 · 학습)하라고 하면 index_documents 를 쓴다. "
                "path 에는 사용자가 말한 경로를 그대로 넣는다.\n"
                "- 경로를 말하지 않았으면 추측하지 말고 어느 파일 · 폴더인지 되묻는다.\n"
                "- 색인이 끝나면 새로 · 변경 · 건너뜀 · 실패 건수와 실패 이유를 알려 준다.")

    #------------------------------------------------------------------
    # 승인이 필요한 이유 => 사용자가 말한 경로이고 파일이 많지 않으면 바로 실행
    #------------------------------------------------------------------
    def approval_reason(self, tool_name:str, args:dict, user_texts:list[str])->str:
        # [bong][2026-12-23] 윈도우 네트워크 주소는 사용자가 그 서버를 말했을 때만 열어 봄 (아니면 열기 전에 물음)
        written = str(args.get("path") or "")
        if is_network_path(written):
            place = network_place(written)
            is_said = place != "" and any(place in nfc(text).replace("/", "\\").casefold() for text in user_texts)
            if not is_said:
                return f'직접 말하지 않은 네트워크 폴더입니다: {written}'
        path = find_existing_path(written)
        if path is None:
            return ""                       # 없는 경로는 도구가 오류로 알리고 끝남 => 물을 필요 없음
        if not is_path_from_user(path=canonical_path(path), user_texts=user_texts):
            return f'직접 말하지 않은 경로입니다: {path}'
        file_count = len(self.indexer.scan(path))
        if file_count > self.confirm_over_files:
            return f'파일이 {file_count}개입니다 (기준 {self.confirm_over_files}개): {path}'
        return ""

    def build_tools(self, context:BlockContext)->list:
        self.indexer = context.ports["doc_indexer"]
        self.confirm_over_files = int(context.settings.get("confirm_over_files", 100))
        timeout_sec = float(context.settings.get("timeout_sec", 3600))
        groups = list(context.index_groups)
        indexer = self.indexer

        @tool
        async def index_documents(path:str, force:bool=False)->str:
            """문서 파일 하나 또는 폴더 전체를 읽어 검색할 수 있게 색인한다 (텍스트 추출 → 청킹 → 벡터 생성 → DB 저장).

            Args:
                path: 사용자가 말한 파일 또는 폴더 경로
                force: 바뀌지 않은 문서도 다시 색인할지. 사용자가 다시 하라고 할 때만 true
            """
            found_path = find_existing_path(path)
            if found_path is None:
                return f'오류: 경로가 없습니다: {path} — 사용자에게 정확한 경로를 물어보세요.'
            report = await indexer.index(path=found_path, groups=groups, force=force, timeout_sec=timeout_sec,
                                         on_progress=context.notify)
            return format_report(report)

        return [index_documents]
