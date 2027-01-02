#----------------------------------------------------------------------
# 모델 동시 호출 자리 + 지금 쓰는 수 (DA-053 FR-018)
# - asyncio.Semaphore 와 똑같이 쓴다. 쓰는 수를 셀 수 있어, 문서 훑기가 다른 질문에 차례를 양보한다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# slots = ModelSlots(2)
# async with slots: ...
# slots.in_use()                # 1 = 누가 모델을 쓰거나 기다리는 중
#--------------------------------------------------------------------------------
import asyncio

__all__ = ["ModelSlots"]


class ModelSlots(asyncio.Semaphore):

    def __init__(self, value:int=1):
        super().__init__(value)
        self.users = 0                          # 쓰는 중 + 기다리는 중

    async def acquire(self)->bool:
        self.users += 1
        try:
            return await super().acquire()
        except BaseException:                   # 기다리다 멈춤
            self.users -= 1
            raise

    def release(self)->None:
        self.users -= 1
        super().release()

    def in_use(self)->int:
        return self.users
