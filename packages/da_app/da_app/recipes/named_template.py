#----------------------------------------------------------------------
# 말로 부른 템플릿 찾기 · 추천하기 (DA-044 US14 · US16) — '… 초안 작성해줘. 노보엠시스 템플릿으로'
# - '템플릿 · 양식 · 서식' 앞뒤의 낱말에서 이름을 꺼내, 파일 이름 · 목록(index.md)의 부르는 말과 견줌
# - 말로 입력하면 이름이 틀리게 적힘 ('노브 MCC') => 영어 글자를 소리로 바꾸고 낱자로 풀어 비슷한 정도를 봄
# - 하나로 정해지면 묻지 않고 쓰고, 여럿이 비슷하거나 못 찾으면 화면이 고르게 함
# - 이름 대신 '어울리는 템플릿으로' · '템플릿 추천해줘' 라고 하면 목록의 설명 · 어울리는 문서를 보고 고름
#
# 호출 예시
# finder = TemplateFinder(config=config, embedder=embedder)
# found = await finder.find('경조사 규정 발표자료 만들어줘. 노브 MCC 템플릿으로')
# found.said, found.is_sure, found.rows[0]['name']          # '노브 MCC', True, '노보엠시스템플릿.pptx'
# rows = await finder.recommend('신입 교육 발표자료에 쓸 템플릿 추천해줘')
#----------------------------------------------------------------------
import asyncio
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from da_core import PortError
from da_core.pathutil import nfc

from .maker.form_maker import FORM_SOURCES
from .maker.template import list_templates
from .run_template import DESIGN_EXTENSION, GENERIC_WORDS, MAX_DESIGNS, MAX_TEXT_CHARS, OLD_EXTENSIONS, SLIDE_WORDS, TEMPLATE_FILE_EXTENSIONS, WANTS_SLIDES, _form_files, _is_later_format
from .store import recipe_settings
from .template_index import TemplateNote, read_template_index, update_template_index

__all__ = ["NamedTemplate", "TemplateFinder", "is_asking_template"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MIN_SAME = 0.74                               # 소리가 이만큼 비슷하면 같은 이름으로 봄 ('노브 MCC' ↔ 노보엠시스 0.82)
MIN_GAP = 0.04                                # 1등이 2등보다 이만큼 앞서야 묻지 않고 씀
MIN_FUZZY_LETTERS = 3                         # 이보다 짧은 이름은 소리로 견주지 않음 => 우연히 비슷해짐
MIN_FIT = 0.45                                # 추천 점수가 이보다 낮으면 알아서 쓰지 않고 고르게 함
WORD_SCORE = 0.3                              # 뜻 점수를 못 셀 때 : 적은 말의 낱말이 목록의 글에 모두 있으면 이만큼
FIT_BONUS = 0.25                              # 목록의 '어울리는 문서' 가 적은 말에 그대로 있을 때
MAX_NAME_WORDS = 4
MIN_DESIGNS = 3
FILE_WORD = r"(?:[템탬]\s?플\s?[릿렛릳]|템플리트)"                 # 받아쓰기 · 흔한 오타까지
FORM_WORD = re.compile(FILE_WORD + r"|양식|서식", re.IGNORECASE)
IS_FILE_WORD = re.compile(FILE_WORD)
AFTER_WORD = re.compile(r"^\s*(?:파일)?\s*(?:은|는|:|：|=)\s*([^.,!?\n]+)")           # '템플릿은 노보엠시스로 해줘'
SENTENCE_END = re.compile(r"[.!?,\n](?=\s|$)|\n|[:：]")
WORD_TAIL = re.compile(r"(?:으로|로|을|를|의|이라는|라는|이란|란|에|에다)$")
FORMAT_NAMES = re.compile(r"^(?:한글|워드|hwpx?|docx?|파워포인트|피피티|pptx?)$", re.IGNORECASE)           # '거래명세서 한글 양식' => 건너뜀
# 이름이 아닌 말 => 여기서 이름이 끝남
NOT_NAME = re.compile(r"^(?:이|그|저|이런|그런|우리|저희|회사|사내|기존|기본|표준|같은|새|다른|아무|알아서|자동|자동으로|그냥|골라서|찾아서|찾아|추천|추천한|"
                      r"첨부\S*|붙인|올린|등록된|초안|발표|발표자료|멋진|예쁜|좋은|밝은|어두운|쓸|알맞은|적절한|적당한|비슷한|맞는|\S+(?:는|스러운|다운|로운)|\S{2,}한)$")
HAS_TAIL = re.compile(r"(?:으로|로|을|를|에|에서|의|해줘|해서|하고|만들어|작성|줘|써)$|^(?:관련|해당|파일|문서|자료)$")           # 못 찾았다고 알릴 이름은 아님
WANTS_AUTO = re.compile(r"(?:알아서|어울리는|알맞은|적당한|적절한|맞는|좋은|추천\S*|아무)\s*(?:\S+\s+)?" + FILE_WORD + "|" + FILE_WORD + r"\S*\s*(?:알아서|골라서|찾아서|추천\S*\s*(?:해서|받아서)|자동)")
ASKS_TEMPLATE = re.compile(r"(?:템플릿|탬플릿|템플렛|양식|서식)\S*\s*(?:좀\s*|하나\s*|목록\s*)*(?:추천\S*\s*(?:해\s*)?(?:줘|주세요|줄래|부탁)|뭐가?\s*(?:있|좋)|무엇이\s*있|어떤\s*(?:게|것)|골라\s*(?:줘|주세요)|목록|보여\s*(?:줘|주세요))"
                           r"|(?:어떤|무슨|어느)\s*(?:템플릿|탬플릿|템플렛|양식|서식)\S*\s*(?:\S+\s+){0,2}\S*(?:좋|있|어울|추천|맞)|추천\S*\s*(?:템플릿|탬플릿|템플렛|양식|서식)\s*\??$|(?:템플릿|탬플릿|템플렛|양식|서식)\s*추천\s*[.?]?$")
ASK_NOISE = re.compile(FILE_WORD + r"\S*|양식\S*|서식\S*|추천\S*|알아서|골라서|찾아서|어울리는|알맞은|맞는|어떤|무슨|좋을까\S*|(?:만들어|작성해|해|써)\s*(?:줘|주세요)")
LETTER_SOUNDS = dict(zip("abcdefghijklmnopqrstuvwxyz", "에이 비 씨 디 이 에프 지 에이치 아이 제이 케이 엘 엠 엔 오 피 큐 알 에스 티 유 브이 더블유 엑스 와이 제트".split()))
# 소리가 거의 같은 낱자는 하나로 (ㅆ → ㅅ, ㅐ → ㅔ)
SAME_SOUNDS = str.maketrans({"ᄁ": "ᄀ", "ᄄ": "ᄃ", "ᄈ": "ᄇ", "ᄊ": "ᄉ", "ᄍ": "ᄌ", "ᅢ": "ᅦ", "ᅤ": "ᅨ"})


@dataclass
class NamedTemplate:
    said: str = ""                            # 부른 이름 ('' 이면 이름을 부르지 않음)
    is_sure: bool = False                     # True 면 rows[0] 을 묻지 않고 씀
    rows: list = field(default_factory=list)  # find_templates 와 같은 모양
    is_missing: bool = False                  # True 면 부른 이름을 찾지 못해 어울리는 것을 대신 담음


# 견줄 글자만 남김 '발표서식_일러스트_01.pptx' → '발표일러스트1' ('일러스트 1번' 과 맞게 숫자의 0 과 '번' 을 뗌)
def _plain(name:str)->str:
    stem = nfc(name).lower()
    stem = re.sub(r"\.(?:pptx|docx|hwpx|hwp|doc|pdf)$", "", stem)
    stem = FORM_WORD.sub(" ", stem)
    stem = re.sub(r"0*(\d+)\s*번?", r"\1", stem)
    return re.sub(r"보고서$", "보고", re.sub(r"[^0-9a-z가-힣]", "", stem))          # '업무보고 양식' ↔ 업무보고서.docx


# 소리의 낱자로 풀기 'mcc' → '엠씨씨' → 'ㅇㅔㅁㅅㅣㅅㅣ'
def _sounds(plain:str)->str:
    spoken = "".join(LETTER_SOUNDS.get(letter, letter) for letter in plain)
    return unicodedata.normalize("NFD", spoken).translate(SAME_SOUNDS)


#----------------------------------------------------------------------
# 부른 이름과 파일 이름이 얼마나 같은지 -in : said = '노브mcc', title = '노보엠시스' (둘 다 _plain 을 거친 것) -out: 0 ~ 1
#----------------------------------------------------------------------
def _closeness(said:str, title:str)->float:
    if said == "" or title == "":
        return 0.0
    if said == title:
        return 1.0
    if len(said) >= 2 and said in title:                 # '일러스트' ↔ 발표서식_일러스트_01. 앞에서부터 맞으면 조금 더
        return 0.8 + 0.1 * len(said) / len(title) + (0.05 if title.startswith(said) else 0.0)
    if min(len(said), len(title)) < MIN_FUZZY_LETTERS:
        return 0.0
    # 영어 이름은 적힌 글자대로도 견줌 ('novomsys' 를 소리로 바꾸면 길어지기만 함)
    return max(SequenceMatcher(None, _sounds(said), _sounds(title), autojunk=False).ratio(), SequenceMatcher(None, said, title, autojunk=False).ratio())


# 이름으로는 아무것도 가리키지 못하는 말인지 ('보고서 양식으로')
def _is_common(plain:str)->bool:
    return GENERIC_WORDS.sub("", plain) == ""


#----------------------------------------------------------------------
# 적은 말에서 부른 이름 후보들 -out: [(이름, 못 찾으면 알릴지), …]
# - '규정으로 초안을 노보엠시스 템플릿으로' → '노보엠시스', '초안을 노보엠시스', … => 가장 잘 맞는 것을 고름
# - '템플릿' 이라고 한 것만 못 찾았다고 알림 => '안내문 양식으로 써줘' 는 파일을 가리킨 말이 아님
#----------------------------------------------------------------------
def _said_names(text:str)->list[tuple]:
    names:list = []
    for found in FORM_WORD.finditer(text):
        is_file_word = IS_FILE_WORD.match(found.group()) is not None
        before = SENTENCE_END.split(text[:found.start()])[-1].split()
        taken:list = []
        for word in reversed(before[-MAX_NAME_WORDS:]):
            word = word.strip("'\"“”‘’()[]<>「」")
            if FORMAT_NAMES.match(word) is not None:
                continue
            if NOT_NAME.match(word) is not None or word == "":
                break
            taken.insert(0, word)
            names.append((" ".join(taken), is_file_word and HAS_TAIL.search(taken[-1]) is None))
        after = AFTER_WORD.match(text[found.end():])
        words = after.group(1).split() if after is not None and is_file_word else []
        for count in range(1, min(len(words), MAX_NAME_WORDS) + 1):
            if NOT_NAME.match(words[count - 1]) is not None:
                break
            name = WORD_TAIL.sub("", " ".join(words[:count]).strip("'\"“”‘’"))
            names.append((name, count == 1 and name != words[0]))
    return names


# 템플릿을 추천해 달라거나 무엇이 있는지 묻는 말인지 ('만들어줘' 가 함께 있으면 만드는 말로 봄)
def is_asking_template(text:str)->bool:
    is_making = re.search(r"(?:만들어|작성해?|써|정리해)\s*(?:줘|주세요)", text) is not None
    return ASKS_TEMPLATE.search(text) is not None and not is_making


@dataclass
class _Item:
    row: dict                                 # find_templates 와 같은 모양 + about(설명)
    extension: str                            # '.pptx' (등록 템플릿은 '')
    note: TemplateNote                        # 목록에 적힌 것


class TemplateFinder:

    # -in : embedder = 임베딩 (embed(글 목록) → 벡터 목록). None 이거나 붙지 못하면 글자만 봄
    def __init__(self, config:dict, embedder=None):
        self.config = config
        self.embedder = embedder
        self.vectors:dict = {}                          # 목록의 글 → 벡터 (고치지 않은 줄은 다시 셈하지 않음)

    #------------------------------------------------------------------
    # 후보 모으기 : 등록 템플릿 · 양식 폴더 => 목록 파일도 이때 맞춤
    # -option : is_slides_only = 파워포인트 양식만 (파워포인트를 달라고 했을 때)
    #------------------------------------------------------------------
    def _items(self, is_slides_only:bool)->list[_Item]:
        items:list = []
        for template in list_templates(self.config):
            if not is_slides_only:
                row = {"id": template["id"], "name": template["name"], "place": "등록된 템플릿", "keeps_form": template["kind"] == "form", "about": ""}
                items.append(_Item(row=row, extension="", note=TemplateNote()))
        # [bong][2027-01-01] 템플릿은 pptx · hwpx · docx 만 (DA-010 FR-036). 다른 형식은 목록의 줄을 지키는 데만 씀
        all_files = _form_files(self.config, extensions=TEMPLATE_FILE_EXTENSIONS + OLD_EXTENSIONS)
        files:dict = {}                                 # 템플릿으로 쓸 수 있는 파일
        other_paths:list = []                           # 쓸 수 없는 파일 (.pdf 등)
        for form_id, path in all_files.items():
            if os.path.splitext(path)[1].lower() in TEMPLATE_FILE_EXTENSIONS:
                files[form_id] = path
            else:
                other_paths.append(path)
        notes:dict = {}
        for folder in recipe_settings(self.config)["form_dirs"]:
            inside = [path for path in files.values() if os.path.commonpath([folder, path]) == os.path.normpath(folder)] if os.path.isdir(folder) else []
            if os.path.isdir(folder):
                others = [path for path in other_paths if os.path.commonpath([folder, path]) == os.path.normpath(folder)]          # 이 폴더 안의 것만
                update_template_index(folder=folder, file_names=inside, other_names=others)
            found = read_template_index(folder)
            for path in inside:
                notes.setdefault(path, found.get(" ".join(os.path.splitext(nfc(os.path.basename(path)))[0].split()), TemplateNote()))
        for form_id, path in files.items():
            name = nfc(os.path.basename(path))
            extension = os.path.splitext(name)[1].lower()
            if is_slides_only and extension != DESIGN_EXTENSION:
                continue
            note = notes.get(path, TemplateNote())
            row = {"id": form_id, "name": name, "place": "양식 폴더", "keeps_form": extension in FORM_SOURCES + [DESIGN_EXTENSION], "about": note.about}
            if extension == DESIGN_EXTENSION:
                row["is_design"] = True
            items.append(_Item(row=row, extension=extension, note=note))
        return items

    #------------------------------------------------------------------
    # 말로 부른 템플릿 (이름으로만) -out: NamedTemplate — 부르지 않았으면 said=''
    #------------------------------------------------------------------
    def _named(self, text:str)->NamedTemplate:
        names = _said_names(text)
        joined = re.sub(r"\s", "", text).lower()
        scored:list = []
        for item in self._items(is_slides_only=WANTS_SLIDES.search(text) is not None) if FORM_WORD.search(text) is not None else []:
            best_score, best_name = 0.0, ""
            titles = [_plain(item.row["name"])] + [_plain(name) for name in item.note.names]
            for name, _ in names:
                plain = _plain(name)
                score = max(_closeness(said=plain, title=title) for title in titles)
                if _is_common(plain) and score < 1.0:        # '보고서 양식' 이 결과보고서 · 실적보고서에 다 걸리지 않게
                    continue
                if score > best_score:
                    best_score, best_name = score, name
            for name in item.note.names:                     # '회사 템플릿' 처럼 양식이라는 말까지 적은 것은 그대로 있을 때
                if FORM_WORD.search(name) is not None and re.sub(r"\s", "", nfc(name)).lower() in joined:
                    best_score, best_name = 1.0, name
            is_later = _is_later_format(said=text, extension=item.extension)
            scored.append((-best_score, is_later, item.row["name"], best_name, item.row))
        scored.sort(key=lambda one: one[:3])
        best = -scored[0][0] if len(scored) > 0 else 0.0
        if best < MIN_SAME:
            said = [name for name, is_told in names if is_told and not _is_common(_plain(name))]
            return NamedTemplate(said=said[0] if len(said) > 0 and len(scored) > 0 else "")
        # 비슷한 것이 또 있으면 고르게. 이름이 같고 형식만 다른 것(.docx · .hwpx)은 말한 형식을 앞에 두고 하나로 봄
        near = [one for one in scored if best + one[0] < MIN_GAP]
        is_sure = len({_plain(one[2]) for one in near}) == 1
        return NamedTemplate(said=near[0][3], is_sure=is_sure, rows=[one[4] for one in near[:MAX_DESIGNS]])

    # 낱말 점수 => 임베딩 서버에 못 붙을 때
    def _word_scores(self, text:str, texts:list[str])->list[float]:
        words = [word for word in re.findall(r"[0-9A-Za-z가-힣]{2,}", text.lower()) if GENERIC_WORDS.sub("", word) != ""]
        return [WORD_SCORE * sum(word in one.lower() for word in words) / max(1, len(words)) for one in texts]

    # 뜻 점수 -out: [0.61, …] (서버에 못 붙으면 낱말로)
    async def _meanings(self, text:str, items:list[_Item])->list[float]:
        texts = [f'{os.path.splitext(item.row["name"])[0]}: {item.note.about} {", ".join(item.note.fits)}' for item in items]
        missing = [one for one in dict.fromkeys(texts) if one not in self.vectors]
        if self.embedder is None or len(items) == 0:
            return self._word_scores(text=text, texts=texts)
        try:
            vectors = await self.embedder.embed([text] + missing)
        except PortError:
            return self._word_scores(text=text, texts=texts)
        self.vectors.update(zip(missing, vectors[1:]))

        def cosine(other:list)->float:
            size = math.sqrt(sum(value * value for value in vectors[0]) * sum(value * value for value in other))
            return 0.0 if size == 0 else sum(one * two for one, two in zip(vectors[0], other)) / size
        return [cosine(self.vectors[one]) for one in texts]

    #------------------------------------------------------------------
    # 목록을 보고 어울리는 템플릿 고르기 -in : text = 만들 문서를 적은 말
    # -out: [{…, 'about': 설명, 'score': 0.71}, …] (어울리는 차례, 이름이 같고 형식만 다르면 하나로)
    #------------------------------------------------------------------
    async def recommend(self, text:str)->list[dict]:
        text = nfc(text[:MAX_TEXT_CHARS])
        items = await asyncio.to_thread(self._items, SLIDE_WORDS.search(text) is not None)
        subject = " ".join(ASK_NOISE.sub(" ", text).split()) or text
        joined = re.sub(r"\s", "", subject).lower()
        meanings = await self._meanings(text=subject, items=items)
        scored:list = []
        for item, meaning in zip(items, meanings):
            words = item.note.fits + [os.path.splitext(item.row["name"])[0]]
            is_fit = any(len(word) >= 2 and re.sub(r"\s", "", word).lower() in joined for word in words)
            scored.append((-(meaning + (FIT_BONUS if is_fit else 0.0)), _is_later_format(said=text, extension=item.extension), item.row["name"], item.row, is_fit))
        scored.sort(key=lambda one: one[:3])
        if len(scored) > 0 and scored[0][0] == 0.0:          # 주제 없이 '어떤 템플릿이 있어?' => 디자인 양식부터
            scored.sort(key=lambda one: not one[3].get("is_design", False))
        elif len(scored) > 0:                                # 어울리는 점이 하나도 없는 것은 뺌. 디자인 양식은 주제가 달라도 되므로 셋까지는 보임
            fitting_count = sum(one[0] < 0.0 for one in scored)
            scored = scored[:max(fitting_count, MIN_DESIGNS if scored[0][3].get("is_design", False) else 0)]
            scored = [one for index, one in enumerate(scored) if index < fitting_count or one[3].get("is_design", False)]
        rows:list = []
        seen = set()
        for score, _, name, row, is_fit in scored:
            if _plain(name) not in seen and len(rows) < MAX_DESIGNS:
                rows.append({**row, "score": round(-score, 3), "is_fit": is_fit})
                seen.add(_plain(name))
        return rows

    #------------------------------------------------------------------
    # 만들 때 쓸 템플릿 -in : text = 사용자가 적은 말
    # -out: NamedTemplate — 이름도 부르지 않고 알아서 골라 달라고도 안 했으면 said='' (예전처럼 비슷한 양식을 찾음)
    #------------------------------------------------------------------
    async def find(self, text:str)->NamedTemplate:
        text = nfc(text[:MAX_TEXT_CHARS])
        found = await asyncio.to_thread(self._named, text)
        if len(found.rows) > 0:
            return found
        is_auto = WANTS_AUTO.search(text) is not None
        if found.said == "" and not is_auto:
            return found
        rows = await self.recommend(text)
        if is_auto:
            return NamedTemplate(said="어울리는 템플릿", is_sure=len(rows) > 0 and (rows[0]["is_fit"] or rows[0]["score"] >= MIN_FIT), rows=rows)
        return NamedTemplate(said=found.said, rows=rows, is_missing=True)
