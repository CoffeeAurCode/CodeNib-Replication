import asyncio
import os
import threading
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client

from brew_kit import Menu, Order

MAX_OBSERVATION_CHARACTERS = 12000


def tool_parameters(card) -> dict:
    schema = getattr(card, "input_schema", None) or getattr(card, "inputSchema", None)
    return schema or {"type": "object", "properties": {}}


class EspressoMenu(Menu):
    name = "espresso"

    def __init__(self, codenib_executable: str, home_directory: str):
        self.codenib_executable = codenib_executable
        self.home_directory = home_directory
        self.loop: asyncio.AbstractEventLoop | None = None
        self.machine_thread: threading.Thread | None = None
        self.session: ClientSession | None = None
        self.exit_stack = None
        self.tool_cards: list = []
        self.connected_repo: str | None = None

    def open_for(self, order: Order) -> None:
        repo = str(Path(order.repo_path).resolve())
        if self.session is not None and self.connected_repo == repo:
            return
        self.close()
        self.loop = asyncio.new_event_loop()
        self.machine_thread = threading.Thread(target=self._run_loop, daemon=True)
        self.machine_thread.start()
        self._submit(self._connect(repo)).result(timeout=900)
        self.connected_repo = repo

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _submit(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop)

    async def _connect(self, repo_path: str) -> None:
        from contextlib import AsyncExitStack

        environment = dict(os.environ)
        environment["CODENIB_HOME"] = self.home_directory
        environment["KMP_DUPLICATE_LIB_OK"] = "TRUE"
        environment["OMP_NUM_THREADS"] = "1"

        parameters = StdioServerParameters(
            command=self.codenib_executable,
            args=["mcp", str(Path(repo_path).resolve()), "--log-level", "ERROR"],
            env=environment,
        )
        self.exit_stack = AsyncExitStack()
        read_stream, write_stream = await self.exit_stack.enter_async_context(
            stdio_client(parameters)
        )
        self.session = await self.exit_stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )
        await self.session.initialize()
        listing = await self.session.list_tools()
        self.tool_cards = list(listing.tools)

    def schemas(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": card.name,
                    "description": (card.description or "").strip()[:1024],
                    "parameters": tool_parameters(card),
                },
            }
            for card in self.tool_cards
        ]

    def serve_blocks(self, tool_name: str, arguments: dict) -> list[str]:
        future = self._submit(self.session.call_tool(tool_name, arguments))
        result = future.result(timeout=300)
        pieces: list[str] = []
        for block in result.content:
            text = getattr(block, "text", None)
            if text:
                pieces.append(text)
        return pieces

    def serve(self, tool_name: str, arguments: dict) -> str:
        pieces = self.serve_blocks(tool_name, arguments)
        observation = "\n".join(pieces) if pieces else "(empty result)"
        if len(observation) > MAX_OBSERVATION_CHARACTERS:
            observation = (
                observation[:MAX_OBSERVATION_CHARACTERS] + "\n... observation truncated"
            )
        return observation

    def close(self) -> None:
        if self.exit_stack is not None and self.loop is not None:
            try:
                self._submit(self.exit_stack.aclose()).result(timeout=60)
            except Exception:
                pass
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self.loop.stop)
        if self.machine_thread is not None:
            self.machine_thread.join(timeout=30)
        self.session = None
        self.exit_stack = None
        self.loop = None
        self.machine_thread = None
        self.connected_repo = None
