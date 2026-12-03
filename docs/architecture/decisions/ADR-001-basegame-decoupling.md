# ADR-001: Tách rời `BaseGame` khỏi `poke-env` và cơ chế Non-blocking Frame

- **Trạng thái**: Accepted
- **Ngày**: 2026-12-01
- **Phạm vi**: `src/game.py`, `src/showdown_game.py`, `src/agent.py`, `src/main.py`

## Bối cảnh
Hệ thống cần chạy được ở nhiều chế độ: mô phỏng nội bộ không cần server (`DummyBattleGame`), đấu Pokémon Showdown (`ShowdownGame` qua `poke-env`), và trong tương lai là Đấu đôi/VGC hoặc game thật qua capture màn hình. Đồng thời, vòng lặp livestream yêu cầu xuất video 30fps liên tục không bị khựng khi AI suy nghĩ hoặc chờ WebSocket.

## Quyết định
1. Định nghĩa interface trừu tượng `BaseGame` và dataclass `Observation` trong [src/game.py](../../../src/game.py).
2. `GameAgent`, `StreamRenderer`, `LivePreviewServer`, `FFmpegStreamer` và `main.py` chỉ phụ thuộc vào `BaseGame`, tuyệt đối không import `poke_env`.
3. `ShowdownGame` ([src/showdown_game.py](../../../src/showdown_game.py)) cài đặt `BaseGame`, tự quản lý đồng bộ với event loop `POKE_LOOP` của `poke-env` bằng `threading.RLock` và `asyncio.Future`.
4. `BaseGame.get_frame()` và `get_audio()` luôn non-blocking, trả về ngay khung hình gần nhất để main thread duy trì 30fps.

## Hệ quả
- **Tích cực**: Dễ dàng test core bằng `DummyBattleGame` (`--mock`) không cần Node.js/Showdown; dễ mở rộng thêm adapter mới (Doubles/VGC, screen capture) mà không sửa agent hay streamer.
- **Đánh đổi**: `ShowdownGame` phải tự xử lý bridge giữa sync thread (`think_worker`) và async event loop (`POKE_LOOP`).
