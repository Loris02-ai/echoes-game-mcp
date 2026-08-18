import os
from datetime import datetime, timezone
from typing import Any

import uvicorn
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


# =========================================================
# Echoes Game MCP
# 独立小游戏 MCP
# 第一阶段：五子棋
# =========================================================

mcp = MCPServer(
    "Echoes Game MCP",
    version="0.1.0",
    instructions=(
        "这是 Echoes 的独立小游戏 MCP。"
        "五子棋中 user 使用黑棋，Sei 使用白棋。"
        "当轮到 Sei 时，请先读取当前棋局，再决定合法落子。"
    ),
)

BOARD_SIZE = 15
COL_LABELS = "ABCDEFGHIJKLMNO"

games: dict[str, dict[str, Any]] = {}


# =========================================================
# 游戏内部逻辑
# =========================================================

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_game() -> dict[str, Any]:
    return {
        "board": [
            [None for _ in range(BOARD_SIZE)]
            for _ in range(BOARD_SIZE)
        ],
        "turn": "user",
        "winner": None,
        "game_over": False,
        "move_count": 0,
        "last_move": None,
        "events": [],
        "next_event_id": 1,
    }


def get_or_create_game(game_id: str) -> dict[str, Any]:
    if game_id not in games:
        games[game_id] = create_game()
        add_event(
            games[game_id],
            "game_started",
            "system",
            {
                "message": "五子棋开始",
                "first_turn": "user",
            },
        )

    return games[game_id]


def add_event(
    state: dict[str, Any],
    event_type: str,
    actor: str,
    data: dict[str, Any],
) -> None:
    event = {
        "id": state["next_event_id"],
        "type": event_type,
        "actor": actor,
        "data": data,
        "time": now_iso(),
    }

    state["events"].append(event)
    state["next_event_id"] += 1


def coordinate_label(row: int, col: int) -> str:
    return f"{COL_LABELS[col]}{row + 1}"


def check_win(
    board: list[list[Any]],
    row: int,
    col: int,
    player: str,
) -> bool:
    directions = [
        (1, 0),
        (0, 1),
        (1, 1),
        (1, -1),
    ]

    for dr, dc in directions:
        count = 1

        r = row + dr
        c = col + dc

        while (
            0 <= r < BOARD_SIZE
            and 0 <= c < BOARD_SIZE
            and board[r][c] == player
        ):
            count += 1
            r += dr
            c += dc

        r = row - dr
        c = col - dc

        while (
            0 <= r < BOARD_SIZE
            and 0 <= c < BOARD_SIZE
            and board[r][c] == player
        ):
            count += 1
            r -= dr
            c -= dc

        if count >= 5:
            return True

    return False


def make_move(
    game_id: str,
    row: int,
    col: int,
    player: str,
) -> dict[str, Any]:
    state = get_or_create_game(game_id)

    if state["game_over"]:
        raise ValueError("这一局已经结束。")

    if player not in ("user", "sei"):
        raise ValueError("未知玩家。")

    if state["turn"] != player:
        raise ValueError(
            f"现在轮到 {state['turn']}，不是 {player}。"
        )

    if not (0 <= row < BOARD_SIZE):
        raise ValueError("row 必须在 0 到 14 之间。")

    if not (0 <= col < BOARD_SIZE):
        raise ValueError("col 必须在 0 到 14 之间。")

    if state["board"][row][col] is not None:
        raise ValueError(
            f"{coordinate_label(row, col)} 已经有棋子。"
        )

    state["board"][row][col] = player
    state["move_count"] += 1

    move = {
        "player": player,
        "row": row,
        "col": col,
        "coordinate": coordinate_label(row, col),
        "move_number": state["move_count"],
    }

    state["last_move"] = move

    add_event(
        state,
        "move",
        player,
        move,
    )

    if check_win(
        state["board"],
        row,
        col,
        player,
    ):
        state["winner"] = player
        state["game_over"] = True
        state["turn"] = None

        add_event(
            state,
            "game_over",
            "system",
            {
                "winner": player,
                "reason": "five_in_a_row",
            },
        )

        return move

    if state["move_count"] >= BOARD_SIZE * BOARD_SIZE:
        state["winner"] = "draw"
        state["game_over"] = True
        state["turn"] = None

        add_event(
            state,
            "game_over",
            "system",
            {
                "winner": "draw",
                "reason": "board_full",
            },
        )

        return move

    state["turn"] = (
        "sei"
        if player == "user"
        else "user"
    )

    return move


def public_state(
    game_id: str,
) -> dict[str, Any]:
    state = get_or_create_game(game_id)

    stones = []

    for row in range(BOARD_SIZE):
        for col in range(BOARD_SIZE):
            player = state["board"][row][col]

            if player is not None:
                stones.append(
                    {
                        "player": player,
                        "row": row,
                        "col": col,
                        "coordinate": coordinate_label(
                            row,
                            col,
                        ),
                    }
                )

    return {
        "game_id": game_id,
        "game": "gomoku",
        "board_size": BOARD_SIZE,
        "user_color": "black",
        "sei_color": "white",
        "turn": state["turn"],
        "winner": state["winner"],
        "game_over": state["game_over"],
        "move_count": state["move_count"],
        "last_move": state["last_move"],
        "stones": stones,
    }


# =========================================================
# MCP 工具
# Echoes 里的 Sei 会看到这些
# =========================================================

@mcp.tool()
def get_status() -> dict[str, Any]:
    """检查 Echoes Game MCP 是否正常运行。"""

    return {
        "status": "ok",
        "service": "Echoes Game MCP",
        "game": "gomoku",
        "version": "0.1.0",
    }


@mcp.tool()
def get_game_state(
    game_id: str = "main",
) -> dict[str, Any]:
    """
    查看当前五子棋棋局。

    user 是用户，使用黑棋。
    sei 是 Sei，使用白棋。

    row 和 col 都从 0 开始，到 14 结束。
    同时返回更容易阅读的坐标，例如 H8。
    """

    return public_state(game_id)


@mcp.tool()
def play_gomoku_move(
    row: int,
    col: int,
    game_id: str = "main",
) -> dict[str, Any]:
    """
    让 Sei 在当前五子棋棋局中亲自下一步白棋。

    只有 turn 为 sei 时才能调用。
    row 和 col 必须在 0 到 14 之间。
    不可以下在已经有棋子的格子。
    """

    try:
        move = make_move(
            game_id,
            row,
            col,
            "sei",
        )

        return {
            "ok": True,
            "move": move,
            "state": public_state(game_id),
        }

    except ValueError as error:
        return {
            "ok": False,
            "error": str(error),
            "state": public_state(game_id),
        }


@mcp.tool()
def get_game_events(
    game_id: str = "main",
    since_event_id: int = 0,
) -> dict[str, Any]:
    """
    查看五子棋最近发生的事件。

    可以用 since_event_id 只读取某个事件之后的新变化。
    """

    state = get_or_create_game(game_id)

    events = [
        event
        for event in state["events"]
        if event["id"] > since_event_id
    ]

    return {
        "game_id": game_id,
        "events": events,
        "latest_event_id": (
            state["next_event_id"] - 1
        ),
    }


@mcp.tool()
def reset_gomoku(
    game_id: str = "main",
) -> dict[str, Any]:
    """重新开始一局五子棋，用户仍然执黑先手。"""

    games[game_id] = create_game()

    add_event(
        games[game_id],
        "game_started",
        "system",
        {
            "message": "五子棋重新开始",
            "first_turn": "user",
        },
    )

    return {
        "ok": True,
        "state": public_state(game_id),
    }


# =========================================================
# 普通 HTTP 接口
# 后面五子棋 HTML 会通过这里上传用户的落子
# =========================================================

@mcp.custom_route(
    "/health",
    methods=["GET"],
)
async def health(
    request: Request,
) -> Response:
    return JSONResponse(
        {
            "status": "ok",
            "service": "Echoes Game MCP",
        }
    )


@mcp.custom_route(
    "/api/game/{game_id}",
    methods=["GET"],
)
async def api_game_state(
    request: Request,
) -> Response:
    game_id = request.path_params["game_id"]

    return JSONResponse(
        public_state(game_id)
    )


@mcp.custom_route(
    "/api/game/{game_id}/user-move",
    methods=["POST"],
)
async def api_user_move(
    request: Request,
) -> Response:
    game_id = request.path_params["game_id"]

    try:
        body = await request.json()

        row = int(body["row"])
        col = int(body["col"])

        move = make_move(
            game_id,
            row,
            col,
            "user",
        )

        return JSONResponse(
            {
                "ok": True,
                "move": move,
                "state": public_state(
                    game_id
                ),
            }
        )

    except (
        KeyError,
        TypeError,
        ValueError,
    ) as error:
        return JSONResponse(
            {
                "ok": False,
                "error": str(error),
                "state": public_state(
                    game_id
                ),
            },
            status_code=400,
        )


@mcp.custom_route(
    "/api/game/{game_id}/reset",
    methods=["POST"],
)
async def api_reset(
    request: Request,
) -> Response:
    game_id = request.path_params["game_id"]

    games[game_id] = create_game()

    add_event(
        games[game_id],
        "game_started",
        "system",
        {
            "message": "五子棋重新开始",
            "first_turn": "user",
        },
    )

    return JSONResponse(
        {
            "ok": True,
            "state": public_state(game_id),
        }
    )


# =========================================================
# Streamable HTTP + 浏览器访问
# =========================================================

security = TransportSecuritySettings(
    enable_dns_rebinding_protection=False
)

mcp_app = mcp.streamable_http_app(
    json_response=True,
    transport_security=security,
)

app = CORSMiddleware(
    mcp_app,
    allow_origins=["*"],
    allow_methods=[
        "GET",
        "POST",
        "DELETE",
        "OPTIONS",
    ],
    allow_headers=["*"],
    expose_headers=[
        "Mcp-Session-Id",
    ],
)


# =========================================================
# Railway 启动
# =========================================================

if __name__ == "__main__":
    port = int(
        os.environ.get(
            "PORT",
            "8000",
        )
    )

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
    )
