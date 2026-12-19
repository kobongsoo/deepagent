#----------------------------------------------------------------------
# 글 검사 — 화면을 속일 수 있는 글자 찾기
# - 승인 화면에 글을 그대로 보여 주면, 화면을 지우거나 글 순서를 뒤집는 글자로 내용을 숨길 수 있다
#----------------------------------------------------------------------
import unicodedata

__all__ = ["is_hidden_character", "remove_hidden_characters"]

# 글의 보이는 순서를 바꾸는 글자 + 줄바꿈처럼 보이는 특수 글자
REORDERING = set("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u2028\u2029")


#----------------------------------------------------------------------
# 화면을 속일 수 있는 글자인지 (줄바꿈 · 탭은 괜찮음)
# -in : character = '\x1b'  → -out: True
#----------------------------------------------------------------------
def is_hidden_character(character:str)->bool:
    if character in ["\n", "\t"]:
        return False
    is_control = unicodedata.category(character) == "Cc"
    return is_control or character in REORDERING


# 속일 수 있는 글자를 뺀 글
def remove_hidden_characters(text:str)->str:
    kept:list = []
    for character in text:
        if not is_hidden_character(character):
            kept.append(character)
    return "".join(kept)
