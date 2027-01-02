#----------------------------------------------------------------------
# 글 나누기와 묶기 (DA-053)
# - 짧은 문서는 여러 건을 한 번에, 긴 문서는 나눠서 읽힌다
# - 나눈 자리에 걸친 문장을 놓치지 않게 앞 조각의 끝을 조금 겹친다
#----------------------------------------------------------------------
from .survey import Piece, SurveyDoc

__all__ = ["OVERLAP_CHARS", "Packer", "split_text"]

OVERLAP_CHARS = 300


#----------------------------------------------------------------------
# 글 하나를 max_chars 이하로 나누기 => 되도록 줄 끝에서, 줄이 아주 길면 글자 수로
# -out: pieces:list[str] (짧으면 그대로 하나)
#----------------------------------------------------------------------
def split_text(text:str, max_chars:int)->list[str]:
    assert max_chars > OVERLAP_CHARS * 2, f'max_chars is wrong'
    pieces:list = []
    start = 0
    while len(text) - start > max_chars:
        end = start + max_chars
        line_end = text.rfind("\n", start + max_chars // 2, end)        # 너무 짧은 조각이 생기지 않게 뒤쪽 절반에서만 찾음
        if line_end > 0:
            end = line_end
        pieces.append(text[start:end])
        start = end - OVERLAP_CHARS
    pieces.append(text[start:])
    return pieces


#######################################################################################################
# 조각을 모아 묶음으로
#######################################################################################################
class Packer:

    def __init__(self, max_chars:int):
        self.max_chars = max_chars
        self.waiting:list[Piece] = []
        self.size = 0

    #------------------------------------------------------------------
    # 문서 하나 넣기 -out: batches:list[list[Piece]] = 다 찬 묶음들
    #------------------------------------------------------------------
    def add(self, doc:SurveyDoc)->list[list[Piece]]:
        batches:list = []
        texts = split_text(text=doc.text, max_chars=self.max_chars)
        doc.piece_count = len(texts)
        for text in texts:
            if self.size + len(text) > self.max_chars:
                batches += self.rest()
            self.waiting.append(Piece(doc=doc, text=text))
            self.size += len(text)
        return batches

    # 남은 것 꺼내기 -out: [[…]] 또는 []
    def rest(self)->list[list[Piece]]:
        batch = self.waiting
        self.waiting, self.size = [], 0
        return [batch] if len(batch) > 0 else []
