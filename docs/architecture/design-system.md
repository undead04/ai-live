# Design System — Cyber-Gaming Broadcast HUD

Tài liệu đặc tả hệ thống thị giác cho màn hình livestream `1280×720 @ 30fps` (`StreamRenderer` — [src/renderer.py](../../src/renderer.py)) và giao diện xem trước trên trình duyệt (`LivePreviewServer` — [src/preview.py](../../src/preview.py)).

---

## 1. Bảng màu (Color Tokens)

| Token | RGB (`StreamRenderer`) | Hex (`LivePreviewServer`) | Vai trò |
| :--- | :--- | :--- | :--- |
| **Background Base** | `(7, 10, 19)` | `#05070e` | Nền carbon tối chủ đạo, kết hợp lưới cyber mỗi `40px` (`+5/+8/+14`) |
| **Surface / Card** | `(11, 16, 28)` / `(13, 19, 34)` | `rgba(14, 21, 37, 0.86)` | Khung console và các thẻ HUD bên phải |
| **Border / Outline** | `(36, 56, 86)` / `(34, 48, 74)` | `rgba(56, 189, 248, 0.32)` | Viền thẻ và đường phân cách |
| **Primary Cyan** | `(56, 189, 248)` / `(34, 211, 238)` | `#38bdf8` | Điểm nhấn chính, trạng thái `PLAYING`, scene `BATTLE` |
| **Secondary Violet** | `(192, 132, 252)` / `(168, 85, 247)` | `#c084fc` | Gradient thanh trên cùng, trạng thái `DEEP-THINK`, nhãn `BRAIN` |
| **Success Emerald** | `(16, 185, 129)` / `(52, 211, 153)` | `#34d399` | Badge `PLAYING`, chỉ số `SESSION TURNS` |
| **Warning Amber** | `(251, 191, 36)` | `#fbbf24` | Trạng thái `THINKING`, chỉ số `KB FACTS` |
| **Live Crimson** | `(220, 38, 38)` / `(153, 27, 27)` | `#ef4444` | Badge `LIVE` nhấp nháy ở góc trên trái |
| **Text Primary / Muted** | `(241, 245, 249)` / `(100, 116, 139)` | `#f1f5f9` / `#94a3b8` | Nội dung chính và nhãn phụ |

---

## 2. Typography

Hỗ trợ đa nền tảng (Linux & Windows) qua `_FONT_CANDIDATES` và `_BOLD_FONT_CANDIDATES` (`DejaVuSans`, `NotoSans`, `Segoe UI`, `Arial`, fallback `ImageFont.load_default()`):

| Vai trò (`StreamRenderer`) | Kích thước | Kiểu |
| :--- | :--- | :--- |
| `font_title` | `22px` | Bold — Tiêu đề `AI PLAYS POKÉMON // CHAMPIONS` |
| `font_body` | `21px` | Regular — Nội dung suy nghĩ AI (typewriter) |
| `font_small` | `16px` | Regular — Mục tiêu chiến thuật & lịch sử nước đi |
| `font_badge` | `15px` | Bold — Badge `LIVE`, trạng thái `PLAYING` / `THINKING` |
| `font_label` | `14px` | Bold — Giá trị telemetry & tiêu đề thẻ HUD |
| `font_micro` | `12px` | Bold — Nhãn key telemetry (`SCENE`, `BRAIN`, `SESSION`, `KB`) |

---

## 3. Bố cục Canvas `1280 × 720`

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ [Top Neon Gradient Bar: 3px cyan -> violet]                             │
│ [LIVE] AI PLAYS POKÉMON // CHAMPIONS          [STATUS BADGE] [STEP]     │
├───────────────────────────────────────┬─────────────────────────────────┤
│  Left Console Stage (648 x 578)       │  Right Gaming HUD Panel         │
│  x=28, y=64                           │  x=700, w=552                   │
│  ┌─────────────────────────────────┐  │  - Card 1: AI THOUGHT (Type)    │
│  │  Game Viewport (640x480 scaled) │  │  - Card 2: SUBGOAL / STRATEGY   │
│  │  + L-shaped Corner Brackets     │  │  - Card 3: RECENT ACTIONS       │
│  └─────────────────────────────────┘  │                                 │
├───────────────────────────────────────┤                                 │
│  Telemetry Bar (648 x 44, y=654)      │                                 │
│  SCENE | BRAIN | SESSION | KB         │                                 │
└───────────────────────────────────────┴─────────────────────────────────┘
```

### Quy tắc Scale khung hình Game
- Nếu `game_frame.width <= 320`: dùng `Image.Resampling.NEAREST` để giữ sắc nét pixel-art.
- Nếu `game_frame.width > 320` (vd: `640×480` từ `DummyBattleGame` / `ShowdownGame`): dùng `Image.Resampling.LANCZOS`.

---

## 4. Chuyển động & Trạng thái trực quan

1. **Hiệu ứng gõ chữ (Typewriter)**: `StreamRenderer.render()` tăng `_revealed_chars` thêm `2 ký tự/frame` ở `30fps` (= `60 ký tự/giây`) mỗi khi `set_thought()` nhận câu mới.
2. **Nhấp nháy `LIVE` Badge**: Đổi màu nền giữa `(220, 38, 38)` và `(153, 27, 27)` theo chu kỳ `15 frames` (`0.5 giây`).
3. **Đổi màu viền Stage & Corner Brackets theo trạng thái**:
   - `PLAYING`: Cyan `(56, 189, 248)`
   - `THINKING`: Amber `(251, 191, 36)`
   - `DEEP-THINK`: Violet `(192, 132, 252)`
   - `WAITING`: Slate `(148, 163, 184)`

---

## 5. Web Broadcast Studio 16:9 & Reactive PNGTuber (`src/preview_ui/`, `assets/vtuber/`)

Phiên bản xem trước HTML/CSS/JS dành cho quay YouTube và OBS (`?obs=1` hoặc phím `T`):
- **Bố cục 2 cột (16:9)**:
  - **Cột trái (~78%)**: Nhúng trực tiếp sân đấu Pokémon Showdown (`showdown_stage.html`, ẩn `.battle-log`, hỗ trợ cả `DummyBattleGame` và `ShowdownGame`), **Toast Stack** góc trên phải (`🔍 LỘ BÀI ĐỊCH`, `🏆 CHIẾN THẮNG!`, `💥 THẤT BẠI`), và **YouTube Speech Subtitle** ở đáy khung game (gõ chữ mượt + highlight từ khóa).
  - **Cột phải (~22%)**: **Manga Thought Bubble** (hộp mây tròn + 2 chấm bong bóng chỉ xuống đầu nhân vật, hiện sóng não equalizer & `thinking_cues` khi `THINKING`) nằm phía trên **PNGTuber Stage** không đóng hộp cứng.
- **Bộ sprite PNGTuber 7 biểu cảm (`assets/vtuber/{idle,thinking,hype,panic,smug,salty,ko}.png`)**: Kích thước `768×768` RGBA nền trong suốt (tách nền & chuẩn hóa qua [scripts/prepare_vtuber_assets.py](../../scripts/prepare_vtuber_assets.py)), tự động đổi biểu cảm qua `infer_vtuber_mood()` / `commentary.mood` kèm hoạt ảnh thở, nhún khi nói (`speaking`), nghiêng suy tư (`thinking`), nhảy ăn mừng (`hype`), và rung hoảng (`panic`). Có sẵn SVG avatar fallback nếu thiếu PNG, **Demo Sandbox Drawer** (phím `D`) và xuất phụ đề `.srt` tiếng Việt qua [src/subtitles.py](../../src/subtitles.py).
