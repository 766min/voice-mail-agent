import asyncio


def pytest_asyncio_loop_factories(config, item):
    # 윈도우의 기본 루프(Proactor)로는 psycopg 비동기 연결을 열 수 없어서, 테스트를 모두 Selector 루프로 돌린다.
    # Selector는 모든 OS에서 동작하니 OS를 가리지 않고 돌려준다.
    return {"selector": asyncio.SelectorEventLoop}
