#----------------------------------------------------------------------
# 그림 도구에 줄 저장 기능 묶기 (DA-045 FR-003)
# - 블록끼리는 서로 import 하지 않으므로, 문서 만들기 도구의 저장 규칙을 조립기가 묶어 포트 하나로 준다
#   이름 검사 · 정한 폴더 바로 아래에만 · 덮어쓰지 않음이 문서와 똑같다
#----------------------------------------------------------------------
from da_core import ConfigError
from da_tool_document.write_file import clean_file_name, resolve_output_dir, save_new_file

__all__ = ["AppImageDesk"]

PICTURE_EXTENSIONS = [".png"]


class AppImageDesk:

    # -in : name = '보안교육_AI생성.png' -out: (name:str, error:str = '' 또는 거절하는 까닭)
    def clean_name(self, name:str)->tuple[str, str]:
        return clean_file_name(file_name=name, extensions=PICTURE_EXTENSIONS)

    # -in : output_dir = '~/Documents/deepagent/그림' -out: 실제 경로 (너무 넓거나 잘못된 값이면 ConfigError)
    def folder(self, output_dir)->str:
        try:
            return resolve_output_dir(output_dir)
        except ConfigError as e:
            raise ConfigError(str(e).replace("[tools.create]", "[tools.image]")) from None

    # 새 파일로 저장 -out: path:str (같은 이름이 있으면 FileExistsError)
    def save(self, folder:str, name:str, data:bytes)->str:
        return save_new_file(output_dir=folder, name=name, data=data)
