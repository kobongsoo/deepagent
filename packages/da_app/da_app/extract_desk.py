#----------------------------------------------------------------------
# 추출 블록에 줄 것 묶기 — 파일 찾기 · 표 저장 · 값 견주기 (DA-031)
# - 블록끼리는 서로 import 하지 않으므로, 이미 있는 규칙을 조립기가 묶어 포트 하나로 준다
#   파일 찾기 = 읽기 도구와 같은 폴더 · 형식 · 크기 (da_tool_document 의 FileFinder)
#   저장      = 문서 만들기 도구와 같은 폴더 · 이름 규칙 · 덮어쓰기 없음 (write_file)
#   값 견주기 = 답의 값 검사와 같은 표기 맞추기 (da_agent 의 korean_facts, DA-022)
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# desk = AppExtractDesk(settings=config['tools']['extract'], notify=print)
# paths, error = desk.find_files('계약서')          # 폴더 이름 → 그 안의 문서들
#--------------------------------------------------------------------------------
import os
import re
from typing import Callable

from da_core import canonical_path, find_existing_path, is_network_path, nfc, resolve_read_roots
from da_tool_document.find_file import FileFinder
from da_tool_document.read_block import DEFAULT_EXTENSIONS, file_hash
from da_tool_document.write_file import clean_file_name, resolve_output_dir, save_new_file

__all__ = ["AppExtractDesk"]

SHEET_EXTENSION = ".xlsx"
FOLDER_WORDS = re.compile(r"\s*(?:폴더|디렉터리|디렉토리)$")     # '계약서 폴더' → '계약서'
MAX_FOUND = 1000                                 # 폴더에서 이름을 모을 최대 수


class AppExtractDesk:

    # -in : settings = [tools.extract] 절 (읽기 폴더 · 저장 폴더는 config.py 가 [tools.read] · [tools.create] 에서 베껴 둠)
    def __init__(self, settings:dict, notify:Callable[[str], None]):
        self.settings = settings
        found, missing = resolve_read_roots(settings.get("read_roots"), section="tools.read")
        for path in missing:
            notify(f'[주의] [tools.read].read_roots 의 폴더가 없습니다: {path}')
        self.finder = FileFinder(read_roots=found, extensions=settings.get("extensions", DEFAULT_EXTENSIONS),
                                 max_file_mb=float(settings.get("max_file_mb", 50)))

    #==============================================================
    # 파일 찾기
    #==============================================================
    #------------------------------------------------------------------
    # 말한 파일 · 폴더 → 읽어도 되는 파일들
    # -in : target = '/문서/계약서' | '계약서 폴더' | '용역계약.hwpx'
    # -out: (paths:list = 이름 순서, error:str = 못 찾은 까닭)
    #------------------------------------------------------------------
    def find_files(self, target:str)->tuple[list[str], str]:
        cleaned = target.strip().strip("\"'`“”‘’")
        # 1) 파일 하나인지 (범위 검사는 FileFinder 가 함)
        located = self.finder.locate(cleaned)
        if located.path != "":
            return [located.path], ""
        if len(located.candidates) > 0:
            names = ", ".join(located.candidates[:5])
            return [], f'이름이 같은 파일이 {len(located.candidates)}개입니다. 어느 것인지 사용자에게 물어보세요: {names}'
        # 2) 폴더인지
        folders = self._find_folders(cleaned)
        if len(folders) == 0:                           # 이름 뒤에 '폴더' 를 붙여 말함
            folders = self._find_folders(FOLDER_WORDS.sub("", cleaned))
        if len(folders) > 1:
            return [], f'이름이 같은 폴더가 {len(folders)}개입니다. 어느 것인지 사용자에게 물어보세요: {", ".join(folders[:5])}'
        if len(folders) == 0:
            return [], located.error
        paths = self._list_folder(folders[0])
        if len(paths) == 0:
            return [], f'폴더에 읽을 수 있는 문서가 없습니다: {nfc(folders[0])}'
        return paths, ""

    #------------------------------------------------------------------
    # 폴더 찾기 => 읽기 범위 안의 것만
    # -out: folders:list[str] (이름만 말했으면 읽기 범위에서 같은 이름을 모두)
    #------------------------------------------------------------------
    def _find_folders(self, text:str)->list[str]:
        if text == "" or "\x00" in text:
            return []
        expanded = os.path.expanduser(text)
        has_folder = "/" in expanded or os.sep in expanded
        # 1) 경로로 말함
        if os.path.isabs(expanded):
            if is_network_path(expanded) and not self.finder._is_written_inside(expanded):      # 열어 보기 전에 글자로 범위 확인
                return []
            return self._keep_folders([find_existing_path(expanded)])
        if has_folder:
            found = [find_existing_path(text, base_dir=base) for base in [os.getcwd()] + self.finder.read_roots]
            return self._keep_folders(found)
        # 2) 이름만 말함
        wanted = nfc(text).casefold()
        found:list = []
        for read_root in self.finder.read_roots:
            if nfc(os.path.basename(read_root)).casefold() == wanted:
                found.append(read_root)
            for folder, folder_names, _ in os.walk(read_root):
                folder_names[:] = [name for name in folder_names if not name.startswith(".")]
                found.extend(os.path.join(folder, name) for name in folder_names if nfc(name).casefold() == wanted)
        return self._keep_folders(found)

    # 폴더이고 읽기 범위 안인 것만 (같은 폴더는 하나로)
    def _keep_folders(self, paths:list)->list[str]:
        kept:dict = {}
        for path in paths:
            if path is None or not os.path.isdir(path):
                continue
            canonical = canonical_path(path)
            if self.finder._is_allowed(canonical):
                kept[canonical] = path
        return [kept[canonical] for canonical in sorted(kept)]

    # 폴더 안의 문서들 => 숨김 · 읽기 범위 밖을 가리키는 링크 · 못 읽는 형식 · 너무 큰 파일은 뺌
    def _list_folder(self, folder:str)->list[str]:
        paths:dict = {}
        for base, folder_names, file_names in os.walk(folder):
            folder_names[:] = sorted(name for name in folder_names if not name.startswith("."))
            for name in sorted(file_names):
                is_hidden = name.startswith(".") or name.startswith("~$")          # '~$' = 오피스가 여는 동안 만드는 파일
                if is_hidden or os.path.splitext(name)[1].lower() not in self.finder.extensions:
                    continue
                located = self.finder.locate(os.path.join(base, name))
                if located.path != "":
                    paths[located.canonical] = located.path
                if len(paths) >= MAX_FOUND:
                    return list(paths.values())
        return list(paths.values())

    def content_hash(self, path:str)->str:
        return file_hash(path)

    #==============================================================
    # 저장
    #==============================================================
    #------------------------------------------------------------------
    # 저장할 이름 검사
    # -out: (name:str = '계약목록.xlsx', path:str = 전체 경로, error:str = 거부 이유)
    #------------------------------------------------------------------
    def check_name(self, file_name:str)->tuple[str, str, str]:
        name, error = clean_file_name(file_name=file_name, extensions=[SHEET_EXTENSION])
        if error != "":
            return "", "", error
        path = os.path.join(resolve_output_dir(self.settings.get("output_dir")), name)
        if os.path.lexists(path):
            return "", "", f'같은 이름의 파일이 이미 있어 저장하지 않았습니다: {name} — 덮어쓸 수 없습니다. 다른 이름을 사용자에게 물어보세요.'
        return name, nfc(path), ""

    # 표 저장 (같은 이름이 있으면 FileExistsError, 쓸 수 없으면 OSError · ValueError)
    def save_table(self, name:str, markdown:str)->str:
        from da_tool_document.office_writer import write_file      # 저장할 때만 필요해 여기서 import
        data = write_file(name=name, text=markdown)
        return nfc(save_new_file(resolve_output_dir(self.settings.get("output_dir")), name, data))

    #==============================================================
    # 값 견주기 (DA-022 의 함수를 그대로 부름)
    #==============================================================
    def value_facts(self, text:str)->list:
        from da_agent.korean_facts import extract_facts            # 에이전트 꾸러미는 무거워 쓸 때만 import
        return extract_facts(text)

    def source_facts(self, text:str)->list:
        from da_agent.korean_facts import evidence_facts
        return evidence_facts(text)

    def is_same_fact(self, a, b)->bool:
        from da_agent.korean_facts import is_same_fact
        return is_same_fact(a, b)
