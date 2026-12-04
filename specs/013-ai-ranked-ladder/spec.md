# Feature Specification: AI Ranked Ladder Mode & Clean Showdown Stage

**Feature Branch**: `013-ai-ranked-ladder`

**Created**: 2026-12-04

**Status**: Implemented (đã qua `compileall`, `tests/test_core.py`, `tests/test_preview_broadcast.py`, và `tests/test_ranked_ladder.py`)

**Input**: Triển khai chức năng đấu Rank (Ladder) cho AI trên máy chủ Pokémon Showdown chính thức (và hỗ trợ trỏ về server local để kiểm thử), hỗ trợ cả Singles Random Battle lẫn thể thức dùng đội hình cố định đọc từ tệp, bảo đảm an toàn vận hành khi đấu người thật (bảo vệ Turn Timer, nghỉ giữa trận, không tương tác chat, giới hạn số trận/phiên), giữ khung nhúng trận đấu Showdown tự nhiên không thêm widget Rank/ELO trên HUD, đồng thời xóa bỏ lớp phủ thông báo chiến thắng/kết quả đè lên khung trận đấu trên Web Studio HUD.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Đấu Rank (Ladder) trên Pokémon Showdown chính thức và server local (Priority: P1)

Là người vận hành AI livestream, tôi muốn bật chế độ đấu Rank (Ladder) để AI tự động đăng nhập tài khoản hợp lệ, vào hàng chờ tìm trận với người chơi thật trên máy chủ Pokémon Showdown chính thức, đồng thời vẫn có thể trỏ sang máy chủ Showdown cục bộ khi cần kiểm thử mà không làm lộ mật khẩu hay thông tin đăng nhập.

**Why this priority**: Đây là năng lực cốt lõi để AI tham gia đấu hạng thực tế thay vì chỉ đấu với bot cục bộ hoặc nhận thách đấu thụ động.

**Independent Test**: Khởi chạy hệ thống ở chế độ đấu Rank với tài khoản thử nghiệm trên máy chủ local hoặc chính thức; quan sát AI đăng nhập thành công, gửi yêu cầu tìm trận vào hàng chờ ladder, ghép cặp vào trận đấu hoàn chỉnh và không in mật khẩu ra bất kỳ đầu ra nào.

**Acceptance Scenarios**:

1. **Given** người dùng cấu hình chế độ đấu Rank với tên đăng nhập, mật khẩu hợp lệ và địa chỉ máy chủ Pokémon Showdown chính thức, **When** khởi chạy phiên phát sóng, **Then** hệ thống xác thực tài khoản thành công, tự động đưa AI vào hàng chờ tìm trận của thể thức đã chọn và bắt đầu thi đấu ngay khi ghép được đối thủ.
2. **Given** người dùng cấu hình chế độ đấu Rank nhưng trỏ địa chỉ máy chủ về môi trường Showdown cục bộ, **When** khởi chạy phiên kiểm thử, **Then** hệ thống vẫn thực hiện quy trình ghép trận ladder tương ứng trên máy chủ cục bộ mà không cần thay đổi luồng điều khiển chính.
3. **Given** người dùng đã khai báo mật khẩu tài khoản trong cấu hình môi trường, **When** hệ thống ghi nhật ký khởi động, nhật ký suy luận hoặc cập nhật trạng thái phát sóng, **Then** mật khẩu và mã xác thực không bao giờ xuất hiện dưới dạng văn bản rõ trong console, tệp log hay giao diện hiển thị.

---

### User Story 2 - Hỗ trợ cả Singles Random Battle lẫn Format dùng đội hình cố định (Priority: P1)

Là người vận hành AI, tôi muốn AI có thể leo rank ở cả thể thức Singles ngẫu nhiên (không cần chuẩn bị đội hình) lẫn các thể thức Singles dùng đội hình tự xây dựng (nạp đội hình từ tệp văn bản chuẩn Showdown/Pokepaste), bao gồm cả việc chọn Pokémon mở màn khi vào trận nếu thể thức có bước Team Preview.

**Why this priority**: Người dùng yêu cầu rõ hỗ trợ song song hai nhóm thể thức Singles phổ biến nhất trên Ladder; thiếu nạp đội hình hoặc thiếu xử lý Team Preview sẽ khiến AI không thể đấu các format như OU/UU.

**Independent Test**: Chạy thử một lượt với thể thức ngẫu nhiên (không truyền tệp đội hình) và một lượt với thể thức đội hình cố định (truyền tệp đội hình chuẩn); kiểm tra việc kiểm định tệp đội hình khi khởi động và khả năng qua bước chọn đội hình đầu trận.

**Acceptance Scenarios**:

1. **Given** thể thức được chọn là Singles ngẫu nhiên (ví dụ `gen9randombattle`) và không cấu hình tệp đội hình, **When** bắt đầu đấu Rank, **Then** hệ thống tự động tìm trận ngay mà không yêu cầu người dùng nạp đội hình.
2. **Given** thể thức được chọn yêu cầu đội hình cố định (ví dụ `gen9ou` hoặc `gen9uu`) và người dùng cung cấp tệp đội hình hợp lệ theo định dạng chuẩn Showdown/Pokepaste, **When** khởi động, **Then** hệ thống nạp đội hình thành công, tham gia hàng chờ ladder của thể thức đó và tự động chọn một thứ tự mở màn hợp lệ nếu trận đấu có bước Team Preview.
3. **Given** thể thức yêu cầu đội hình cố định nhưng tệp đội hình bị thiếu, rỗng hoặc sai định dạng cơ bản, **When** khởi động hệ thống, **Then** hệ thống dừng sớm và hiển thị thông báo lỗi tiếng Việt rõ ràng chỉ ra nguyên nhân trước khi gửi yêu cầu tìm trận.

---

### User Story 3 - An toàn vận hành khi đấu người thật trên Ladder (Priority: P1)

Là người vận hành phiên đấu Rank với người chơi thật, tôi muốn AI tuân thủ giới hạn thời gian lượt đấu, có khoảng nghỉ hợp lý giữa các trận, hoàn toàn im lặng trước các tin nhắn chat trong phòng đấu và có thể giới hạn số trận mỗi phiên để tránh bị xử thua do quá giờ, bị hạn chế tìm trận hoặc bị ảnh hưởng bởi tương tác chat của đối thủ.

**Why this priority**: Đấu trên Ladder thật có đồng hồ đếm ngược (Battle Timer), giới hạn tần suất tìm trận và chat từ người lạ; thiếu cơ chế bảo vệ sẽ gây thua timeout, lỗi phiên hoặc hành vi ngoài ý muốn trên sóng livestream.

**Independent Test**: Mô phỏng lượt đấu có phản hồi AI chậm vượt ngưỡng bảo vệ, kiểm tra thời gian nghỉ giữa hai trận liên tiếp, gửi sự kiện chat từ đối thủ trong trận và cấu hình giới hạn 1–2 trận/phiên để xác nhận AI dừng đúng số trận.

**Acceptance Scenarios**:

1. **Given** trận đấu Rank đang diễn ra và mô hình AI phản hồi chậm vượt quá ngưỡng thời gian an toàn của lượt, **When** gần chạm giới hạn chờ cho phép, **Then** hệ thống hủy chờ phản hồi chậm và chọn ngay một nước đi hợp lệ dự phòng để giữ lượt không bị xử thua do hết giờ.
2. **Given** một trận đấu Rank vừa kết thúc, **When** hệ thống chuẩn bị tìm trận tiếp theo, **Then** hệ thống chờ đủ khoảng thời gian nghỉ giữa trận theo cấu hình trước khi gửi yêu cầu ghép trận mới.
3. **Given** đối thủ gửi tin nhắn chat hoặc khiêu khích trong phòng đấu Rank, **When** trận đấu tiếp tục diễn biến, **Then** AI hoàn toàn bỏ qua nội dung chat đó (không đưa vào ngữ cảnh quyết định chiến thuật) và không tự động gửi bất kỳ tin nhắn chat nào vào phòng đấu.
4. **Given** người dùng đặt giới hạn số trận tối đa cho phiên đấu Rank (ví dụ 5 trận), **When** AI hoàn thành đủ số trận đó, **Then** hệ thống lưu đầy đủ kết quả và dừng tìm trận mới một cách gọn gàng.

---

### User Story 4 - Giữ khung game Showdown nhúng tự nhiên & xóa lớp phủ chiến thắng trên Web Studio HUD (Priority: P2)

Là người xem và chủ kênh livestream, tôi muốn khung game bên trái trên Web Studio HUD chỉ hiển thị giao diện trận đấu Showdown nguyên bản như đang chơi game bình thường — không chèn thêm bảng điểm ELO/Peak ELO/Win Streak và không hiện lớp phủ thông báo chiến thắng/thất bại đè lên khung trận đấu khi hết trận.

**Why this priority**: Việc giữ sân đấu sạch sẽ, không che khuất bởi banner kết quả hay các badge thống kê giúp trải nghiệm xem livestream tự nhiên hơn và đáp ứng đúng yêu cầu thẩm mỹ của người dùng.

**Independent Test**: Mở Web Studio HUD khi trận đấu kết thúc ở cả trạng thái thắng và thua; kiểm tra khung sân đấu hiển thị nguyên vẹn màn hình kết thúc gốc của Showdown, không có overlay chiến thắng/thua đè lên trên và không xuất hiện các widget ELO.

**Acceptance Scenarios**:

1. **Given** hệ thống đang chạy chế độ đấu Rank với Web Studio HUD đang mở, **When** người xem theo dõi màn hình phát sóng, **Then** giao diện không hiển thị bất kỳ thẻ/huy hiệu ELO hiện tại, +/- ELO, Peak ELO hay Win Streak nào đè lên hoặc bổ sung vào HUD.
2. **Given** một trận đấu trên Web Studio HUD vừa kết thúc (thắng, thua hoặc hòa), **When** giao diện chuyển sang trạng thái kết trận, **Then** khung trận đấu không bật lớp phủ thông báo chiến thắng/thua đè lên sân đấu; người xem thấy trực tiếp màn hình kết trận gốc của Showdown kết hợp với phản ứng và lời thoại của nhân vật VTuber ở cột bên phải.

---

### Edge Cases

- **Đăng nhập thất bại trên máy chủ chính thức**: Khi tên đăng nhập hoặc mật khẩu sai, hoặc dịch vụ xác thực từ chối đăng nhập, hệ thống phải báo lỗi tiếng Việt rõ ràng và dừng hoặc không lặp lại vô hạn yêu cầu đăng nhập sai.
- **Đội hình cố định bị máy chủ từ chối**: Khi định dạng tệp đội hình đọc được nhưng máy chủ từ chối vì vi phạm luật thể thức (ví dụ Pokémon bị cấm hoặc sai chiêu/item của format), hệ thống phải ghi nhận lý do từ chối rõ ràng bằng tiếng Việt và ngừng spam tìm trận lặp lại với cùng đội hình lỗi.
- **Mất kết nối hoặc đứt phòng giữa trận**: Khi mất kết nối tạm thời hoặc bị ngắt phòng đấu giữa chừng, hệ thống phục hồi theo chu kỳ giãn cách thời gian chờ hợp lý thay vì gửi yêu cầu liên tục không kiểm soát.
- **Thể thức có bước Team Preview**: Khi trận đấu bắt đầu bằng yêu cầu chọn Pokémon mở màn thay vì chọn chiêu ngay, hệ thống phải nhận diện đúng trạng thái và chọn mở màn hợp lệ trước khi hết giờ.
- **Đối thủ bật Turn Timer sớm hoặc ép nhịp nhanh**: Khi đối thủ bật đồng hồ đếm ngược ngay từ đầu trận, giới hạn thời gian suy nghĩ dự phòng phải đủ nhỏ để đảm bảo AI luôn ra quyết định trước khi hết đồng hồ của máy chủ.
- **Người dùng dừng phiên giữa lúc đang tìm trận hoặc đang thi đấu**: Khi nhận tín hiệu dừng, hệ thống phải hủy trạng thái đang tìm trận trên hàng chờ (nếu chưa vào trận) hoặc rời/đầu hàng phòng đang mở gọn gàng trước khi thoát.
- **Cấu hình nhầm thể thức Doubles/VGC**: Thể thức đấu đôi/VGC vẫn nằm ngoài phạm vi phiên bản này; nếu được chọn, hệ thống giữ thông báo chưa hỗ trợ rõ ràng ngay lúc khởi tạo.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Hệ thống PHẢI hỗ trợ chế độ đối thủ/ghép trận kiểu đấu Rank (Ladder) bên cạnh các chế độ đấu bot cục bộ và nhận thách đấu thủ công hiện có.
- **FR-002**: Hệ thống PHẢI cho phép kết nối đấu Rank tới máy chủ Pokémon Showdown chính thức và hỗ trợ cấu hình trỏ sang máy chủ Pokémon Showdown cục bộ để kiểm thử.
- **FR-003**: Hệ thống PHẢI hỗ trợ xác thực tài khoản bằng tên đăng nhập và mật khẩu được cung cấp qua cấu hình môi trường; thông tin mật khẩu và mã phiên xác thực KHÔNG ĐƯỢC xuất hiện trong nhật ký console, tệp trace, hay giao diện phát sóng.
- **FR-004**: Hệ thống PHẢI hỗ trợ đấu Rank cho các thể thức Singles ngẫu nhiên (không cần tệp đội hình) và các thể thức Singles dùng đội hình cố định (nạp đội hình từ tệp văn bản chuẩn Showdown/Pokepaste).
- **FR-005**: Hệ thống PHẢI kiểm tra sự tồn tại và tính hợp lệ cơ bản của tệp đội hình khi chạy thể thức cần đội hình, đồng thời xử lý tự động bước chọn Pokémon mở màn (Team Preview) khi trận đấu yêu cầu.
- **FR-006**: Hệ thống PHẢI áp dụng giới hạn thời gian tối đa cho mỗi lượt quyết định của AI trong chế độ đấu Rank; khi vượt ngưỡng thời gian hoặc phát sinh lỗi suy luận, hệ thống PHẢI tự động chọn nhanh một hành động hợp lệ dự phòng để tránh thua do hết giờ.
- **FR-007**: Hệ thống PHẢI áp dụng khoảng thời gian nghỉ giữa hai trận đấu liên tiếp (cấu hình được) trước khi gửi yêu cầu tìm trận mới lên hàng chờ Ladder.
- **FR-008**: Trong chế độ đấu Rank, hệ thống KHÔNG ĐƯỢC đưa nội dung tin nhắn chat của đối thủ vào ngữ cảnh ra quyết định của AI và KHÔNG ĐƯỢC tự động gửi bất kỳ tin nhắn chat nào vào phòng đấu.
- **FR-009**: Hệ thống PHẢI hỗ trợ tùy chọn giới hạn số trận tối đa cho một phiên đấu Rank (mặc định có thể chạy liên tục nếu không giới hạn); khi đạt giới hạn, hệ thống phải kết thúc vòng tìm trận gọn gàng.
- **FR-010**: Khi người dùng dừng chương trình trong lúc đang tìm trận hoặc đang thi đấu, hệ thống PHẢI hủy tìm trận đang chờ hoặc kết thúc/rời phòng đấu hiện tại sạch sẽ trước khi đóng kết nối.
- **FR-011**: Giao diện Web Studio HUD KHÔNG ĐƯỢC hiển thị thêm các bảng chỉ số, huy hiệu hay nhãn ELO/Peak ELO/Win Streak mới; khung sân đấu giữ nguyên trải nghiệm nhúng trực tiếp như đang chơi game bình thường.
- **FR-012**: Giao diện Web Studio HUD PHẢI loại bỏ hoàn toàn lớp phủ thông báo kết quả/chiến thắng xuất hiện trên khung trận đấu khi trận đấu kết thúc, để hiển thị trực tiếp màn hình kết trận gốc của Showdown cùng phản ứng ở cột VTuber bên phải.

### Key Entities

- **Cấu hình phiên đấu Rank (Ranked Session Configuration)**: Tập hợp các thiết lập điều khiển một phiên leo rank, bao gồm chế độ ghép trận ladder, địa chỉ máy chủ đích, thông tin tài khoản xác thực, thể thức thi đấu, đường dẫn tệp đội hình (nếu có), thời gian giới hạn mỗi lượt, thời gian nghỉ giữa trận và số trận tối đa của phiên.
- **Tệp đội hình cố định (Custom Team Roster)**: Văn bản mô tả danh sách Pokémon, chiêu thức, vật phẩm, khả năng và chỉ số theo chuẩn Showdown/Pokepaste được nạp cho các thể thức không ngẫu nhiên.
- **Trạng thái vòng đời trận Rank (Ranked Match Lifecycle)**: Chuỗi trạng thái vận hành của mỗi trận đấu hạng gồm: chờ nghỉ giữa trận, đang tìm trận trên hàng chờ, đang thi đấu (bao gồm Team Preview và từng lượt có bảo vệ thời gian), kết thúc trận và dừng phiên khi chạm giới hạn hoặc có lỗi nghiêm trọng.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Người vận hành có thể khởi chạy một phiên đấu Rank hoàn chỉnh (đăng nhập, tìm trận, hoàn thành ít nhất 1 trận đấu Singles) với chỉ một cấu hình môi trường duy nhất, áp dụng được cho cả thể thức ngẫu nhiên và thể thức dùng đội hình cố định.
- **SC-002**: 100% các lượt đấu mà AI suy nghĩ chậm quá ngưỡng thời gian an toàn đều tự động chuyển sang nước đi hợp lệ dự phòng trước khi hết đồng hồ lượt, không phát sinh thua trận do timeout từ phía AI trong điều kiện kết nối bình thường.
- **SC-003**: 0% thông tin mật khẩu tài khoản bị ghi ra log hệ thống, tệp trace hoặc giao diện Web Studio HUD trong toàn bộ vòng đời khởi động, thi đấu và tắt ứng dụng.
- **SC-004**: Sau khi kết thúc một trận đấu đạt giới hạn phiên hoặc khi người dùng dừng ứng dụng, hệ thống thoát khỏi hàng chờ tìm trận trong thời gian ngắn (dưới 5 giây) mà không để lại yêu cầu tìm trận treo.
- **SC-005**: Khi quan sát Web Studio HUD lúc kết thúc trận đấu, 100% diện tích sân đấu hiển thị trực tiếp màn hình kết trận gốc của Showdown mà không bị che bởi lớp phủ thông báo chiến thắng/thua hay các widget thống kê ELO.

## Assumptions

- Phạm vi phiên bản này chỉ áp dụng cho đấu đơn (Singles); đấu đôi (Doubles/VGC) tiếp tục nằm ngoài phạm vi và sẽ được đặc tả ở tính năng riêng.
- Khi đấu Rank trên máy chủ Pokémon Showdown chính thức, người dùng tự chuẩn bị sẵn một tài khoản Pokémon Showdown đã đăng ký hợp lệ và có kết nối Internet ổn định.
- Cơ chế tự học chiến thuật và ghi nhớ kinh nghiệm trận đấu hiện có của AI tiếp tục hoạt động bình thường sau mỗi trận đấu Rank (ghi nhận kết quả thắng/thua và bài học chiến thuật).
- Theo yêu cầu rõ ràng của người dùng, các chỉ số Rank/ELO (hiện tại, biến động, Peak ELO, Win Streak) không hiển thị trên Web Studio HUD và không cần xây dựng kho lưu trữ lịch sử biến động ELO riêng trong giai đoạn này.
