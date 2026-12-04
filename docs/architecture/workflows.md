# Luồng Hoạt Động Hệ Thống (Workflows)

Tài liệu này giải thích **hệ thống chạy như thế nào từ đầu đến cuối** theo góc nhìn thực tế để bất kỳ ai đọc cũng hình dung được dữ liệu đi từ đâu tới đâu, phần nào do Python tính, phần nào do AI quyết định.

---

## 1. Workflow một lượt đấu (Turn Lifecycle)

Mỗi khi đến lượt của AI trên Pokémon Showdown, mọi thứ diễn ra tuần tự qua **5 bước** dưới đây (song song với luồng vẽ video 30fps không bao giờ bị đứng hình):

```mermaid
sequenceDiagram
    autonumber
    participant SD as Pokémon Showdown (:8000)
    participant SG as ShowdownGame + Tầng 1 + DL<br/>(tactical_engine.py / tactical_nn.py)
    participant AG as GameAgent + Stats<br/>(agent.py / knowledge.py)
    participant LLM as Colab GPU / vLLM<br/>(Qwen3.5-9B / 4B)
    participant UI as StreamRenderer & Preview<br/>(Preview :8080 / YouTube)

    SD->>SG: Gửi trạng thái trận & valid_orders
    Note over SG: Tầng 1 + Residual NN (Python, <5ms):<br/>1. Lọc chiêu 0% / no-op (Soft Masking) + an toàn Move('recharge')<br/>2. Tính % HP, OHKO/2HKO (+mega/+zmove/+tera), Hazard, Trick Room/Tailwind<br/>3. Dự báo 2 lượt (B2) + Residual NN (38 features -> nn_delta + V(s))<br/>4. Xuất recommended_action, fast_path_action, needs_replan & should_think
    SG-->>UI: get_frame() / protocol luôn trả ngay (không chờ AI)
    SG->>AG: Observation(text gọn, legal_actions, fast_path_action, should_think)
    alt --no-llm hoặc fast_path_action rõ ràng
        Note over AG: Chốt ngay trong <1ms (RL-NEURAL / RL-FAST / TACTICAL-FAST)
    else Lượt bước ngoặt hoặc chưa có team_plan
        AG->>LLM: POST /chat (Stream 1: Decision JSON)
        LLM-->>AG: Trả JSON {action, reason, team_plan?, analysis?}
        AG->>AG: Validate (tối đa 2 retry) + khóa team_plan + fallback recommended_action
    end
    AG->>SG: Trả action + đồng bộ set_tactical_context(win_con, sack)
    SG->>SD: Gửi lệnh chọn chiêu / đổi Pokémon
    AG-->>UI: Stream 2 commentate() bất đồng bộ -> Aria thought, subtitle_vi (.srt), mood
```

### Giải thích dễ hiểu từng bước
1. **Showdown gửi tình huống**: `poke-env` nhận danh sách lệnh hợp lệ (`valid_orders`), bao gồm chiêu thường, `+mega`, `+zmove`, `+tera` và các Pokémon dự bị `switch:`.
2. **Tầng 1 + Deep RL tính toán trước (`tactical_engine.py` + `tactical_nn.py`)**:
   - **Chặn chiêu vô hiệu**: Nếu đối thủ có *Levitate* (miễn Ground), *Soundproof* (miễn âm thanh), hệ *Ground* (miễn *Thunder Wave*), hoặc sân đã có sẵn *Stealth Rock* → Python **ẩn luôn** chiêu đó khỏi `LEGAL_ACTIONS` để AI không thể chọn nhầm.
   - **Ước lượng sát thương (`% HP`) & Dự báo 2 lượt (Cách B2)**: Tính sẵn đòn nào `CHẮC CHẮN OHKO`, `2HKO`, kiểm tra xem trong đội dự bị đã lộ của địch có con nào vào đỡ dễ (`<= 25%`) và đe doạ ngược (`>= 45%`) không, kèm thắng/thua kèo 2HKO theo tốc độ.
   - **Bảo vệ Win-Con & chống đổi vòng tròn**: Trừ điểm nặng nếu AI định đổi `win_con` ra chịu đòn nặng (`>= 35% HP`), hoặc đổi Pokémon 2 lượt liên tiếp / lặp stall (`Wish`/`Protect`/`Recover`) vô nghĩa.
   - **Residual Policy-Value (khi bật `--use-nn`)**: Trích 38 đặc trưng mỗi nước đi hợp lệ để mạng Actor-Critic PyTorch (`TacticalNeuralPolicy`, `hidden_dim=96`) cộng phần bù `nn_delta` trong `[-45, +45]` lên `base_score` cố định của Tầng 1 và đánh giá thế cờ `nn_value = V(s) ∈ [-1, 1]`.
   - **Event-Triggered Re-plan & 7-Rule Smart Router**: `team_plan` được lập ở lượt 1 và **khóa mặc định**; `ShowdownGame` chỉ mở khóa `needs_replan=True` khi xảy ra 1 trong 3 biến cố: *(1)* `win_con` ngất / dưới 20% HP, *(2)* địch lộ con mới khắc chế `win_con`, *(3)* chuyển sang Endgame (`turn >= 8` và còn `<= 2` con). Các lượt `move:` rõ ràng (`fast_path_action`) chạy thẳng `< 1 ms`; lượt bước ngoặt (switch, Tera/Z-Move, B2, Wall/Setup, kèo sát nút, hoặc `DL Critic V(s) < -0.35`) đẩy qua LLM.
3. **Tầng 2 (`GameAgent`) — Dual-Stream Decision & VTuber Commentary**:
   - **Stream 1 (`decide()`)**: Ghim `KẾ HOẠCH ĐỘI HÌNH (TEAM PLAN - ĐÃ KHÓA)` vào đầu prompt cùng `history[-8:]`, trạng thái `Dự bị đội ta (còn X/6 sống)`, `SỔ TRINH SÁT ĐỊCH` đã nén, và `Observation.text` + `LEGAL_ACTIONS`. Yêu cầu LLM trả JSON đặt `"action"` và `"reason"` lên đầu (kèm `"analysis"` khi `enable_thinking=True`); lỗi tự động retry tối đa 2 lần trước khi fallback về `recommended_action` Tầng 1.
   - **Stream 2 (`commentate()`)**: Chạy ở thread riêng sau khi có nước đi, tạo thoại VTuber tiếng Anh (`thought`), phụ đề tiếng Việt (`subtitle_vi` ghi vào `.srt`) và `mood` (`idle`, `thinking`, `hype`, `panic`, `smug`, `salty`, `ko`); khi bật `--no-llm`, lấy câu thoại offline từ `SpeechPacer`.
4. **An toàn tuyệt đối & Đồng bộ ngữ cảnh**:
   - Kết quả từ LLM luôn được chuẩn hóa (`_match_legal_action`) đối chiếu `legal_actions`; `ShowdownGame.step()` không phạt switch-loop sau forced-switch.
   - Sau khi quyết định xong, `main.py` / `eval_battles.py` gọi `game.set_tactical_context(...)` để đưa danh sách `win_con`, `sack` mới nhất xuống cho Tầng 1 bảo vệ ở lượt kế tiếp mà không tạo phụ thuộc `poke-env`.

---

## 2. Workflow một trận đấu & Tự học Deep RL (Battle & RL Lifecycle)

```mermaid
flowchart LR
    A["Trận mới (battle_tag mới)"] -->|"start_episode()"| B["Reset trí nhớ ngắn hạn<br/>(team_plan, session_turns, history)"]
    B --> C["Đấu từng lượt<br/>(Smart Router + lưu rl_trajectory)"]
    C -->|"obs.done == True"| D["Cuối trận: BattleStatsStore<br/>Ghi W/L vào saves/knowledge.db"]
    D --> E{"Bật --rl-train?"}
    E -->|"Không"| F["Xong trận & reset()"]
    E -->|"Có"| G["TacticalNeuralPolicy.record_episode()<br/>(Discounted Return + Replay Buffer)"]
    G --> H{"Win-Rate cửa sổ 20 trận<br/>tụt > 15% so với BestWR?"}
    H -->|"Không"| I["PPO-Clip update & lưu saves/tactical_nn.pt"]
    H -->|"Có"| J["Auto-Rollback về best_state_dict"]
```

**Ý nghĩa thực tế của cơ chế này:**
- **1 trận = 1 session độc lập**: Hết trận là xóa trí nhớ ngắn hạn (`team_plan`, `session_turns`, `history`), không bị lẫn Pokémon của trận trước.
- **Deep RL học trên nền cố định**: Trong suốt trận (kể cả khi LLM ra quyết định ở lượt bước ngoặt), `ShowdownGame` ghi lại `(features, base_scores, chosen_idx, old_log_prob)`. Cuối trận, nếu bật `--rl-train` (hoặc `--rl-only`), `TacticalNeuralPolicy` cập nhật bằng PPO-Clip trên Replay Buffer và tự rollback về `best_state_dict` nếu tỷ lệ thắng tụt ngưỡng an toàn.
- **Thống kê trận gọn nhẹ**: `BattleStatsStore` (`saves/knowledge.db`) chỉ lưu kết quả thắng/thua/tổng trận để hiển thị HUD và theo dõi tiến độ.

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
    T2 -->|"8/8 DoD gates PASS"| T3["3. Full Eval 20 trận<br/>(eval_battles.py --battles 20 --verify)"]
    T3 -->|"Đo Win-Rate, Latency, Fallback"| T4["4. Kiểm tra độc lập<br/>(verify_agent.py --trace ...)"]
```

Chi tiết ngưỡng 8 cổng kiểm tra DoD xem tại [dod-ai-agent.md](dod-ai-agent.md).
