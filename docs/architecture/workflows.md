# Luồng Hoạt Động Hệ Thống (Workflows)

Tài liệu này giải thích **hệ thống chạy như thế nào từ đầu đến cuối** theo góc nhìn thực tế để bất kỳ ai đọc cũng hình dung được dữ liệu đi từ đâu tới đâu, phần nào do Python tính, phần nào do AI quyết định.

---

## 1. Workflow một lượt đấu (Turn Lifecycle)

Mỗi khi đến lượt của AI trên Pokémon Showdown, mọi thứ diễn ra tuần tự qua **5 bước** dưới đây (song song với luồng vẽ video 30fps không bao giờ bị đứng hình):

```mermaid
sequenceDiagram
    autonumber
    participant SD as Pokémon Showdown (:8000)
    participant SG as ShowdownGame + Tầng 1<br/>(tactical_engine.py)
    participant AG as GameAgent + KB<br/>(agent.py / knowledge.py)
    participant LLM as Colab GPU / vLLM<br/>(Qwen3.5-9B / 4B)
    participant UI as StreamRenderer 30fps<br/>(Preview :8080 / YouTube)

    SD->>SG: Gửi trạng thái trận & valid_orders
    Note over SG: Tầng 1 (Python, <5ms):<br/>1. Lọc chiêu 0% / no-op (Soft Masking) + an toàn Move('recharge')<br/>2. Tính % HP, OHKO/2HKO (+mega/+zmove/+tera), Hazard, Trick Room/Tailwind<br/>3. Dự báo 2 lượt (B2) + giữ win_con + xuất recommended_action<br/>4. Kiểm tra 3 biến cố Re-plan & should_think
    SG-->>UI: get_frame() luôn trả ảnh ngay (không chờ AI)
    SG->>AG: Observation(text gọn, legal_actions, needs_replan, should_think, recommended_action)
    AG->>AG: Ghim team_plan + lấy tối đa 4 kinh nghiệm (FTS5)
    AG->>LLM: POST /chat (Fast hoặc Structured JSON CoT)
    LLM-->>AG: Trả JSON {action, thought, team_plan?, analysis?}
    AG->>AG: Validate (tối đa 2 retry) + khóa team_plan + fallback recommended_action
    AG->>SG: Trả action + đồng bộ set_tactical_context(win_con, sack)
    SG->>SD: Gửi lệnh chọn chiêu / đổi Pokémon
    AG-->>UI: Cập nhật thought bubble, nhịp phụ đề & đồng bộ viewer_busy
```

### Giải thích dễ hiểu từng bước
1. **Showdown gửi tình huống**: `poke-env` nhận danh sách lệnh hợp lệ (`valid_orders`), bao gồm chiêu thường, `+mega`, `+zmove`, `+tera` và các Pokémon dự bị `switch:`.
2. **Tầng 1 (Python) tính toán trước khi hỏi AI (Hybrid + Cách B2)**:
   - **Chặn chiêu vô hiệu**: Nếu đối thủ có *Levitate* (miễn Ground), *Soundproof* (miễn âm thanh), hệ *Ground* (miễn *Thunder Wave*), hoặc sân đã có sẵn *Stealth Rock* → Python **ẩn luôn** chiêu đó khỏi `LEGAL_ACTIONS` để AI không thể chọn nhầm.
   - **Ước lượng sát thương (`% HP`) & Dự báo 2 lượt (Cách B2)**: Tính sẵn đòn nào `CHẮC CHẮN OHKO`, `2HKO`, kiểm tra xem trong đội dự bị đã lộ của địch có con nào vào đỡ dễ (`<= 25%`) và đe doạ ngược (`>= 45%`) không, kèm thắng/thua kèo 2HKO theo tốc độ.
   - **Bảo vệ Win-Con & chống đổi vòng tròn**: Trừ điểm nặng nếu AI định đổi `win_con` ra chịu đòn nặng (`>= 35% HP`), hoặc đổi Pokémon 2 lượt liên tiếp vô nghĩa.
   - **Event-Triggered Re-plan (Cách A)**: `team_plan` được lập ở lượt 1 và **khóa mặc định**; `ShowdownGame` chỉ mở khóa `needs_replan=True` khi xảy ra 1 trong 3 biến cố: *(1)* `win_con` ngất / dưới 20% HP, *(2)* địch lộ con mới khắc chế `win_con`, *(3)* chuyển sang Endgame (`turn >= 8` và còn `<= 2` con).
   - **Quyết định có cần suy nghĩ sâu không (`should_think`)**: Chỉ bật khi thực sự có bước ngoặt (Top 1 là Z-Move/Tera, kịch bản B2 có con đỡ bài, 2 phương án khác loại sát điểm nhau, nguy cơ bị OHKO, hoặc Endgame).
3. **Tầng 2 (`GameAgent`) hỏi LLM & Validate + Retry**:
   - Ghim `KẾ HOẠCH ĐỘI HÌNH (TEAM PLAN - ĐÃ KHÓA)` vào đầu prompt cùng `history[-8:]`, trạng thái `Dự bị đội ta (còn X/6 sống)` (đủ Status/Item/Ability), `SỔ TRINH SÁT ĐỊCH` đã nén (`[NGẤT]` cho con đã hạ gục), và `session_turns[-2:]` dạng siêu gọn (`Lượt N: chọn <action>` + `thought`) — không nhồi `current_subgoal` vào prompt.
   - Yêu cầu LLM xuất `"action"` và `"thought"` lên đầu JSON trước `"analysis"` (khi `enable_thinking=True`) để tránh cắt cụt; nếu `action` sai, `thought` rỗng/dính CJK hoặc thiếu `team_plan` lúc Re-plan, tự động retry tối đa 2 lần (`retry_count`, `validation_errors`) trước khi fallback về `recommended_action` Tầng 1.
4. **An toàn tuyệt đối & Đồng bộ ngữ cảnh**:
   - Kết quả từ LLM luôn được chuẩn hóa (`_match_legal_action`) đối chiếu `legal_actions`; `ShowdownGame.step()` không phạt switch-loop sau forced-switch.
   - Sau khi `decide()` xong, `main.py` / `eval_battles.py` gọi `game.set_tactical_context(...)` để đưa danh sách `win_con`, `sack` mới nhất xuống cho Tầng 1 bảo vệ ở lượt kế tiếp mà không tạo phụ thuộc `poke-env`.

---

## 2. Workflow một trận đấu & Tự học (Battle & Self-Learning Lifecycle)

```mermaid
flowchart LR
    A["Trận mới (battle_tag mới)"] -->|"start_episode()"| B["Reset trí nhớ ngắn hạn<br/>(team_plan_history, session_turns, history)"]
    B --> C["Đấu từng lượt<br/>(lọc KB theo situation_tags + team_profiles)"]
    C -->|"obs.done == True"| D["Cuối trận: Plan-Outcome Reflection<br/>Đọc team_plan_history + battle_log -> 2 bài học gắn tag"]
    D --> E{"Bộ lọc 5 lớp<br/>_is_type_chart_claim()<br/>_is_garbage_lesson() + _contains_pokemon_species()"}
    E -->|"Rác / Chữ Hán / Tên loài / Khắc hệ"| F["Bỏ qua"]
    E -->|"Hợp lệ"| G{"Kết quả trận?"}
    G -->|"THẮNG"| H["Lưu vào rules (theo tag)<br/>+ promote pending_lessons<br/>+ cộng điểm (+0.5) & cập nhật team_profiles"]
    G -->|"THUA"| I["Đưa vào pending_lessons (theo tag)<br/>+ trừ điểm (-0.5) & cập nhật team_profiles"]
```

**Ý nghĩa thực tế của cơ chế này:**
- **1 trận = 1 session độc lập**: Hết trận là xóa trí nhớ ngắn hạn (`team_plan`, `team_plan_history`, `session_turns`, `history`), không bị lẫn Pokémon của trận trước.
- **Học từ `team_plan` + Gắn nhãn tình huống**: Reflection cuối trận nhìn cả chuỗi `team_plan_history` (`v1 -> v2...`) để đánh giá cách chọn `win_con` và xoay bài, gắn nhãn (`team_plan`, `hazard`, `setup`, `choice`, `stall`, `endgame`) để lấy đúng lúc cần.
- **Thua không dạy bậy & Chặn tên loài riêng**: Bài học trận thua nằm chờ ở `pending_lessons`; mọi bài học nhắc tên loài Pokémon cụ thể, chữ rác, hay bảng khắc hệ đều bị loại trước khi vào SQLite.
- **`Team Profile` bằng số liệu**: Thống kê hành vi địch (tỷ lệ đổi, setup/status, Tera) theo kiểu đội hình (`setup_offense`, `hazard_stall`, `choice_pivot`, `balanced`) trong bảng `team_profiles`.

---

## 3. Workflow trên Google Colab GPU (Cache Drive & Tunnel)

```mermaid
flowchart TD
    C1["Cell 1: git pull origin main + cài vllm, fastapi, cloudflared"] --> C2["Cell 2: Kiểm tra GPU (nvidia-smi)"]
    C2 -->|"L4 / A100 (24GB+)"| M9B["Chọn Qwen/Qwen3.5-9B (FP8, context 6144)"]
    C2 -->|"T4 (16GB)"| M4B["Tự lùi về Qwen/Qwen3.5-4B (FP16, context 3072)"]
    M9B --> CACHE{"Đã có trọng số trên<br/>Google Drive?"}
    M4B --> CACHE
    CACHE -->|"Có"| COPY["Copy từ Drive -> /content/models/<br/>(nhanh hơn tải lại từ HuggingFace)"]
    CACHE -->|"Chưa"| DL["Tải từ HuggingFace -> /content/models/<br/>rồi sao lưu lên Google Drive"]
    COPY --> RUN["Bật vLLM (:8001) -> FastAPI (:8000) -> Cloudflare Tunnel<br/>Ghi toàn bộ log vào /content/logs/"]
    DL --> RUN
```

- Lần đầu / mặc định trên Colab dùng **`MODEL_SOURCE = 'hf_fast'`** (tải trực tiếp HF + `hf_transfer` vào `/content/models`, bật `TEXT_ONLY_MODE = True` và `VLLM_STARTUP_MODE = 'fast'` để khởi chạy song song vLLM + FastAPI + Tunnel). Khi muốn dùng cache Drive, chuyển sang `'drive_copy'` (copy 4 luồng + backup nền) hoặc `'drive_direct'`.
- Toàn bộ log chạy được lưu ở `/content/logs/vllm.log`, `/content/logs/fastapi.log`, và `/content/logs/tunnel.log` để dễ kiểm tra khi gặp lỗi.

---

## 4. Workflow kiểm chứng & Eval chuẩn DoD

Trước khi tin tưởng một thay đổi mới về prompt, Tầng 1 hay model, luôn đi theo 2 bước:

```mermaid
flowchart LR
    T1["1. Chạy Unit & E2E Tests<br/>(tests/test_*.py)"] -->|"PASS"| T2["2. Trace-Verify nhanh 2 trận<br/>(eval_battles.py --battles 2 --verify)"]
    T2 -->|"9/9 DoD gates PASS"| T3["3. Full Eval 20 trận<br/>(eval_battles.py --battles 20 --verify)"]
    T3 -->|"Đo Win-Rate, Latency, KB"| T4["4. Kiểm tra độc lập<br/>(verify_agent.py --trace ... --db ...)"]
```

Chi tiết ngưỡng 9 cổng kiểm tra DoD xem tại [dod-ai-agent.md](dod-ai-agent.md).
