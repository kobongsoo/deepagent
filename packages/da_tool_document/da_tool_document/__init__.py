#----------------------------------------------------------------------
# da_tool_document — 문서 파일 도구 블록 둘 (따로 켜고 끌 수 있음)
# - ReadToolBlock   : read_document   — 색인하지 않은 문서도 파일에서 바로 읽기
# - CreateToolBlock : create_document — 새 문서를 파일로 저장
#----------------------------------------------------------------------
from .create_block import *
from .find_file import *
from .read_block import *
from .write_file import *
