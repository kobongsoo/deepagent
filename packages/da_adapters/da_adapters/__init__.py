#----------------------------------------------------------------------
# da_adapters — 포트 구현 모음 (바깥 서버 · DLL 을 아는 유일한 곳)
#----------------------------------------------------------------------
from .disk_check import *
from .docparse import *
from .embedder import *
from .field_reader import *          # [bong][2026-12-28] 문서 조각에서 칸의 값을 JSON 으로 받기 (DA-031)
from .hook_runner import *          # [bong][2026-12-30] 도구 호출 훅 프로그램 돌리기 (DA-037)
from .image_checker import *         # [bong][2027-01-01] 다 그린 그림 살펴보기 (DA-045)
from .jev import *                  # [bong][2026-12-21] 관련 판정 서버 (DA-001 T020c)
from .moai_grade import *           # [bong][2026-12-23] 저장 전 등급 검사 서버 (DA-015)
from .field_store import *
from .mongo_mpower import *
from .mongo_store import *
from .mpower_link import *
from .note_reader import *          # [bong][2027-01-01] 회의 녹취록에서 메모 줄 뽑기 (DA-047)
from .recorder import *
from .reranker import *
from .scene_reader import *          # [bong][2026-12-27] 동영상 장면을 보고 답하기 (DA-030)
from .survey_asker import *          # [bong][2027-01-02] 훑기가 모델에 묻는 길 (DA-053)
from .uni_store import *             # [bong][2026-12-24] UNI-INDEX 저장 · 검색 (UI-001 1단계)
from .volume_store import *          # [bong][2026-12-29] 하루에 연 문서 수 (DA-036)
