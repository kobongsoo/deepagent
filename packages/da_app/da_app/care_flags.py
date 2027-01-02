#----------------------------------------------------------------------
# 챙김이 켜져 있는지 (DA-050) — 다른 모듈을 부르지 않는 작은 파일 => 레시피와 챙김 설정이 서로 불러 막히지 않게
#----------------------------------------------------------------------
__all__ = ["is_mail_ready", "is_practice", "is_research_ready", "is_work_ready"]


# 연습 화면인지
def is_practice(config:dict)->bool:
    return config.get("mail", {}).get("source") == "practice"


# 메일 도구를 쓸 수 있게 켜져 있는지 (레시피가 물어봄)
def is_mail_ready(config:dict)->bool:
    return config.get("care", {}).get("enabled") is True and config.get("mail", {}).get("enabled") is True


# 작업 장부를 물을 수 있게 켜져 있는지 (DA-052) => 허락까지 받았는지는 장부 파일이 앎
def is_work_ready(config:dict)->bool:
    return config.get("worklog", {}).get("enabled") is True


# 인터넷에서 찾아 보고서를 만들 수 있게 켜져 있는지 (DA-051)
def is_research_ready(config:dict)->bool:
    return config.get("research", {}).get("enabled") is True
