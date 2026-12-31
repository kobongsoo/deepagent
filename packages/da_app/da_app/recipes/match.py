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
import math
import re

from da_core import PortError

from .index_file import update_index
from .store import Recipe, list_recipes

__all__ = ["RecipeMatcher"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_FOUND = 3
MAX_QUESTION_CHARS = 1000
MIN_SCORE = 0.42                              # 이름 · 설명과의 뜻 점수 문턱 (질문 63개로 정함)
MIN_EXAMPLE_SCORE = 0.6                       # 부르는 말과의 뜻 점수 문턱
MIN_SAME_CHARS = 3                            # 레시피 이름과 이어서 겹치는 글자 수
READ_TOOLS = {"search_docs", "get_document", "read_document", "find_media"}
NAME_NOISE = re.compile(r"초안|작성|문서|보고서|확인|쓰기")            # 레시피 이름에 흔히 붙는 말 => 이것만 겹치면 같은 이름이 아님

# 말투 규칙
ORDER_END = r"(?:줘|주세요|줄래|주라|달라|부탁\S*|바랍니다|바람|하자|해라)"
ORDER_WORDS = re.compile(ORDER_END + r"(?=$|[\s.,!?~])|작성(?:해|하기)?\s*[.!]?$")
TELL_WORDS = re.compile(r"(?:알려|보여|가르쳐|설명해|말해|비교해|답해|계산해|찾아봐)\s*(?:줘|주세요|줄래|주라|달라)")      # 답을 달라는 말 => 일을 시키는 말이 아님
PASS_WORDS = re.compile(r"[다라냐자]고\s*(?:알려|말해)")                                           # '늦는다고 알려줘' 는 전하라는 말
SAVE_WORDS = re.compile(r"저장|파일로|한글로|워드로|파워포인트로|피피티로|[Pp][Pp][Tt]로|문서로|작성|(?:초안|기안)\s*(?:해|부탁)|(?:만들어|써|적어|채워|꾸며)\s*(?:줘|주세요|달라|줄래|주라|줄\s*수)")
ASKING_HOW = re.compile(r"작성\s*(?:방법|법|요령|기준)|어떻게|어디(?:에|서)|언제|누가|(?:파일|문서|양식|서식|템플릿)\S*\s*(?:찾아|어디)")
CHANGE_WORDS = ["요약", "번역"]                # 있는 글을 바꾸는 말 => 레시피에도 그 말이 적혀 있을 때만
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
        for recipe in recipes:
            is_outside = recipe.is_web_form or recipe.is_app_recipe
            is_reader = not is_outside and all(tool in READ_TOOLS for tool in recipe.allowed_tools)
            is_saver = not is_outside and not is_reader
            own_words = " ".join([recipe.name, recipe.description] + recipe.examples)
            is_other_change = any(word in text and word not in own_words for word in CHANGE_WORDS)
            if recipe.error != "" or is_other_change or (not is_reader and not is_order) or (is_saver and not is_saving):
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
