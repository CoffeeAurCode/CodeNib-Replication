import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

CEREBRAS_CHAT_URL = "https://api.cerebras.ai/v1/chat/completions"

ANSWER_INSTRUCTIONS = (
    "You are a code navigation assistant working in a repository you cannot see.\n"
    "Use the provided tools to locate the code that answers the question.\n"
    "Work in small steps and call tools until you are confident.\n"
    "When you are certain, reply with a final message in exactly this shape:\n"
    "ANSWER: <one or two sentences>\n"
    "FILES: <comma separated repository-relative paths you relied on>\n"
    "Do not emit FILES until you have actually inspected the code."
)


@dataclass
class Roast:
    model: str
    api_key: str
    endpoint: str = CEREBRAS_CHAT_URL
    temperature: float = 0.0
    max_turns: int = 16
    max_completion_tokens: int = 1024
    request_timeout: int = 180


class PourRate:
    def __init__(self, requests_per_minute: int = 5, tokens_per_minute: int = 30000):
        self.requests_per_minute = requests_per_minute
        self.tokens_per_minute = tokens_per_minute
        self.history: list[tuple[float, int]] = []

    def wait_for_room(self, expected_tokens: int) -> None:
        while True:
            now = time.time()
            self.history = [(t, n) for t, n in self.history if now - t < 60.0]
            spent = sum(n for _, n in self.history)
            if (
                len(self.history) < self.requests_per_minute
                and spent + expected_tokens < self.tokens_per_minute
            ):
                return
            if not self.history:
                # One request larger than the whole per-minute budget. Waiting
                # cannot help and there is no timestamp to wait on; send it and
                # let the endpoint decide.
                return
            oldest = min(t for t, _ in self.history)
            time.sleep(max(1.0, 61.0 - (now - oldest)))

    def record(self, tokens: int) -> None:
        self.history.append((time.time(), tokens))


@dataclass
class Order:
    order_id: str
    repo_path: str
    question: str
    expected_files: list[str]


@dataclass
class Pull:
    turn: int
    prompt_tokens: int
    completion_tokens: int
    tool_names: list[str]
    prompt_characters: int


@dataclass
class Receipt:
    order_id: str
    menu_name: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    turns: int = 0
    tool_calls: int = 0
    found_expected_file: bool = False
    cited_paths: list[str] = field(default_factory=list)
    answer: str = ""
    wall_clock_seconds: float = 0.0
    stopped_because: str = ""
    compacted_at_turn: int = 0
    pulls: list[Pull] = field(default_factory=list)

    def as_row(self) -> dict:
        return {
            "order_id": self.order_id,
            "menu": self.menu_name,
            "compacted_at_turn": self.compacted_at_turn,
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "turns": self.turns,
            "tool_calls": self.tool_calls,
            "found_expected_file": self.found_expected_file,
            "cited_paths": self.cited_paths,
            "answer": self.answer,
            "wall_clock_seconds": round(self.wall_clock_seconds, 2),
            "stopped_because": self.stopped_because,
            "pulls": [vars(pull) for pull in self.pulls],
        }


class Menu:
    name = "menu"

    def schemas(self) -> list[dict]:
        raise NotImplementedError

    def serve(self, tool_name: str, arguments: dict) -> str:
        raise NotImplementedError

    def open_for(self, order: Order) -> None:
        return None

    def close(self) -> None:
        return None


class Barista:
    def __init__(
        self,
        roast: Roast,
        menu: Menu,
        transcript_dir: Path | None = None,
        pour_rate: PourRate | None = None,
        style: str = "plain",
        candidates: str = "",
        arm_name: str = "",
    ):
        self.roast = roast
        self.menu = menu
        self.transcript_dir = transcript_dir
        self.pour_rate = pour_rate or PourRate()
        self.style = style
        self.candidates = candidates
        self.arm_name = arm_name or menu.name

    def _pour_shot(self, messages: list[dict]) -> dict:
        body = {
            "model": self.roast.model,
            "messages": messages,
            "tools": self.menu.schemas(),
            "temperature": self.roast.temperature,
            "max_completion_tokens": self.roast.max_completion_tokens,
        }
        payload = json.dumps(body).encode()
        request = urllib.request.Request(
            self.roast.endpoint,
            data=payload,
            headers={
                "Authorization": f"Bearer {self.roast.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "codenib-replication/0.1",
            },
        )
        estimated = len(payload) // 3 + self.roast.max_completion_tokens
        self.pour_rate.wait_for_room(estimated)
        last_error = ""
        for attempt in range(4):
            try:
                with urllib.request.urlopen(
                    request, timeout=self.roast.request_timeout
                ) as response:
                    answer = json.loads(response.read())
                    self.pour_rate.record(
                        answer.get("usage", {}).get("total_tokens", estimated)
                    )
                    return answer
            except urllib.error.HTTPError as error:
                detail = error.read()[:400].decode(errors="replace")
                last_error = f"HTTP {error.code}: {detail}"
                if error.code == 429:
                    time.sleep(8 * (attempt + 1))
                    continue
                raise RuntimeError(last_error)
            except Exception as error:
                last_error = str(error)
                time.sleep(4 * (attempt + 1))
        raise RuntimeError(last_error)

    def serve(self, order: Order) -> Receipt:
        receipt = Receipt(
            order_id=order.order_id,
            menu_name=self.arm_name,
            model=self.roast.model,
        )
        opening = order.question
        if self.style in ("eager", "compact") and self.candidates:
            opening = f"{order.question}\n\n{self.candidates}"
        messages = [
            {"role": "system", "content": ANSWER_INSTRUCTIONS},
            {"role": "user", "content": opening},
        ]
        read_paths: list[str] = []
        latest_read = ""
        latest_assistant = ""
        already_compacted = False
        started = time.time()
        try:
            self.menu.open_for(order)
            for turn in range(1, self.roast.max_turns + 1):
                serialized = json.dumps(messages)
                reply = self._pour_shot(messages)
                usage = reply.get("usage", {})
                choice = reply["choices"][0]
                assistant = choice["message"]
                calls = assistant.get("tool_calls") or []
                receipt.pulls.append(
                    Pull(
                        turn=turn,
                        prompt_tokens=usage.get("prompt_tokens", 0),
                        completion_tokens=usage.get("completion_tokens", 0),
                        tool_names=[c["function"]["name"] for c in calls],
                        prompt_characters=len(serialized),
                    )
                )
                receipt.input_tokens += usage.get("prompt_tokens", 0)
                receipt.output_tokens += usage.get("completion_tokens", 0)
                receipt.turns = turn

                messages.append(
                    {
                        "role": "assistant",
                        "content": assistant.get("content") or "",
                        "tool_calls": calls,
                    }
                    if calls
                    else {"role": "assistant", "content": assistant.get("content") or ""}
                )

                if not calls:
                    receipt.answer = (assistant.get("content") or "").strip()
                    receipt.stopped_because = "answered"
                    break

                if assistant.get("content"):
                    latest_assistant = assistant["content"]

                batch_had_successful_read = False
                for call in calls:
                    receipt.tool_calls += 1
                    name = call["function"]["name"]
                    try:
                        arguments = json.loads(call["function"]["arguments"] or "{}")
                    except json.JSONDecodeError:
                        arguments = {}
                    try:
                        observation = self.menu.serve(name, arguments)
                    except Exception as error:
                        observation = f"tool error: {error}"
                    if name == "read_file" and is_successful_read(observation):
                        batch_had_successful_read = True
                        latest_read = observation
                        path = str(arguments.get("path", "")).replace("\\", "/")
                        if path and path not in read_paths:
                            read_paths.append(path)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": observation,
                        }
                    )

                if (
                    self.style == "compact"
                    and batch_had_successful_read
                    and not already_compacted
                ):
                    already_compacted = True
                    receipt.compacted_at_turn = turn
                    messages = [
                        {"role": "system", "content": ANSWER_INSTRUCTIONS},
                        {
                            "role": "user",
                            "content": direction_seed(
                                order.question, read_paths, latest_read, latest_assistant
                            ),
                        },
                    ]
            else:
                receipt.stopped_because = "turn_cap"
        except Exception:
            self.menu.close()
            raise

        receipt.wall_clock_seconds = time.time() - started
        receipt.cited_paths = read_cited_paths(receipt.answer)
        receipt.found_expected_file = any(
            matches_expected(cited, expected)
            for cited in receipt.cited_paths
            for expected in order.expected_files
        )
        if self.transcript_dir:
            self.transcript_dir.mkdir(parents=True, exist_ok=True)
            target = self.transcript_dir / f"{order.order_id}__{self.arm_name}.json"
            target.write_text(
                json.dumps(
                    {"receipt": receipt.as_row(), "messages": messages},
                    indent=2,
                ),
                encoding="utf-8",
            )
        return receipt


DIRECTION_CUE_CHARACTERS = 600

READ_FAILURE_PREFIXES = (
    "path outside repository",
    "cannot read",
    "tool error",
    "unknown tool",
)


def is_successful_read(observation: str) -> bool:
    lowered = observation.strip().lower()
    if not lowered:
        return False
    if lowered.startswith(READ_FAILURE_PREFIXES):
        return False
    return "has only" not in lowered.split("\n")[0]


def direction_seed(
    question: str, read_paths: list[str], latest_read: str, latest_assistant: str
) -> str:
    parts = [question, "", "Files already read: " + (", ".join(read_paths) or "none"), ""]
    parts.append("Most recent file contents:")
    parts.append(latest_read)
    if latest_assistant:
        parts.append("")
        parts.append("Direction so far: " + latest_assistant[:DIRECTION_CUE_CHARACTERS])
    return "\n".join(parts)


def read_cited_paths(answer: str) -> list[str]:
    paths: list[str] = []
    for line in answer.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith("FILES:"):
            body = stripped.split(":", 1)[1]
            for piece in body.replace(";", ",").split(","):
                cleaned = piece.strip().strip("`'\"")
                if cleaned:
                    paths.append(cleaned)
    return paths


def normalize_path(path: str) -> str:
    return path.replace("\\", "/").lstrip("./").lower()


def is_path_suffix(longer: str, shorter: str) -> bool:
    """True when `shorter` is `longer` or a whole trailing path segment of it.

    Anchored at a separator so that a bare filename still counts while an
    accidental substring does not: `policy.py` must not match `y.py`.
    """
    return longer == shorter or longer.endswith("/" + shorter)


def matches_expected(cited: str, expected: str) -> bool:
    left = normalize_path(cited)
    right = normalize_path(expected)
    return is_path_suffix(left, right) or is_path_suffix(right, left)
