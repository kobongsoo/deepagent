#----------------------------------------------------------------------
# da_web_form — 화면 레시피 (DA-026). 차례는 프로그램이 정하고, 모델은 사용자의 말에서 조각을 찾을 때만 부른다
#----------------------------------------------------------------------
from .blocked import *
from .browser import *
from .dates import *
from .forbidden_sites import *     # [bong][2026-12-25] 쇼핑 레시피 (DA-028)
from .login_file import *
from .phrases import *
from .recipe_file import *
from .runner import *
from .shop import *                # [bong][2026-12-25] DA-028
from .types import *
from .values import *
