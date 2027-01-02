#----------------------------------------------------------------------
# 레시피를 고르지 않은 질문과 비슷한 레시피 찾기 (DA-044 US11 · US12) — 쓸지는 화면이 사용자에게 물음
# - 무엇을 부르는 말인지는 모두 레시피 파일에 있음 : SKILL.md 의 name · description · examples(부르는 말)
#   => 레시피를 더하거나 부르는 말을 바꿀 때 이 코드를 고치지 않음. 여기에는 어느 레시피에나 같은 말투 규칙만 둠
# - 일을 하는 레시피(저장 · 화면 · 프로그램)는 시키는 말일 때만, 읽기만 하는 레시피는 부르는 말 · 이름이 질문에 있을 때만
#   => 뜻 점수(임베딩)만으로는 "휴가 신청은 어떻게 해?" 와 "휴가 신청해줘" 를 가르지 못함
# - 임베딩 서버에 붙지 못하면 글자로만 고름
#
# 호출 예시
# matcher = RecipeMatcher(config=config, embedder=embedder)
# recipes = await matcher.find('카카오톡으로 홍길동에게 늦는다고 보내줘')      # [Recipe, …] (3개까지, 없으면 [])
#----------------------------------------------------------------------
import asyncio
import math
import re
import time

from da_core import PortError

from .index_file import update_index
from ..care_flags import is_mail_ready, is_research_ready, is_work_ready                 # [bong][2027-01-02] DA-050
from .store import Recipe, is_mail_recipe, is_work_recipe, list_recipes

__all__ = ["QuickEmbedder", "RecipeMatcher"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_FOUND = 3
MAX_QUESTION_CHARS = 1000
EMBED_REST_SEC = 60                           # 못 붙었으면 이만큼은 다시 묻지 않음 => 보낼 때마다 5초씩 기다리지 않게
EMBED_WAIT_SEC = 5                            # [bong][2027-01-01] 임베딩 서버가 끊겼을 때 보내기가 몇 분씩 멈추지 않게 (US14)
MIN_SCORE = 0.42                              # 이름 · 설명과의 뜻 점수 문턱 (질문 63개로 정함)
MIN_EXAMPLE_SCORE = 0.6                       # 부르는 말과의 뜻 점수 문턱
MIN_SAME_CHARS = 3                            # 레시피 이름과 이어서 겹치는 글자 수
PICTURE_WORDS = re.compile(r"그림|이미지|삽화|일러스트|그려")      # [bong][2027-01-01] 그림을 만드는 레시피는 이 말이 있을 때만 (DA-045)
PICTURE_TEMPLATE = re.compile(r"(?:그림|이미지|삽화|일러스트)\s*(?:\d+\s*번?\s*)?(?:템플릿|탬플릿|템플렛|양식|서식)")          # [bong][2027-01-01] '일러스트 1번 템플릿' 은 템플릿 이름 => 그려 달라는 말이 아님 (US14)
NO_PICTURE = re.compile(r"(?:그림|이미지|삽화|일러스트)\S*\s*(?:넣지|그리지|만들지|쓰지|빼|없이|말고|필요\s*없)")          # [bong][2027-01-01] '그림은 넣지 마' => 그림을 그리는 레시피가 아님 (DA-010 US6)
AUDIO_MAKER = "create_audio"                  # [bong][2027-01-02] 음성 만들기 도구 (DA-049)
# 음성을 만들어 달라는 말만 => '이 음성으로 회의록 만들어줘' 는 음성을 읽는 쪽 (DA-047)
AUDIO_WORDS = re.compile(r"(?:음성|소리|목소리|오디오|녹음|mp3|m4a)\s*(?:파일|본|자료|버전)?\s*(?:으로|로)?\s*(?:좀\s*)?(?:\S+\s*분\S*\s*)?(?:만들|저장|바꿔|변환|읽어|들려|요약|뽑아|내\s?줘|해\s?줘|부탁)|읽어\s*(?:줘|주세요|줄래|달라)|낭독", re.IGNORECASE)
AUDIO_SOURCE = re.compile(r"(?:이|그|저|붙인|첨부한?|올린|회의)\s*(?:음성|녹음|오디오)|(?:음성|녹음|오디오)\s*(?:파일)?\s*(?:을|를|에서|내용)|(?:회의록|보고서|문서|녹취록|글|텍스트)(?:을|를)?\s*(?:으로|로)?\s*(?:작성|만들|정리|써)", re.IGNORECASE)
# [bong][2027-01-02] 메일 레시피를 부르는 말투 (DA-050 US6) => '메일 서버 규정' · '답장 쓰는 방법' 은 문서를 찾는 질문
REPLY_TOOL = "read_mail"                      # 이 도구가 있으면 답장을 쓰는 레시피
MAIL_ASK = re.compile(r"(?:메일|편지함)\S*\s*(?:[^.?!\n]{0,14}\s)?(?:왔|온\s*(?:거|것|게)|들어온|있(?:어|나|니|는지|습니까|어요)|없(?:어|나|니)|확인|보여|알려|뭐|읽)|(?:새|안\s*읽은|답할|답장할|회신할|받은)\s*메일|새로\s*온\s*메일", re.IGNORECASE)
REPLY_ASK = re.compile(r"(?:답장|답메일|답신|회신)\S*\s*(?:[^.?!\n]{0,10}\s)?(?:써|쓰|적어|작성|초안|해\s*(?:줘|주세요)|만들|부탁)|(?:라고|다고|겠다고|된다고)\s*(?:답장|회신|답신)")
NOT_MAIL = re.compile(r"규정|지침|서버|보안|방법|요령|기준|어떻게|문서|공문|보고서|양식|서식|템플릿|계정|비밀번호|설정|용량|주소록|정책|매뉴얼|예절|규칙")
# [bong][2027-01-02] 작업 장부를 묻는 말투 (DA-052 US4) => 내가 한 일 · 안 끝난 일을 물을 때만. 사내 문서를 찾는 말에는 걸리지 않게
WORK_ASK = re.compile(r"(?:안|못|덜)\s*(?:끝난|끝낸|마친|한)\s*(?:거|것|게|건|일|작업)|(?:마무리|저장)\s*(?:가|를|도)?\s*(?:안|못)\s*(?:된|한|했)\s*(?:거|것|게|건|일|작업|문서|초안)|하던\s*(?:거|것|게|일|작업)|(?:하|만들)다\s*(?:만|말았던|멈춘)\s*(?:거|것|게|일|작업|문서|초안)"
                      r"|(?:어제|그제|오늘|아까|이번\s*주|지난\s*주|이번\s*달|지난\s*달|최근|요즘|[월화수목금토일]요일)\S*\s*(?:에|까지)?\s*(?:내가|나|내)?\s*(?:너랑|너한테)?\s*(?:뭐|뭘|무엇을|무슨\s*(?:일|작업)|어떤\s*(?:일|작업))\S*\s*(?:했|하고|만들|시켰|부탁)"
                      r"|내가\s*(?:\S+\s*){0,3}(?:한|했던|시킨|부탁한|만든)\s*(?:일|작업|거|것)")
WEEK_ASK = re.compile(r"(?:이번\s*주|지난\s*주|금주|한\s*주|일주일|주간)\s*(?:에|간|동안)?\s*(?:내가\s*)?(?:한\s*(?:일|작업|거|것)|작업|정리|뭐\s*했)\S*\s*(?:정리|요약|모아|해\s*줘|했|보여|알려)?")
# 만들어 달라는 문서나 찾는 규정의 이름이면 장부가 아님
NOT_WORK = re.compile(r"규정|지침|회의|일정|보고서?|계약|견적|매뉴얼|절차|방법|어떻게|기준|메일|뉴스|소식|공지|매출|실적|담당|인수인계|정책|법|조항|사내|회사|팀|부서|직원|예산")
# [bong][2027-01-02] 인터넷에서 찾아 보고서로 만들어 달라는 말 (DA-051) => 밖에서 찾을 것(뉴스 · 소식 · 논문 · 시세)과 만들어 달라는 말이 함께 있고, 사내 문서 얘기가 아닐 때만
RESEARCH_WHAT = re.compile(r"뉴스|소식|기사|논문|동향|시황|증시|헤드라인|인터넷|웹에서|경기\s*결과")
RESEARCH_ORDER = re.compile(r"(?:보고|정리|요약|브리핑|조사|찾아|모아|알려|읽어|들려|만들|보내)\S*\s*(?:\S+\s*){0,3}(?:줘|주세요|줄래|달라|부탁|해)|(?:보고|정리|요약|브리핑|조사)\s*[.!]?$")
NOT_RESEARCH = re.compile(r"사내|우리\s*회사|붙인|첨부|색인|규정|지침|이\s*(?:문서|파일|기사|논문|글)|회의록|소식지|보도자료|공지문|메일")
IMAGE_MAKER = "create_image"                  # [bong][2027-01-01] 그림 만들기 도구 (DA-045)
READ_TOOLS = {"search_docs", "get_document", "read_document", "find_media"}
NAME_NOISE = re.compile(r"초안|작성|문서|보고서|확인|쓰기")            # 레시피 이름에 흔히 붙는 말 => 이것만 겹치면 같은 이름이 아님

# 말투 규칙 ([bong][2027-01-01] SAVE_WORDS 에 "그려 줘" 를 더함, DA-045)
ORDER_END = r"(?:줘|주세요|줄래|주라|달라|부탁\S*|바랍니다|바람|하자|해라)"
ORDER_WORDS = re.compile(ORDER_END + r"(?=$|[\s.,!?~])|작성(?:해|하기)?\s*[.!]?$|(?:템플릿|탬플릿|템플렛)(?:으로|에)\s*[.!]?$")          # [bong][2027-01-01] '경조사 규정을 ○○ 템플릿으로' (US14)
TELL_WORDS = re.compile(r"(?:알려|보여|가르쳐|설명해|말해|비교해|답해|계산해|찾아봐)\s*(?:줘|주세요|줄래|주라|달라)")      # 답을 달라는 말 => 일을 시키는 말이 아님
PASS_WORDS = re.compile(r"[다라냐자]고\s*(?:알려|말해)")                                           # '늦는다고 알려줘' 는 전하라는 말
SAVE_WORDS = re.compile(r"저장|파일로|한글로|워드로|파워포인트로|피피티로|[Pp][Pp][Tt]로|문서로|작성|(?:초안|기안)\s*(?:해|부탁)|(?:만들어|써|적어|채워|꾸며|그려)\s*(?:줘|주세요|달라|줄래|주라|줄\s*수)"
                        r"|(?:템플릿|탬플릿|템플렛|양식|서식)(?:으로|에|대로)")          # [bong][2027-01-01] '○○ 템플릿으로 해줘' (US14)
ASKING_HOW = re.compile(r"작성\s*(?:방법|법|요령|기준)|어떻게|어디(?:에|서)|언제|누가|(?:파일|문서|양식|서식|템플릿)\S*\s*(?:찾아(?!서)|어디)")          # [bong][2027-01-01] '템플릿은 알아서 찾아서 만들어줘' 는 시키는 말 (US14)
CHANGE_WORDS = ["요약", "번역"]                # 있는 글을 바꾸는 말 => 레시피에도 그 말이 적혀 있을 때만
CALLED_RECIPE = re.compile(r"\s*레시피\s*(?:로|를\s*(?:써|돌려|실행))")          # [bong][2027-01-01] 이름을 부르는 말 (US15)
NOT_FOR_RECIPE = re.compile(r"^\s*/|레시피")   # 명령, 레시피 자체에 관한 말


# 두 글이 이어서 겹치는 가장 긴 글자 수 -in : '비품신청쓰기', 'A4 용지 비품 신청해줘' -out: 4
def _same_run(name:str, text:str)->int:
    first, second = re.sub(r"\s", "", name).lower(), re.sub(r"\s", "", text).lower()
    for size in range(len(first), 0, -1):
        if any(first[start:start + size] in second for start in range(len(first) - size + 1)):
            return size
    return 0


#----------------------------------------------------------------------
# 부르는 말 하나가 질문에 들어 있는지 -out: 맞은 글자 수 (0 이면 없음)
# - 낱말('카톡')은 그대로, 시키는 말('연차 내줘')은 끝을 뗀 앞부분('연차내')이 있으면 맞음
# - 앞부분이 너무 짧으면('사 줘') 띄어쓰기 앞에서 시작하는 온전한 말일 때만 => '회사 줘' 같은 것에 걸리지 않게
#----------------------------------------------------------------------
def _example_size(example:str, text:str)->int:
    joined = re.sub(r"\s", "", text).lower()
    key = re.sub(r"\s", "", re.sub(ORDER_END + r"$", "", example)).lower()
    is_order = key != re.sub(r"\s", "", example).lower()
    if is_order and len(key) < 3:
        words = r"\s*".join(re.escape(letter) for letter in re.sub(r"\s", "", example))
        return len(key) if re.search(r"(?:^|\s)" + words, text, re.IGNORECASE) is not None else 0
    return len(key) if len(key) >= 2 and key in joined else 0


# 뜻을 견줄 글 => 낱말 하나는 뜻 점수가 흔들려 글자로만 봄
def _phrases(recipe:Recipe)->list[str]:
    return [example for example in recipe.examples if " " in example]


def _cosine(first:list, second:list)->float:
    size = math.sqrt(sum(value * value for value in first) * sum(value * value for value in second))
    return 0.0 if size == 0 else sum(one * other for one, other in zip(first, second)) / size


#----------------------------------------------------------------------
# [bong][2027-01-01] 오래 기다리지 않는 임베딩 (DA-044 US14) => 레시피 · 템플릿 찾기가 하나를 함께 씀
# - 정한 시간 안에 답이 없거나 붙지 못하면 PortError, 그 뒤 1분은 묻지 않고 바로 PortError
#----------------------------------------------------------------------
class QuickEmbedder:

    def __init__(self, embedder):
        self.embedder = embedder
        self.rest_until = 0.0

    async def embed(self, texts:list[str])->list[list[float]]:
        if time.monotonic() < self.rest_until:
            raise PortError("embed", "조금 전에 붙지 못해 잠시 쉼")
        try:
            return await asyncio.wait_for(self.embedder.embed(texts), timeout=EMBED_WAIT_SEC)
        except (PortError, TimeoutError):
            self.rest_until = time.monotonic() + EMBED_REST_SEC
            raise PortError("embed", "제때 답하지 않음") from None


class RecipeMatcher:

    # -in : embedder = 임베딩 (embed(글 목록) → 벡터 목록). None 이면 글자만 봄
    def __init__(self, config:dict, embedder=None):
        self.config = config
        self.embedder = embedder
        self.vectors:dict = {}                          # 레시피 글 → 벡터 (고치지 않은 레시피는 다시 셈하지 않음)

    #------------------------------------------------------------------
    # 뜻 점수 -out: {'휴가신청전자결제': (이름 · 설명 점수, 부르는 말 가운데 가장 높은 점수), …} (서버에 못 붙으면 {})
    #------------------------------------------------------------------
    async def _scores(self, recipes:list[Recipe], text:str)->dict[str, tuple]:
        if self.embedder is None or len(recipes) == 0:
            return {}
        titles = {recipe.name: f'{recipe.name}: {recipe.description}' for recipe in recipes}
        wanted = list(titles.values())
        for recipe in recipes:
            wanted += _phrases(recipe)
        missing = [one for one in dict.fromkeys(wanted) if one not in self.vectors]
        try:
            vectors = await self.embedder.embed([text] + missing)
        except PortError:
            return {}
        self.vectors.update(zip(missing, vectors[1:]))
        scores:dict = {}
        for recipe in recipes:
            examples = [_cosine(vectors[0], self.vectors[phrase]) for phrase in _phrases(recipe)]
            scores[recipe.name] = (_cosine(vectors[0], self.vectors[titles[recipe.name]]), max(examples, default=0.0))
        return scores

    #------------------------------------------------------------------
    # 비슷한 레시피 -in : text = 사용자가 적은 말 -out: list[Recipe] (잘 맞는 차례)
    #------------------------------------------------------------------
    async def find(self, text:str)->list[Recipe]:
        text = text.strip()[:MAX_QUESTION_CHARS]
        # [bong][2027-01-01] '숙박비확인 레시피로 해줘' => 이름을 부른 그 레시피만 (고르는 칸을 없앴으므로, US15)
        called = CALLED_RECIPE.search(text)
        if called is not None:
            return [recipe for recipe in list_recipes(self.config) if re.sub(r"\s", "", text[:called.start()]).endswith(re.sub(r"\s", "", recipe.name))][:1]
        if text == "" or NOT_FOR_RECIPE.search(text) is not None:
            return []
        recipes = list_recipes(self.config)
        update_index(config=self.config, recipes=recipes)
        is_order = ORDER_WORDS.search(text) is not None and (TELL_WORDS.search(text) is None or PASS_WORDS.search(text) is not None)
        is_saving = SAVE_WORDS.search(text) is not None and ASKING_HOW.search(text) is None

        # 1) 지금 물은 말투에 어울리는 레시피만 남기고, 글자로 맞은 크기를 잼
        sizes:dict = {}
        fitting:list = []
        savers:list = []
        researchers:list = []                           # [bong][2027-01-02] 조사 보고 레시피 (DA-051)
        workers:list = []                               # [bong][2027-01-02] 장부 레시피 (DA-052)
        for recipe in recipes:
            if is_mail_recipe(recipe):                  # [bong][2027-01-02] 메일을 묻는 말일 때만 · 켜져 있을 때만 (DA-050)
                asked = (REPLY_ASK if REPLY_TOOL in recipe.allowed_tools else MAIL_ASK).search(text)
                is_reply_ask = REPLY_ASK.search(text) is not None and REPLY_TOOL not in recipe.allowed_tools       # '답장 써줘' 는 답장 쪽으로만
                if recipe.error == "" and is_mail_ready(self.config) and asked is not None and not is_reply_ask and NOT_MAIL.search(text) is None:
                    fitting.append(recipe)
                    sizes[recipe.name] = len(asked[0])
                continue
            if is_work_recipe(recipe):                  # [bong][2027-01-02] 장부를 묻는 말일 때만 (DA-052)
                asked = WORK_ASK.search(text) or WEEK_ASK.search(text)
                if recipe.error == "" and is_work_ready(self.config) and asked is not None and NOT_WORK.search(text) is None:
                    fitting.append(recipe)
                    sizes[recipe.name] = 1 + max([_example_size(example=example, text=text) for example in recipe.examples], default=0) + 2 * ("정리" in recipe.name and "정리" in text)
                    workers.append(recipe.name)
                continue
            if recipe.is_research:                      # [bong][2027-01-02] 밖의 소식을 찾아 달라는 말일 때만 (DA-051)
                is_asked = RESEARCH_WHAT.search(text) is not None and RESEARCH_ORDER.search(text) is not None and NOT_RESEARCH.search(text) is None
                if recipe.error == "" and is_research_ready(self.config) and is_asked:
                    fitting.append(recipe)
                    sizes[recipe.name] = 1 + max([_example_size(example=example, text=text) for example in recipe.examples], default=0)
                    researchers.append(recipe.name)
                continue
            is_outside = recipe.is_web_form or recipe.is_app_recipe
            is_reader = not is_outside and all(tool in READ_TOOLS for tool in recipe.allowed_tools)
            is_saver = not is_outside and not is_reader
            own_words = " ".join([recipe.name, recipe.description] + recipe.examples)
            is_other_change = any(word in text and word not in own_words for word in CHANGE_WORDS)
            if AUDIO_MAKER in recipe.allowed_tools and "audio" not in self.config["tools"]["enabled"]:
                continue                                # [bong][2027-01-02] 음성 도구를 끈 곳에서는 권하지 않음 (DA-049)
            is_audio = AUDIO_MAKER in recipe.allowed_tools
            if is_audio and (AUDIO_WORDS.search(text) is None or AUDIO_SOURCE.search(text) is not None):
                continue
            if IMAGE_MAKER in recipe.allowed_tools and "image" not in self.config["tools"]["enabled"]:
                continue                                # [bong][2027-01-01] 그림 도구를 끈 곳에서는 권하지 않음 => 눌러도 거절만 됨 (DA-045)
            if IMAGE_MAKER in recipe.allowed_tools and PICTURE_WORDS.search(NO_PICTURE.sub(" ", PICTURE_TEMPLATE.sub(" ", text))) is None:
                continue                                # [bong][2027-01-01] "발표자료 만들어줘" 만으로 그림발표자료를 함께 권하지 않음 (DA-045)
            if recipe.error != "" or is_other_change or (not is_reader and not is_order) or (is_saver and not is_saving and not is_audio):          # [bong][2027-01-02] '읽어 줘' 도 음성을 만들어 달라는 말 (DA-049)
                continue
            name_size = _same_run(name=NAME_NOISE.sub(" ", recipe.name), text=text)
            size = max([name_size if name_size >= MIN_SAME_CHARS else 0] + [_example_size(example=example, text=text) for example in recipe.examples])
            if is_reader and size == 0:
                continue
            fitting.append(recipe)
            sizes[recipe.name] = size
            if is_saver:
                savers.append(recipe.name)

        # 2) 글자로 맞은 것 + 뜻 점수가 높은 것. 문서를 쓰는 레시피는 가장 길게 맞은 것만 (출장보고서초안 > 문서초안작성)
        scores = await self._scores(recipes=fitting, text=text)
        longest = max([sizes[name] for name in savers], default=0)
        found:list = []
        if len(workers) > 0:                            # [bong][2027-01-02] 장부를 묻는 말이면 가장 잘 맞는 장부 레시피 하나만 (DA-052)
            best = max(workers, key=lambda name: sizes[name])
            return [recipe for recipe in fitting if recipe.name == best]
        if len(researchers) > 0:                        # [bong][2027-01-02] 가장 잘 맞는 조사 보고 하나만. 같으면 주제를 적지 않은 쪽 (DA-051)
            topics = {recipe.name: len(recipe.research["topics"]) for recipe in fitting if recipe.is_research}
            best = max(researchers, key=lambda name: (sizes[name], -topics[name]))
            return [recipe for recipe in fitting if recipe.name == best]
        for recipe in fitting:
            title_score, example_score = scores.get(recipe.name, (0.0, 0.0))
            is_close = title_score >= MIN_SCORE or example_score >= MIN_EXAMPLE_SCORE
            if (sizes[recipe.name] == 0 and not is_close) or (recipe.name in savers and sizes[recipe.name] < longest):
                continue
            found.append((sizes[recipe.name] == 0, -max(title_score, example_score), recipe.name, recipe))
        found.sort(key=lambda row: row[:3])
        if len(found) > 0 and not found[0][0]:              # 글자로 맞은 것이 있으면 뜻만 비슷한 것은 묻지 않음
            found = [row for row in found if not row[0]]
        return [row[3] for row in found[:MAX_FOUND]]
