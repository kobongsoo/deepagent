#----------------------------------------------------------------------
# 읽을 파일 정하기 — 사용자가 말한 경로나 이름 → 읽어도 되는 파일 하나
# - 파서는 bash 격리 밖에서 돌므로, 범위를 벗어나는 경로('..' · 링크)를 여기서 직접 막는다
# - 비슷한 이름을 추측하지 않는다. 이름이 같은 파일이 여러 개면 고르지 않고 후보를 돌려준다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# finder = FileFinder(read_roots=['/문서'], extensions=['.pdf', '.md'], max_file_mb=50)
# located = finder.locate('출장안내.doc')
# if located.error == '' and len(located.candidates) == 0: print(located.path)
#--------------------------------------------------------------------------------
import os
import re
import stat
import time
from dataclasses import dataclass, field

from da_core import canonical_path, find_existing_path, is_network_path, is_same_or_under, nfc

__all__ = ["LocatedFile", "FileFinder"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
QUOTES = "\"'`“”‘’"
FIND_TIMEOUT_SEC = 5.0              # 이름으로 찾는 시간 상한
MIN_SIMILAR_CHARS = 2           # [bong][2026-12-23] 비슷한 이름을 찾을 때 이보다 짧은 말은 찾지 않음 (DA-018)


# 찾은 결과 => error 가 있으면 실패, candidates 가 있으면 사용자가 골라야 함, 둘 다 없으면 path 를 읽으면 됨
@dataclass
class LocatedFile:
    path:str = ""                   # 여는 데 쓸 실제 경로 (링크를 모두 풂)
    canonical:str = ""              # 비교 · 번호에 쓸 경로 (NFC)
    candidates:list[str] = field(default_factory=list)
    error:str = ""


# [bong][2026-12-23] 파일 이름에서 앞 번호 · 뒤 날짜 · 빈칸을 뺀 것 (DA-018)  '16.주차 운영안내_22.01.25' → '주차운영안내'
def core_name(stem:str)->str:
    text = nfc(stem).casefold().strip()
    text = re.sub(r"^\d{1,4}[.)_\-\s]+", "", text)
    text = re.sub(r"[_\-\s(]*(?:\d{2,4}[.\-_]\d{1,2}[.\-_]\d{1,2}|\d{6}|\d{8})\)?$", "", text)
    return re.sub(r"\s+", "", text)


class FileFinder:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : read_roots = 읽어도 되는 폴더 (resolve_read_roots 결과)
    # -in : extensions = ['.pdf', '.md'], max_file_mb = 50
    #------------------------------------------------------------------
    def __init__(self, read_roots:list[str], extensions:list[str], max_file_mb:float):
        self.read_roots = read_roots
        self.canonical_roots = [canonical_path(read_root) for read_root in read_roots]      # 비교용 모양
        self.extensions = [extension.lower() for extension in extensions]                   # 소문자로 비교
        self.max_file_mb = max_file_mb

    #------------------------------------------------------------------
    # 말한 글 → 읽을 파일
    # -in : path_text = '/문서/여비.doc' | '회사문서/여비.doc' | '여비.doc' | '여비'
    # -out: LocatedFile
    #------------------------------------------------------------------
    def locate(self, path_text:str)->LocatedFile:
        cleaned = path_text.strip().strip(QUOTES)
        if cleaned == "" or "\x00" in cleaned:
            return LocatedFile(error="경로가 비어 있거나 잘못됐습니다.")

        # 1) 어디서 찾을지 고르기
        expanded = os.path.expanduser(cleaned)
        has_folder = "/" in expanded or os.sep in expanded
        if os.path.isabs(expanded):
            return self._locate_absolute(expanded)
        if has_folder or cleaned in [".", ".."]:
            return self._locate_relative(cleaned)
        return self._locate_by_name(cleaned)

    # 절대경로
    def _locate_absolute(self, expanded:str)->LocatedFile:
        # [bong][2026-12-23] 윈도우 네트워크 주소는 열어 보기 전에 글자로 범위를 확인 (문서 속 지시가 엉뚱한 서버에 접속하게 만들지 못하게)
        if is_network_path(expanded) and not self._is_written_inside(expanded):
            return LocatedFile(error=self._out_of_range_error())
        found_path = find_existing_path(expanded)
        if found_path is None:
            # 범위 밖이면 있는지 없는지도 알리지 않음
            if not self._is_allowed(canonical_path(expanded)):
                return LocatedFile(error=self._out_of_range_error())
            return LocatedFile(error=f'파일이 없습니다: {nfc(expanded)} — 비슷한 파일을 대신 읽지 말고 사용자에게 알리세요.')
        return self._check_file(found_path)

    # 폴더가 든 상대경로 => 실행한 폴더 기준, 없으면 읽기 범위마다
    def _locate_relative(self, cleaned:str)->LocatedFile:
        found_by_canonical:dict = {}                    # 비교용 경로 → 찾은 경로 (같은 파일은 하나로)
        is_outside = False
        for base_dir in [os.getcwd()] + self.read_roots:
            found_path = find_existing_path(cleaned, base_dir=base_dir)
            if found_path is None:
                continue
            canonical = canonical_path(found_path)
            if self._is_allowed(canonical):
                found_by_canonical[canonical] = found_path
            else:
                is_outside = True
        if len(found_by_canonical) > 1:
            return LocatedFile(candidates=sorted(found_by_canonical))
        if len(found_by_canonical) == 1:
            return self._check_file(list(found_by_canonical.values())[0])
        if is_outside:
            return LocatedFile(error=self._out_of_range_error())
        return LocatedFile(error=f'파일이 없습니다: {cleaned} — 비슷한 파일을 대신 읽지 말고 사용자에게 알리세요.')

    #------------------------------------------------------------------
    # 이름만 말한 경우 => 읽기 범위에서 같은 이름을 찾음 (확장자까지 같은 것 먼저, 없으면 확장자를 뺀 이름)
    #------------------------------------------------------------------
    def _locate_by_name(self, name:str)->LocatedFile:
        wanted = nfc(name).casefold()
        same_name:dict = {}                             # 비교용 경로 → 찾은 경로
        same_stem:dict = {}
        deadline = time.monotonic() + FIND_TIMEOUT_SEC
        for read_root in self.read_roots:
            for folder, folder_names, file_names in os.walk(read_root):
                if time.monotonic() > deadline:
                    return LocatedFile(error="폴더가 커서 시간 안에 다 찾지 못했습니다. 사용자에게 전체 경로를 물어보세요.")
                folder_names[:] = [item for item in folder_names if not item.startswith(".")]      # 숨김 폴더는 뺌
                for file_name in file_names:
                    folded = nfc(file_name).casefold()
                    stem, extension = os.path.splitext(folded)
                    is_same_name = folded == wanted
                    is_same_stem = stem == wanted and extension in self.extensions
                    if not is_same_name and not is_same_stem:
                        continue
                    found_path = os.path.join(folder, file_name)
                    canonical = canonical_path(found_path)
                    if not self._is_allowed(canonical):                 # 범위 밖을 가리키는 링크
                        continue
                    if is_same_name:
                        same_name[canonical] = found_path
                    else:
                        same_stem[canonical] = found_path

        matches = same_name if len(same_name) > 0 else same_stem
        if len(matches) == 0:
            return LocatedFile(error=f'읽어도 되는 폴더에 이름이 같은 파일이 없습니다: {nfc(name)} — 비슷한 파일을 대신 읽지 말고 사용자에게 알리세요.')
        if len(matches) > 1:
            return LocatedFile(candidates=sorted(matches))
        return self._check_file(list(matches.values())[0])

    #------------------------------------------------------------------
    # [bong][2026-12-23] 이름이 꼭 같지는 않은 파일 찾기 => 등급 확인에서만 씀 (DA-018)
    # -in : name = '주차운영안내'
    # -out: (core_paths, similar_paths)
    #       core_paths = 앞 번호 · 뒤 날짜를 빼면 이름이 같은 파일 ['…/16.주차운영안내_22.01.25.doc'], similar_paths = 이름에 그 말이 든 나머지
    #------------------------------------------------------------------
    def find_similar(self, name:str)->tuple[list[str], list[str]]:
        stem, extension = os.path.splitext(name.strip())
        wanted = core_name(stem if extension.lower() in self.extensions else name)
        core_paths:set = set()
        similar_paths:set = set()
        if len(wanted) < MIN_SIMILAR_CHARS:             # '가' 같은 말은 거의 모든 파일에 들어 있음
            return [], []
        deadline = time.monotonic() + FIND_TIMEOUT_SEC
        for read_root in self.read_roots:
            for folder, folder_names, file_names in os.walk(read_root):
                if time.monotonic() > deadline:         # 다 못 봤으면 하나뿐인지 알 수 없음
                    return [], sorted(core_paths | similar_paths)
                folder_names[:] = [item for item in folder_names if not item.startswith(".")]
                for file_name in file_names:
                    file_stem, file_extension = os.path.splitext(file_name)
                    if file_extension.lower() not in self.extensions:
                        continue
                    file_core = core_name(file_stem)
                    if wanted not in file_core:
                        continue
                    canonical = canonical_path(os.path.join(folder, file_name))
                    if not self._is_allowed(canonical):
                        continue
                    if file_core == wanted:
                        core_paths.add(canonical)
                    else:
                        similar_paths.add(canonical)
        return sorted(core_paths), sorted(similar_paths)

    #------------------------------------------------------------------
    # 찾은 경로를 검사해 읽을 파일로 확정 => 여기서 푼 실제 경로를 그대로 열어야 함
    #------------------------------------------------------------------
    def _check_file(self, found_path:str)->LocatedFile:
        # 1) 링크와 '..' 를 모두 푼 실제 경로가 범위 안인지
        try:
            real_path = os.path.realpath(found_path)
        except OSError as e:                            # [bong][2026-12-23] 그사이 네트워크 폴더가 끊김 (윈도우)
            return LocatedFile(error=f'파일을 열 수 없습니다: {e.strerror}')
        canonical = canonical_path(real_path)
        if not self._is_allowed(canonical):
            return LocatedFile(error=self._out_of_range_error())

        # 2) 일반 파일인지 (폴더 · 장치 파일은 안 됨)
        try:
            file_stat = os.stat(real_path)
        except OSError as e:
            return LocatedFile(error=f'파일을 열 수 없습니다: {e.strerror}')
        if stat.S_ISDIR(file_stat.st_mode):
            return LocatedFile(error="폴더입니다. 파일 하나만 읽을 수 있습니다. 목록은 bash 로 보고, 여러 문서의 내용을 찾으려면 색인하라고 알리세요.")
        if not stat.S_ISREG(file_stat.st_mode):
            return LocatedFile(error="일반 파일이 아니라 읽을 수 없습니다.")

        # 3) 형식과 크기
        extension = os.path.splitext(canonical)[1].lower()
        if extension not in self.extensions:
            return LocatedFile(error=f'지원하지 않는 형식입니다: {extension or "확장자 없음"} (지원: {" ".join(self.extensions)})')
        size_mb = file_stat.st_size / (1024 * 1024)
        if size_mb > self.max_file_mb:
            return LocatedFile(error=f'파일이 너무 큽니다: {size_mb:.0f}MB (상한 {self.max_file_mb:g}MB). 내용을 찾으려면 색인하라고 알리세요.')
        return LocatedFile(path=real_path, canonical=canonical)

    # [bong][2026-12-23] 적힌 글자만으로 읽기 범위 안인지 (디스크를 건드리지 않음, 대소문자 무시)
    def _is_written_inside(self, path_text:str)->bool:
        written = nfc(os.path.normpath(path_text)).casefold()
        return any(is_same_or_under(path=written, parent=nfc(os.path.normpath(root)).casefold()) for root in self.read_roots)

    # [bong][2026-12-31] 읽어도 되는 폴더인지 => 레시피 템플릿을 폴더 위치로 고를 때 (DA-044 FR-042). 링크를 푼 실제 자리로 봄
    def is_allowed_folder(self, path:str)->bool:
        return self._is_allowed(canonical_path(path)) and os.path.isdir(path)

    def _is_allowed(self, canonical:str)->bool:
        return any(is_same_or_under(path=canonical, parent=root) for root in self.canonical_roots)

    def _out_of_range_error(self)->str:
        return ("읽어도 되는 폴더가 아닙니다. 설정 [tools.read].read_roots 에 그 폴더를 더해야 한다고 알리세요. "
                f'지금 읽을 수 있는 폴더: {", ".join(nfc(read_root) for read_root in self.read_roots)}')
