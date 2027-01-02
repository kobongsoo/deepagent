#----------------------------------------------------------------------
# '회사 메일 주소' 설정 읽기 (DA-050 FR-034) — 적은 것이 곧 볼 메일의 범위
# - me@company.co.kr = 그 주소로 온 것, @company.co.kr (= *@company.co.kr) = 그 도메인의 누구에게 온 것이든 (참조 · 단체 주소 포함)
# - *.* = 모두. 비워 두면 범위를 정하지 않음 (검색말 그대로)
#--------------------------------------------------------------------------------
# 호출 예시
# rule = CompanyRule(['@company.example'])
# rule.has('all@company.example')      # True
#--------------------------------------------------------------------------------
import re

__all__ = ["CompanyRule", "is_company_entry"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
EVERYTHING = {"*.*", "*", "*@*"}
DOMAIN = r"[a-z0-9-]+(?:\.[a-z0-9-]+)+"
DOMAIN_PATTERN = re.compile(rf"\*?@({DOMAIN})")
ADDRESS_PATTERN = re.compile(rf"[a-z0-9._%+-]+@{DOMAIN}")      # 검색말에 그대로 들어가므로 빈칸 · 괄호가 든 글은 받지 않음


# 설정에 적을 수 있는 모양인지 -in : text = '@company.co.kr'
def is_company_entry(text:str)->bool:
    entry = text.strip().lower()
    return entry in EVERYTHING or DOMAIN_PATTERN.fullmatch(entry) is not None or ADDRESS_PATTERN.fullmatch(entry) is not None


class CompanyRule:

    # -in : entries = ['me@company.example', '@company.example', '*.*'] (모양이 틀린 것은 버림)
    def __init__(self, entries:list[str]):
        self.is_everything = False                  # *.* 를 적었는지
        self.addresses:set = set()
        self.domains:set = set()
        for text in entries:
            entry = text.strip().lower()
            domain = DOMAIN_PATTERN.fullmatch(entry)
            if entry in EVERYTHING:
                self.is_everything = True
            elif domain is not None:
                self.domains.add(domain[1])
            elif ADDRESS_PATTERN.fullmatch(entry) is not None:
                self.addresses.add(entry)

    # 볼 메일을 회사 메일로 좁히는지 (*.* 가 있으면 좁히지 않음)
    def is_limited(self)->bool:
        return not self.is_everything and len(self.addresses) + len(self.domains) > 0

    # 회사 주소인지 => *.* 만 적었으면 어느 것이 회사 것인지 모르므로 아님
    def has(self, address:str)->bool:
        address = address.strip().lower()
        return address in self.addresses or self.has_domain(address)

    # 적어 둔 도메인의 주소인지 (같은 회사 사람)
    def has_domain(self, address:str)->bool:
        return address.strip().lower().rpartition("@")[2] in self.domains

    #------------------------------------------------------------------
    # Gmail 검색말 -in : query = 설정의 검색말
    # -out: 범위를 정했으면 받은편지함 · 광고함 조건을 빼고 그 범위로 바꿈. 사용자가 더 적은 조건(subject: 등)은 남김
    #------------------------------------------------------------------
    def search_words(self, query:str)->str:
        if not self.is_everything and not self.is_limited():
            return query
        words = [word for word in query.split() if word not in ["in:inbox", "-category:promotions", "-category:social"]]
        words += ["-in:sent", "-in:drafts"]
        if self.is_limited():
            places = sorted(self.addresses) + sorted(self.domains)
            words.append("{" + " ".join(f'to:{place}' for place in places) + "}")      # Gmail 의 to: 는 참조도 함께 찾음. { } = 이 가운데 하나
        return " ".join(words)
