#----------------------------------------------------------------------
# da_tool_mpower — 문서중앙화(MPower) 둘러보기 · 찾기 · 읽기 · 내 폴더에 새 문서 저장
# - block.py : 커넥터 프로그램에 시키는 일을 deepagent 도구로 감싼 것 (설정에는 "da_tool_mpower.block:MpowerToolBlock")
# - save_block.py : 새 문서 저장 ("da_tool_mpower.save_block:MpowerSaveBlock", 기본 꺼짐, 커넥터의 MC-001)
# - 서버와 통신하는 코드는 커넥터 프로젝트에 있다 (DA-007)
#----------------------------------------------------------------------
from .block import *
from .save_block import *
