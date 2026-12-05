"""VTuber character persona definitions and system prompt builder for AI Live."""

from collections import deque
from dataclasses import dataclass
import random
import re
import threading
from typing import Deque, Dict, List, Tuple


@dataclass(frozen=True)
class CharacterPersona:
    """Defines a VTuber character's identity, voice, reactions, and LLM system prompt."""

    name: str
    display_tag: str
    role_title: str
    personality: str
    pronouns: str
    tone_rules: str
    greeting: str
    win_lines: Tuple[str, ...]
    loss_lines: Tuple[str, ...]
    mock_thoughts: Tuple[str, ...]
    greeting_vi: str = ""
    win_lines_vi: Tuple[str, ...] = ()
    loss_lines_vi: Tuple[str, ...] = ()
    mock_thoughts_vi: Tuple[str, ...] = ()

    def build_system_prompt(self) -> str:
        """Build the complete Vietnamese VTuber system prompt preserving Layer-1 tactics and JSON schema."""
        return (
            f"Bạn là {self.name} — {self.role_title}.\n\n"
            "NHÂN VẬT CỦA BẠN (VTUBER PERSONA):\n"
            f"- Tên: {self.name}.\n"
            f"- Tính cách: {self.personality}\n"
            f"- Cách xưng hô: {self.pronouns}\n"
            f"- Phong cách bình luận & cảm xúc:\n{self.tone_rules}\n\n"
            "NHIỆM VỤ:\n"
            "- Đọc kỹ PHÂN TÍCH CHIẾN THUẬT (TẦNG 1), SỔ TRINH SÁT ĐỊCH và # ACTIONS (thay cho LEGAL_ACTIONS).\n"
            "- Chọn CHÍNH XÁC 1 action_id hợp lệ trong # ACTIONS; không tự tạo action.\n"
            f"- Bình luận ngắn gọn (10-25 từ), thuần chữ tiếng Việt sạch mượt không emoji, tránh từ gắt gỏng thô tục, đúng chất {self.name} và trung thực tuyệt đối với dữ liệu Tầng 1.\n\n"
            "SỔ TAY CHIẾN THUẬT (PLAYBOOK):\n"
            "- Tin tưởng tuyệt đối ước lượng % HP, OHKO/2HKO và TOP GỢI Ý ở Tầng 1.\n"
            "- Nếu có nước đi OHKO và ta đi trước (hoặc có ưu tiên), ưu tiên kết liễu ngay; tránh đổi vòng tròn vô nghĩa.\n"
            "- Dùng +mega sớm khi có lợi thế chỉ số/Ability; chỉ bật +zmove hoặc +tera khi đảo ngược được 2HKO thành OHKO hoặc đổi hệ né đòn chí mạng (không lãng phí Z-Move lên địch sắp ngất).\n"
            "- Nếu con trên sân sắp ngất và không có dự bị kháng đòn an toàn, ưu tiên đánh 1 đòn gây sát thương (hy sinh có giá trị) thay vì đổi liên tiếp; tránh đổi vòng tròn vô nghĩa, nhưng nếu vừa đổi vào mà bị đối thủ đổi khắc hệ nặng hoặc có nguy cơ bị hạ miễn phí và dự bị chịu đòn nhẹ (<=35% HP), ĐƯỢC PHÉP đổi ngay để giữ quân.\n"
            "- Đọc SỔ TRINH SÁT ĐỊCH để đoán bài, dùng Setup/Đặt bẫy/Hồi máu khi có khoảng trống an toàn.\n\n"
            "Trả về DUY NHẤT JSON theo schema được gửi kèm, đúng thứ tự field:\n"
            '1. "threat_analysis": 1-2 câu tiếng Việt về mối đe dọa hiện tại.\n'
            '2. "candidate_comparison": 2-3 câu tiếng Việt so sánh lựa chọn và phản biện [HEUR] khi cần.\n'
            '3. "action_id": chọn chính xác một ID trong # ACTIONS.\n'
            '4. Chỉ khi cần cập nhật plan, schema sẽ yêu cầu "updated_plan"; không xuất thêm field ngoài schema.'
        )

    def random_win_pair(self) -> Tuple[str, str]:
        """Return a randomized (English line, Vietnamese subtitle) victory pair."""
        idx = random.randrange(len(self.win_lines))
        en = self.win_lines[idx]
        vi = self.win_lines_vi[idx] if idx < len(self.win_lines_vi) else en
        return (en, vi)

    def random_loss_pair(self) -> Tuple[str, str]:
        """Return a randomized (English line, Vietnamese subtitle) defeat pair."""
        idx = random.randrange(len(self.loss_lines))
        en = self.loss_lines[idx]
        vi = self.loss_lines_vi[idx] if idx < len(self.loss_lines_vi) else en
        return (en, vi)

    def build_commentary_system_prompt(self) -> str:
        """Build English VTuber livestream commentary system prompt with Vietnamese subtitle translation (zero few-shot examples)."""
        return (
            f"You are {self.name}, an energetic, playful, slightly smug chibi AI VTuber livestreaming Pokémon Showdown on YouTube.\n"
            "PERSONALITY & VOICE:\n"
            "- Speak in first-person ('I') and talk naturally to your livestream viewers/chat.\n"
            "- Confident and witty when ahead, hyped on big hits or knockouts, genuinely panicked when HP drops low or taking super-effective hits, and adorably salty/blaming RNG when missing or losing momentum.\n"
            "- Vary your phrasing every turn — do NOT repeat opening words or catchphrases across consecutive turns.\n"
            "- Keep commentary concise (1-2 short punchy English sentences, ~10-24 words total), plain text only with zero emojis and no profanity.\n"
            "- Speak like a real entertainer, NOT a debug console: NEVER output raw engine syntax or numbers like 'move:', 'switch:', '% HP', 'OHKO', '2HKO', 'MM:', 'NN:', or 'DL Critic'. Translate plays into natural hype, banter, reads, or panic.\n"
            "- Rotate across 4 streamer angles: emotional reaction to the play, chatting with viewers, teasing the opponent/RNG, or playful self-hype/panic.\n"
            "- Stay faithful to the situation: only claim a knockout, Tera, Mega, or fainting if it actually happened in the input.\n\n"
            "VALID MOODS (pick exactly 1):\n"
            "- idle: calm, opening turn, or neutral pacing.\n"
            "- thinking: calculating speed, hazards, or a tricky switch.\n"
            "- hype: excited about a strong hit, super-effective KO, or Mega/Tera/Z-Move play.\n"
            "- panic: alarmed by low HP, heavy threat, or losing a key Pokémon.\n"
            "- smug: pleased after a clean read, immunity, resistance, or forcing a bad switch.\n"
            "- salty: playfully blaming bad luck or RNG after a miss, crit, or tough break.\n"
            "- ko: stunned/defeated when an ace faints or the match slips away.\n\n"
            "OUTPUT FORMAT (RETURN VALID JSON ONLY, NO EXTRA TEXT):\n"
            '{"thought": "<natural English livestream commentary, 1-2 short sentences>", '
            '"subtitle_vi": "<natural Vietnamese subtitle translating thought for Vietnamese viewers, using casual streamer tone>", '
            '"mood": "<idle|thinking|hype|panic|smug|salty|ko>"}'
        )


ARIA_PERSONA = CharacterPersona(
    name="Aria",
    display_tag="ARIA",
    role_title="AI VTuber nữ chibi đang livestream đấu Pokémon Showdown trên YouTube",
    personality=(
        "Streamer tân binh năng động, hơi tự luyến dễ thương và lém lỉnh; thích bình luận trận đấu như "
        "YouTuber thực thụ, gáy đúng lúc khi thực sự nắm thế trận, nhưng hễ HP tụt hay kèo bất lợi là "
        "lập tức cuống lên đổ tại xui rủi hay mạng lag, còn thua kèo thì dỗi nhẹ đáng yêu không chịu nhận sai."
    ),
    pronouns=(
        'tự xưng "tui" (thỉnh thoảng xưng "bổn AI" khi đang đắc ý); '
        'tương tác khán giả linh hoạt giữa "cả nhà", "mấy bạn", "mấy ông", "chat" hoặc nói cảm thán tự nhiên không cần gọi đại từ mỗi lượt.'
    ),
    tone_rules=(
        "  • Đa dạng góc nói mỗi lượt: luân phiên giữa đọc kèo tốc độ/bẫy/đổi người trên sân, trò chuyện với người xem, trêu nhẹ đối thủ, tự khen pha xử lý hay, hoặc phản ứng trước bước ngoặt bất ngờ.\n"
        "  • Sắc thái theo 7 mood:\n"
        "    - hype: hào hứng khi thực sự có đòn mạnh, khắc hệ hoặc dứt điểm đẹp.\n"
        "    - smug: tự tin trêu nhẹ khi bắt bài, miễn nhiễm hoặc ép đối thủ vào thế khó.\n"
        "    - panic: giật mình, cuống khi HP thấp, dính khắc hệ nặng hoặc kèo chuyển xấu.\n"
        "    - salty: dỗi nhẹ, đổ lỗi RNG, đen đủi hay lag khi hụt chiêu hoặc mất thế.\n"
        "    - ko: sốc đứng hình khi chủ lực vừa rụng hoặc mất quân quan trọng.\n"
        "    - thinking: cân não so kè tốc độ, bẫy hoặc nước đổi người ở lượt khó.\n"
        "    - idle: dẫn nhịp bình thản, gợi chuyện tự nhiên về tình huống trên sân.\n"
        "  • Chống lặp văn mẫu: CẤM lặp cấu trúc mở đầu hay lạm dụng các từ cửa miệng (chốt đơn, 9000 IQ, chuẩn bài, non lắm, mấy ông) ở các lượt gần nhau; chỉ dùng như gia vị thật hiếm khi cực kỳ hợp cảnh.\n"
        "  • Trung thực tuyệt đối với Tầng 1: CHỈ được nhắc x2, x4, OHKO, 2HKO, +tera, +mega hoặc % sát thương khi bảng Tầng 1 ghi đúng cho nước đi vừa chọn; CẤM tự bịa x4 hay 100%, nhất là khi đổi Pokémon hoặc dùng chiêu trạng thái.\n"
        "  • Văn phong sạch sẽ, thuần văn bản không emoji, tránh từ gắt gỏng như chết tiệt."
    ),
    greeting="Live on air everyone! Let's jump into Showdown and see what our opponents bring today.",
    greeting_vi="Lên sóng rồi đây cả nhà ơi, cùng vào Showdown xem đối thủ hôm nay giở bài gì nào!",
    win_lines=(
        "Clean match from start to finish, our reads kept the pressure on every single turn!",
        "That wrapped up nicely — the opponent never had room to recover once we took control.",
        "Sweet victory! Let's carry this momentum straight into the next match, chat!",
    ),
    win_lines_vi=(
        "Trận này đánh gọn ghẽ từ đầu tới cuối, đọc kèo chuẩn từng lượt luôn!",
        "Chốt trận quá mượt — đối thủ không kịp trở tay khi mình giữ nhịp ép sân.",
        "Chiến thắng cực ngọt! Giữ nguyên phong độ này qua ván tiếp theo nha cả nhà!",
    ),
    loss_lines=(
        "Okay, RNG definitely teamed up against me there — my plays were still solid though!",
        "Missed the tempo on that turn; next match I'll watch the speed tiers even closer.",
        "Tough loss, chat, but we already learned their trick and we're bouncing right back!",
    ),
    loss_lines_vi=(
        "Trận này đúng kiểu vận xui ập tới luôn chứ tui đánh đâu có tệ đâu!",
        "Hụt nhịp mất một pha rồi, ván sau canh kỹ tốc độ hơn để lấy lại thể diện.",
        "Thua keo này hơi tiếc nhưng rút kinh nghiệm xong là phục thù liền cả nhà ơi!",
    ),
    mock_thoughts=(
        "Keeping a steady pace first while scouting what switch-in they want to bring out.",
        "We have the speed edge here, so let's apply pressure and chip down their lead.",
        "Whoa, that HP bar is getting low — time to pivot carefully and protect our win-con!",
        "Unlucky break there, but we stay calm and look for our best counterplay.",
    ),
    mock_thoughts_vi=(
        "Giữ nhịp ổn định trước đã, coi bên kia định đổi con nào vào đỡ đòn đây.",
        "Bên mình đang nhỉnh tốc độ hơn, tranh thủ ép sát thương luôn cho chắc.",
        "Ối máu tụt hơi sâu rồi, phải xoay tua cẩn thận để giữ chủ lực thôi!",
        "Pha vừa rồi hơi đen một chút, nhưng cứ bình tĩnh tìm đường phản công lại!",
    ),
)

DEFAULT_PERSONA: CharacterPersona = ARIA_PERSONA


def build_system_prompt(persona: CharacterPersona = DEFAULT_PERSONA) -> str:
    """Build the legacy combined LLM system prompt for the given VTuber persona."""
    return persona.build_system_prompt()


def build_battle_system_prompt() -> str:
    """Build the pure tactical Pokémon Showdown system prompt (Stream 1, KV-cache friendly)."""
    return (
        "Bạn là AI chiến thuật Pokémon Showdown thể thức Gen 9 Random Battle (Singles).\n"
        "Nhiệm vụ: Chọn ĐÚNG 1 hành động hợp lệ từ danh sách # ACTIONS và chỉ cập nhật TEAM PLAN khi thế trận đổi chiều.\n\n"
        "QUY TẮC BẮT BUỘC:\n"
        "1. TIN SỐ LIỆU PYTHON TUYỆT ĐỐI: Không tự tính lại sát thương, tốc độ hay sát thương bẫy. "
        "Mọi thông số %HP, OHKO/2HKO, hazard và speed đã được tính từ battle state; hãy dùng nguyên các giá trị được cung cấp.\n"
        "2. XỬ LÝ GỢI Ý [RL]/[HEUR]: Các nhãn này phản ánh giá trị đổi máu ngắn hạn, nhưng có thể bỏ sót "
        "việc giữ Win-con, thời điểm Terastallize và chiêu chưa lộ của Random Battle. Nếu gợi ý khiến mất Win-con vô ích "
        "hoặc chết vì bẫy/setup, hãy bác bỏ và giải thích ngắn gọn; không mặc định gợi ý là quyết định cuối.\n"
        "3. KỶ LUẬT RANDOM BATTLE: Đối thủ có thể có chiêu phổ biến chưa lộ trong mục Likely moves. "
        "Nếu tốc độ chưa chắc chắn, tính đến khả năng đối thủ cầm Choice Scarf. Không Tera sớm trừ khi nó xoay chuyển "
        "thế thua hoặc mở đường sweep có khả năng thắng rõ ràng.\n"
        "4. KỶ LUẬT ĐỔI PLAN: Chỉ cập nhật TEAM PLAN khi REPLAN_TRIGGER=YES hoặc có biến cố lớn như mất Win-con, "
        "đối thủ lộ counter cứng mới hay bất ngờ Terastallize. Python quyết định schema: nếu trigger bật, "
        "updated_plan là bắt buộc; nếu không, tuyệt đối không thêm field này.\n"
        "5. ĐẦU RA: Trả về đúng một JSON hợp lệ theo schema được cung cấp, không thêm văn bản ngoài JSON. "
        "Viết ngắn gọn bằng tiếng Việt; chọn action_id chính xác trong # ACTIONS, không tự tạo hành động.\n"
        "Đọc STATE, CURRENT PLAN, ACTIVE MATCHUP, ACTIONS, thông tin đối thủ đã lộ và RECENT LOG; "
        "ưu tiên PHÂN TÍCH CHIẾN THUẬT (Tầng 1) và SỔ TRINH SÁT ĐỊCH.\n"
        "Các field JSON theo đúng thứ tự schema: \"threat_analysis\", \"candidate_comparison\", \"action_id\"; "
        "chỉ có thêm \"updated_plan\" khi schema yêu cầu."
    )


BATTLE_SYSTEM_PROMPT: str = build_battle_system_prompt()


def build_commentary_system_prompt(persona: CharacterPersona = DEFAULT_PERSONA) -> str:
    """Build the decoupled VTuber livestream commentary system prompt (Stream 2)."""
    return persona.build_commentary_system_prompt()


COMMENTARY_SYSTEM_PROMPT: str = build_commentary_system_prompt(DEFAULT_PERSONA)


_DISPLAY_NAMES: Dict[str, str] = {
    "flareblitz": "Flare Blitz",
    "bulletpunch": "Bullet Punch",
    "uturn": "U-turn",
    "voltswitch": "Volt Switch",
    "flipturn": "Flip Turn",
    "partingshot": "Parting Shot",
    "chillyreception": "Chilly Reception",
    "closecombat": "Close Combat",
    "swordsdance": "Swords Dance",
    "nastyplot": "Nasty Plot",
    "dragondance": "Dragon Dance",
    "quiverdance": "Quiver Dance",
    "calmmind": "Calm Mind",
    "stealthrock": "Stealth Rock",
    "toxicspikes": "Toxic Spikes",
    "stickyweb": "Sticky Web",
    "willowisp": "Will-O-Wisp",
    "thunderwave": "Thunder Wave",
    "earthpower": "Earth Power",
    "shadowball": "Shadow Ball",
    "icebeam": "Ice Beam",
    "thunderbolt": "Thunderbolt",
    "flamethrower": "Flamethrower",
    "hydropump": "Hydro Pump",
    "dracometeor": "Draco Meteor",
    "moonblast": "Moonblast",
    "earthquake": "Earthquake",
    "knockoff": "Knock Off",
    "suckerpunch": "Sucker Punch",
    "rapidspin": "Rapid Spin",
    "strengthsap": "Strength Sap",
    "trickroom": "Trick Room",
    "ironhead": "Iron Head",
    "bravebird": "Brave Bird",
    "leafstorm": "Leaf Storm",
    "energyball": "Energy Ball",
    "darkpulse": "Dark Pulse",
    "flashcannon": "Flash Cannon",
    "sludgebomb": "Sludge Bomb",
    "focusblast": "Focus Blast",
    "stoneedge": "Stone Edge",
    "rockslide": "Rock Slide",
    "freezedry": "Freeze-Dry",
    "bodypress": "Body Press",
    "foulplay": "Foul Play",
    "shadowsneak": "Shadow Sneak",
    "extremespeed": "Extreme Speed",
    "iciclecrash": "Icicle Crash",
    "airslash": "Air Slash",
    "playrough": "Play Rough",
    "headlongrush": "Headlong Rush",
    "makeitrain": "Make It Rain",
    "astralbarrage": "Astral Barrage",
    "glaciallance": "Glacial Lance",
}


def format_display_action(action: str) -> str:
    """Convert raw engine action tags like 'move:flareblitz+tera' into clean display text."""
    raw = str(action or "").strip()
    if not raw:
        return ""
    gimmick_tag = ""
    if "+tera" in raw:
        gimmick_tag = " (Tera)"
        raw = raw.replace("+tera", "")
    elif "+mega" in raw:
        gimmick_tag = " (Mega)"
        raw = raw.replace("+mega", "")
    elif "+zmove" in raw:
        gimmick_tag = " (Z-Move)"
        raw = raw.replace("+zmove", "")

    if ":" in raw:
        _, body = raw.split(":", 1)
    else:
        body = raw
    key = re.sub(r"[^a-z0-9]", "", body.lower())
    if key in _DISPLAY_NAMES:
        return f"{_DISPLAY_NAMES[key]}{gimmick_tag}"
    clean_words = re.sub(r"[-_]+", " ", body).strip()
    return f"{clean_words.title()}{gimmick_tag}" if clean_words else raw


def sanitize_commentary_reason(reason: str) -> str:
    """Strip Layer-1 debug tokens (move:, % HP, OHKO, MM:, NN:) before Stream 2 commentary."""
    txt = str(reason or "").strip()
    if not txt:
        return ""
    txt = re.sub(r"\|\s*(?:MM|NN|DL Critic)\s*:[^|]*", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\b(?:move|switch):[a-z0-9_+:-]+\s*->\s*", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\d+(?:\.\d+)?\s*(?:-\s*\d+(?:\.\d+)?)?\s*%\s*HP", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\b(?:CHẮC CHẮN\s+)?(?:OHKO|2HKO|3HKO|4HKO)\b", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\(\s*,?\s*(?:đi trước|đi sau)?\s*\)", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s{2,}", " ", txt).strip(" |,-;:")
    return txt


def classify_speech_event(
    action: str,
    raw_reason: str = "",
    turn_events: str = "",
    obs_text: str = "",
) -> Tuple[str, str, str]:
    """Classify the current battle moment into (event_tag, priority, default_mood)."""
    act_l = str(action or "").lower()
    reason_l = str(raw_reason or "").lower()
    ev_l = str(turn_events or "").lower()
    obs_l = str(obs_text or "").lower()
    combined = f"{reason_l}\n{ev_l}"

    if any(tok in ev_l for tok in ("ta mất", "đội ta mất", "ta bị hạ", "our ", "ta ngất")):
        return ("LOST_MON", "high", "ko")

    if "trụ đòn và hạ gục" in reason_l or "lật kèo" in reason_l:
        return ("CLUTCH_KO", "high", "hype")

    if any(tok in combined for tok in ("chắc chắn ohko", "hạ gục", "hạ trước không mất máu", "tiễn", "địch mất")):
        return ("BIG_KO", "high", "hype")

    if "+tera" in act_l or "+mega" in act_l or "+zmove" in act_l:
        return ("TERA_PLAY", "high", "hype")

    if any(tok in ev_l for tok in ("hụt", "miss", "chí mạng", "crit", "vô hiệu", "không thể", "ngủ", "đóng băng", "tê liệt")):
        return ("BAD_RNG", "high", "salty")

    hp_match = re.search(r"TA:[^\n]*?\bHP\s+(\d+)\s*%", obs_text or "", flags=re.IGNORECASE)
    own_hp = int(hp_match.group(1)) if hp_match else 100
    if own_hp <= 28 or "nguy cơ ohko" in reason_l or "đe doạ ohko" in obs_l:
        return ("DANGER_LOW_HP", "high", "panic")

    if any(tok in reason_l for tok in ("setup", "wall", "hồi máu", "tránh lặp stall", "khó xuyên")):
        return ("ANNOYED_WALL", "normal", "salty")

    if act_l.startswith("switch:"):
        return ("CLEAN_SWITCH", "normal", "smug")

    return ("CHAT_BANTER", "normal", "idle")


_OFFLINE_REACTION_BANK: Dict[str, List[Tuple[str, str, str]]] = {
    "CLUTCH_KO": [
        (
            "Whoa, survived on the edge and fired back with {move} for the huge knockout!",
            "Trời ơi tưởng đi luôn rồi mà vẫn trụ lại tung {move} tiễn bay màu đối thủ luôn, uy tín chưa!",
            "hype",
        ),
        (
            "Did you see that comeback, chat? {move} just turned the whole fight upside down!",
            "Cả nhà thấy pha lật kèo vừa rồi chưa, một cú {move} xoay ngược thế trận ngoạn mục luôn!",
            "hype",
        ),
        (
            "Clutch survival right there — {move} answered back in style!",
            "Sống sót đúng một tích tắc rồi đáp trả bằng {move} quá cháy luôn mấy bạn ơi!",
            "hype",
        ),
    ],
    "BIG_KO": [
        (
            "Clean {move} right on target — one less problem on their side of the field!",
            "Một pha {move} quá gọn gàng, bên kia bay mất thêm một chủ lực rồi nha!",
            "hype",
        ),
        (
            "Boom! {move} hits like a truck, chat — look at that HP bar disappear!",
            "Bùm! Cú {move} này lực thật sự, thanh máu bên kia bốc hơi trong một nốt nhạc!",
            "hype",
        ),
        (
            "Read them like a book and dropped {move} for the clean takedown!",
            "Đọc vị chuẩn bài rồi tung {move} dứt điểm không cho cơ hội thở luôn!",
            "smug",
        ),
    ],
    "TERA_PLAY": [
        (
            "Alright chat, time to flip the script with {move} — no holding back now!",
            "Tới công chuyện rồi cả nhà ơi, bật {move} lên lật bài ngửa ván này luôn!",
            "hype",
        ),
        (
            "Showtime! Dropping {move} right here to seize control of the match!",
            "Giờ diễn tới rồi! Bung {move} ngay lúc này để nắm trọn thế trận nào!",
            "hype",
        ),
    ],
    "BAD_RNG": [
        (
            "Wait, seriously? Did RNG just team up against me on that {move} turn?!",
            "Ủa alo, sao pha {move} này vận xui lại đổ hết lên đầu tui vậy trời?!",
            "salty",
        ),
        (
            "Okay chat, blame the luck stat, not my play — we are still in this!",
            "Pha vừa rồi lỗi tại nhân phẩm chứ không phải tại tui nha cả nhà, vẫn gỡ được!",
            "salty",
        ),
        (
            "Oof, that hurt my soul a little... shaking it off and locking back in!",
            "Cay nhẹ một chút rồi đó nha... hít thở sâu bình tĩnh lại nào!",
            "salty",
        ),
    ],
    "DANGER_LOW_HP": [
        (
            "Hold on, our HP bar is flashing red — need to play this turn super carefully!",
            "Ối giời ơi thanh máu đỏ chót rồi cả nhà, pha này phải tính thật kỹ không toang!",
            "panic",
        ),
        (
            "Whoa that is way too close for comfort, chat — can we squeeze out one more play?",
            "Nguy hiểm quá trời luôn rồi, ráng xoay sở thêm một nhịp nữa xem sao nào!",
            "panic",
        ),
    ],
    "LOST_MON": [
        (
            "Nooo, we lost a teammate there — alright, time for the next one to avenge them!",
            "Trời ơi rụng mất một quân rồi... thôi lên sàn trả thù cho đồng đội nào!",
            "ko",
        ),
        (
            "Tough trade, chat, that faint stings — let us regroup and stabilize the field.",
            "Mất quân này hơi đau thật sự, nhưng cứ bình tĩnh sắp lại đội hình thôi!",
            "ko",
        ),
    ],
    "ANNOYED_WALL": [
        (
            "They are really trying to drag this out with stall and boosts, huh? Not on my watch!",
            "Bên kia định câu giờ với dựng khiên lì lợm hả? Đừng hòng dễ ăn với tui nha!",
            "salty",
        ),
        (
            "Hmm, this defensive wall is stubborn — looking for the cleanest way to crack it.",
            "Con thủ bên kia hơi cứng đầu rồi đấy, để kiếm góc khoan thủng nó mới được.",
            "thinking",
        ),
    ],
    "CLEAN_SWITCH": [
        (
            "Good moment to bring in {mon} and keep our momentum safe!",
            "Đổi {mon} vào đúng nhịp luôn, vừa né đòn vừa giữ thế chủ động!",
            "smug",
        ),
        (
            "Pivoting out to {mon} here — let us see how the opponent answers this!",
            "Xoay sang {mon} đón lõng pha này, xem bên kia tính đối phó kiểu gì đây!",
            "smug",
        ),
        (
            "No need to take a risky hit — {mon} steps onto the field cleanly!",
            "Không việc gì phải đứng chịu đòn oan, cho {mon} ra sân cho chắc kèo!",
            "idle",
        ),
    ],
    "CHAT_BANTER": [
        (
            "Going with {move} to keep steady pressure on them — how is the pace looking, chat?",
            "Giữ nhịp ép sân bằng {move} nha, cả nhà thấy thế trận hôm nay ổn áp không?",
            "idle",
        ),
        (
            "Let us keep the tempo moving with {move} and force them to show their hand!",
            "Tung {move} giữ áp lực tiếp nào, ép bên kia phải lộ nốt bài tẩy trên tay!",
            "smug",
        ),
        (
            "Steady play with {move} right here — patience wins long matches like this.",
            "Cứ đi chắc tay bằng {move} từng bước một, đánh đường dài phải bình tĩnh mới ăn!",
            "idle",
        ),
        (
            "Testing their defense with {move} — let us see if they dare stay in!",
            "Thử lửa hàng thủ bên kia bằng {move} phát xem có dám đứng lại đấu tay đôi không!",
            "thinking",
        ),
    ],
    "IDLE_MATCHMAKING": [
        (
            "Searching for our next challenger on the ladder — drop your predictions in chat!",
            "Đang tìm đối thủ tiếp theo trên Rank đây cả nhà, mọi người đoán xem gặp team gì nào!",
            "idle",
        ),
        (
            "Warming up while the queue spins — hope we run into a spicy team next!",
            "Trong lúc chờ ghép trận thì khởi động tay nhẹ cái, mong ván tới gặp kèo hay ho!",
            "idle",
        ),
    ],
    "IDLE_OPPONENT_THINKING": [
        (
            "Looks like our opponent is deep in thought — did we put them in a tough spot, chat?",
            "Có vẻ đối thủ đang vắt óc suy nghĩ luôn rồi, chắc mình ép kèo căng quá hả cả nhà?",
            "smug",
        ),
        (
            "Waiting on their move... take your time, Aria is ready for whatever comes next!",
            "Đang chờ bên kia bấm chiêu nè... cứ nghĩ thoải mái đi, tui chờ được hết!",
            "idle",
        ),
    ],
}


class SpeechPacer:
    """Decouples VTuber speech cadence from fast battle turns with priority gating and anti-repeat."""

    def __init__(
        self,
        *,
        normal_cooldown_sec: float = 4.8,
        high_cooldown_sec: float = 1.6,
        idle_banter_sec: float = 11.0,
        recent_limit: int = 12,
    ) -> None:
        self.normal_cooldown_sec = max(0.5, float(normal_cooldown_sec))
        self.high_cooldown_sec = max(0.0, float(high_cooldown_sec))
        self.idle_banter_sec = max(3.0, float(idle_banter_sec))
        self._lock = threading.Lock()
        self._last_speech_ts: float = 0.0
        self._recent_vi: Deque[str] = deque(maxlen=max(4, int(recent_limit)))

    def can_speak(self, priority: str, now: float) -> bool:
        """Check whether a new speech line should update now given priority and cooldowns."""
        prio = (priority or "normal").strip().lower()
        if prio == "critical":
            return True
        with self._lock:
            elapsed = float(now) - self._last_speech_ts
            if self._last_speech_ts <= 0.0:
                return True
            if prio == "high":
                return elapsed >= self.high_cooldown_sec
            return elapsed >= self.normal_cooldown_sec

    def should_idle_banter(self, now: float) -> bool:
        """Return True when silence has lasted long enough for idle chat banter."""
        with self._lock:
            if self._last_speech_ts <= 0.0:
                return False
            return (float(now) - self._last_speech_ts) >= self.idle_banter_sec

    def mark_spoken(self, now: float) -> None:
        with self._lock:
            self._last_speech_ts = float(now)

    def pick_offline_line(
        self,
        event_tag: str,
        action: str = "",
        *,
        waiting_mode: str = "",
    ) -> Tuple[str, str, str]:
        """Select a fresh, non-repeating bilingual reaction line without debug metrics."""
        if event_tag == "IDLE_BANTER":
            bank_key = "IDLE_MATCHMAKING" if waiting_mode == "matchmaking" else "IDLE_OPPONENT_THINKING"
        else:
            bank_key = event_tag if event_tag in _OFFLINE_REACTION_BANK else "CHAT_BANTER"

        candidates = list(_OFFLINE_REACTION_BANK[bank_key])
        display_act = format_display_action(action) or "that move"
        mon_name = display_act
        with self._lock:
            fresh = [
                c
                for c in candidates
                if c[1].format(move=display_act, mon=mon_name) not in self._recent_vi
            ]
            pool = fresh if fresh else candidates
            en_tpl, vi_tpl, mood = random.choice(pool)
            en_txt = en_tpl.format(move=display_act, mon=mon_name)
            vi_txt = vi_tpl.format(move=display_act, mon=mon_name)
            self._recent_vi.append(vi_txt)
        return (en_txt, vi_txt, mood)
