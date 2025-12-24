import os
import asyncio
from functools import lru_cache  # 👈 캐싱 모듈 추가
from agno.tools import Toolkit
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class MCPToolkit(Toolkit):
    def __init__(self, name: str, command: str, args: list, env: dict = None):
        super().__init__(name=name)
        self.command = command
        self.args = args
        self.env = env or os.environ.copy()

        # 툴 등록
        self.register(self.consult_documentation)

    # 👇 내부적으로 실제 MCP 서버를 호출하는 함수 (캐시되지 않음)
    def _fetch_from_mcp(self, url: str) -> str:
        async def _run_mcp():
            server_params = StdioServerParameters(
                command=self.command, args=self.args, env=self.env
            )
            # MCP 클라이언트 세션 연결
            async with stdio_client(server_params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    try:
                        # AWS Documentation 서버 호출
                        result = await session.call_tool(
                            "read_documentation", arguments={"url": url}
                        )
                        if result.content:
                            return result.content[0].text
                        return "관련 문서를 찾을 수 없습니다."
                    except Exception as e:
                        return f"에러: {str(e)}"

        return asyncio.run(_run_mcp())

    # 👇 에이전트가 호출하는 함수 (캐시 적용됨)
    # maxsize=128: 최근 128개의 검색 결과를 메모리에 저장
    @lru_cache(maxsize=128)
    def consult_documentation(self, query: str) -> str:
        """
        [공식 문서 검색] AWS IAM 정책 생성 전, 정확한 Action 명칭과 예제를 찾기 위해 사용합니다.
        (결과는 캐싱되어 반복 질문 시 즉시 반환됩니다.)
        """
        # 캐시에 없으면 실제 MCP 서버 호출
        print(f"🔍 [Cache Miss] 문서 서버 호출 중... Query: '{query}'")
        return self._fetch_from_mcp(query)
