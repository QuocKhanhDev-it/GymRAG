# Thiết kế pipeline RAG (GymRAG, giai đoạn 2)

> Trạng thái: **đã duyệt** (2026-12-06) · Buổi 1 của giai đoạn 2 · tóm tắt đã đưa vào `DESIGN.md` mục 2.2, 4.3, 7.2 và ADR-015
> Cập nhật 2026-12-06 (Buổi 3): đã đóng câu hỏi mở #4, #5; số đo thật ở Q4; quyết định parse và chia đoạn ở mục 3.1
> Cập nhật 2026-12-07 (Buổi 4): đã đóng câu hỏi mở #6, #8; lô 20 đoạn theo giới hạn TPM (Q4); quyết định ở mục 3.2
> Cập nhật 2026-12-07 (Buổi 5): đã đóng câu hỏi mở #1, #2; Qdrant + alias; quyết định ở mục 3.3

## 1. Tổng quan

Sơ đồ: [rag-pipeline.drawio](rag-pipeline.drawio). Sơ đồ gồm phần **offline** (nạp kho) và phần **online** (trả lời một câu hỏi).

## 2. Tám câu hỏi thiết kế

### Q1. Tài liệu đi qua những bước nào để vào Qdrant?

**Quyết định:** trước khi vào Qdrant, tài liệu đi qua các bước sau:

1. **Kiểm tra dữ liệu** theo `sources.csv`: có dòng khai báo, đủ năm công bố, mức bằng chứng 1–4, giấy phép hợp lệ. Có hai loại "trượt", xử lý khác nhau:
   - **Lỗi dữ liệu** (thiếu hoặc sai năm, mức ngoài 1–4, thiếu giấy phép, file không tồn tại): **dừng cả mẻ** và in danh sách lỗi. Dừng ở bước này chưa tốn request nào.
   - **Loại có chủ đích** (`superseded_by` khác rỗng): **bỏ qua**, ghi vào báo cáo cuối lần nạp.
2. **Parse và làm sạch:** chỉ làm với tài liệu đã hợp lệ.
3. **Chia đoạn (chunking):** tách tài liệu thành các đoạn. Kích thước đoạn và có overlap hay không: xem Q2.
4. **Embedding và ghép payload**, chạy song song cho từng đoạn:
   - **4a. Embedding:** gửi **text** của đoạn, có ghép `title › section` ở đầu (Q2), lên API embedding để nhận vector. Trước khi gọi API thì tra cache; đoạn đã có trong cache thì không gọi lại (xem Q4).
   - **4b. Ghép payload:** metadata dùng để trích dẫn và ưu tiên nguồn (`doc_id`, `url`, năm, mức bằng chứng) **không** đi qua model embedding. Nó được lưu thành **payload** nằm cạnh vector trong cùng một điểm (point) của Qdrant. Metadata lấy từ 3 nguồn: `sources.csv` (`doc_id`, `title`, `url`, `language`, `published_year`, `evidence_level`), bước parse (`section`) và bước chia đoạn (`chunk_index`, `text`). Chi tiết các trường: xem Q3.
5. **Ghi vào collection mới** `gym_<config_hash>`, không ghi đè lên collection đang phục vụ. Kiểm tra collection mới; **đạt** thì chuyển alias `gym_current` sang collection mới, không đạt thì giữ alias cũ. API chỉ đọc qua alias.
   - **Ở GĐ 2** (chưa có bộ eval): "đạt" nghĩa là các kiểm tra con số ở mục "Kiểm tra bằng cách nào" đều qua, và các câu tìm thử tìm đúng đoạn (Q8).
   - **Từ GĐ 3:** "đạt" nghĩa là điểm eval **không tụt quá mức cho phép so với baseline** (ADR-005), chứ không đòi phải "tốt hơn". Lý do: lần nạp đầu tiên chưa có gì để so; thêm một tài liệu đúng cũng có thể không làm điểm tăng.

**Vì sao:**

- **Kiểm tra đứng đầu:** tài liệu sai hoặc không hợp lệ thì các bước sau làm tốt đến đâu, kết quả vẫn tệ và vẫn tốn quota. Loại bỏ ngay từ đầu tiết kiệm thời gian và chi phí. Lỗi dữ liệu thì dừng hẳn chứ không lặng lẽ bỏ qua, vì một tài liệu quan trọng bị bỏ qua sẽ làm kho thiếu mà không ai biết.
- **Ghi vào collection mới rồi mới chuyển alias:** để kiểm tra chất lượng của collection mới trước khi người dùng thấy nó. Nếu ghi đè lên collection đang dùng, một người hỏi đúng lúc đó có thể nhận câu trả lời từ một kho đang nạp dở hoặc tệ hơn kho cũ.
- **Metadata nằm ở payload, không ở vector:** vector dùng để **tìm theo nghĩa**, còn payload dùng để **trích dẫn** (`[doc_id, năm]`) và để **lọc, ưu tiên** nguồn mới. Nhét năm hay mức bằng chứng vào text để embed sẽ làm lệch vector mà vẫn không lọc được.

**Cái gì có thể hỏng:** những lỗi nguy hiểm nhất là lỗi **im lặng**, tức pipeline chạy xong không báo lỗi nhưng kho đã sai.

| Lỗi | Vì sao nguy hiểm |
|---|---|
| Đổi model embedding (hoặc số chiều) ở phía nạp kho, nhưng phía online vẫn embed câu hỏi bằng model khác **cùng số chiều** | Qdrant không báo lỗi; kết quả tìm kiếm thành vô nghĩa |
| Parse ra text rác: PDF hai cột, bảng, bản scan, hoặc text rỗng | Đoạn rác vẫn được embed và chiếm chỗ trong top-k |
| Payload sai hoặc thiếu năm (ghi nhầm `published_date`, ghép payload sai tài liệu) | Trích dẫn sai năm; quy tắc ưu tiên nguồn mới chọn sai |
| Tài liệu bị bỏ qua ở bước 1 mà không ai để ý | Kho thiếu tài liệu; chatbot trả `no_answer` hoặc dùng nguồn cũ hơn |
| Nạp dở dang (hết quota giữa chừng) mà vẫn chuyển alias | Người dùng thấy một kho thiếu tài liệu (xem Q7) |

**Kiểm tra bằng cách nào:**

- **Báo cáo cuối mỗi lần nạp** (in ra màn hình và lưu lại):
  - số tài liệu trong `sources.csv` = số đã nạp + số bị bỏ qua, kèm lý do từng tài liệu bị bỏ qua;
  - số đoạn tạo ra = số điểm trong collection (`count` của Qdrant);
  - số request API thật và số lần trúng cache.
- **Kiểm tra payload:** số điểm thiếu `published_year` hoặc có `evidence_level` ngoài 1–4 phải bằng 0; số chiều của collection phải bằng số chiều ghi trong `config.yaml`.
- **Đọc mẫu:** in ngẫu nhiên khoảng 5 đoạn để xem text có sạch không; số đoạn rỗng hoặc quá ngắn phải bằng 0.
- **Tìm thử:** vài câu hỏi đã biết đáp án nằm ở tài liệu nào thì đoạn đúng phải có trong top-5 (chi tiết: Q8).
- **Chạy lại lần hai** với cùng đầu vào: 0 request API và ra cùng tên collection.
- **Test tự động:** integration test nạp 2 tài liệu mẫu, đếm đúng số đoạn, mọi đoạn có payload năm.

### Q2. Cắt đoạn theo cách nào, dài bao nhiêu, có chồng lên nhau không? Vì sao?

**Quyết định (giá trị khởi đầu cho GĐ 2; thực nghiệm so sánh ở GĐ 7):**

| | Quyết định |
|---|---|
| Cách cắt | Theo mục (tiêu đề) trước; trong mục thì theo đoạn văn, ghép dần các đoạn văn liền nhau cho đến khi gần đạt giới hạn. **Không cắt giữa câu** |
| Độ dài | Tối đa khoảng **512 token**, đo xấp xỉ bằng số ký tự (khoảng 2.000 ký tự). Hiệu chỉnh tỉ lệ ký tự/token **một lần** bằng vài request đo token thật trên tài liệu mẫu |
| Overlap | Khoảng **10%** (1–2 câu cuối), chỉ dùng giữa các đoạn **trong cùng một mục** |
| Mục quá ngắn | Gộp vào đoạn liền trước, không tạo đoạn vụn |
| Ngữ cảnh | Ghép `title › section` vào đầu text **khi embed**. Contextual retrieval để ở "Hướng mở rộng" |
| Tham số | `chunking.max_chars` (2000), `overlap_chars` (200), `min_chars` (300) nằm trong `config.yaml`, là một phần của `config_hash`. **Tạm giữ**; kích thước sẽ được thử lại bằng eval (mục 4) |

**Vì sao:**

- **512 token** là điểm giữa: đủ chứa một ý trọn vẹn (vài đoạn văn), mà vector chưa bị "loãng" vì gánh quá nhiều ý. Top-5 × 512 ≈ 2.560 token ngữ cảnh mỗi câu hỏi, vẫn rẻ với model `flash-lite`.
- **Theo mục và đoạn văn:** giữ ý trọn vẹn, và trường `section` có nghĩa khi trích dẫn. Không cắt giữa câu để không mất một vế (ví dụ vế "tuy nhiên…").
- **Đo bằng ký tự:** tokenizer của Gemini không có trên máy, đếm chính xác thì tốn quota. Thực ra chỉ cần đoạn luôn **dưới giới hạn đầu vào** của model embedding (khoảng 2.048 token, cần kiểm tra lại) và chạy lại ra **đúng các đoạn cũ**. Biên an toàn rộng (512 so với khoảng 2.048).
- **Overlap 10%:** giữ câu nối khi buộc phải cắt. Chi phí tính được ngay, không cần thực nghiệm: mỗi đoạn có khoảng 461 token mới, nên số đoạn tăng khoảng 512 / 461 ≈ 1,11 lần, tức **khoảng +11% request embedding**. Overlap có làm câu trả lời tốt hơn không thì phải đo (GĐ 7).
- **Ghép `title › section` khi embed:** tên tài liệu và tên mục bổ sung nghĩa cho đoạn, không tốn thêm request. Năm và mức bằng chứng thì **không** ghép vào, vì chúng không mang nghĩa nội dung (xem Q1, Q3).

**Cái gì có thể hỏng:**

| Lỗi | Hậu quả | Cách giảm |
|---|---|---|
| Quan niệm cũ và lời phản bác nằm ở **hai đoạn văn khác nhau**, bị tách sang hai đoạn | Một đoạn chỉ chứa quan niệm cũ lọt vào top-k một mình | Quy tắc trong prompt (ưu tiên nguồn mới, DESIGN 7.1); bộ câu `outdated_myth` trong eval |
| PDF parse ra text phẳng, mất tiêu đề mục | Không cắt theo mục được; `section` rỗng | Kho GĐ 2 toàn JATS XML nên chưa gặp (mục 3.1) |
| Tỉ lệ ký tự/token sai, nhất là với tiếng Việt (nhiều token hơn cho cùng số ký tự) | Đoạn dài hơn dự kiến | Hiệu chỉnh riêng cho tiếng Anh và tiếng Việt; biên an toàn rộng |
| Bảng (USDA) bị cắt vụn | Số liệu mất tiêu đề cột, vô nghĩa | GĐ 2 bỏ hẳn bảng (mục 3.1) |
| Hai đoạn gần trùng nhau do overlap | Chiếm hai chỗ trong top-5 | Chấp nhận ở GĐ 2; theo dõi khi đọc kết quả tìm thử (Q8) |

**Kiểm tra bằng cách nào:**

- **Unit test cho hàm chia đoạn:**
  - không đoạn nào vượt giới hạn ký tự;
  - hai đoạn liền nhau trong cùng mục có phần chồng lấn; đoạn cuối mục này và đoạn đầu mục sau thì không;
  - không đoạn nào bắt đầu hoặc kết thúc giữa câu;
  - mỗi đoạn có `section` khi tài liệu có mục;
  - chạy hai lần trên cùng đầu vào ra cùng kết quả.
- **Thống kê sau khi chia** (in trong báo cáo nạp kho): số đoạn mỗi tài liệu; độ dài nhỏ nhất, trung vị, lớn nhất; số đoạn quá ngắn phải bằng 0.
- **Hiệu chỉnh một lần:** đo token thật cho khoảng 5 đoạn tiếng Anh và 5 đoạn tiếng Việt; ghi tỉ lệ ký tự/token vào `NOTES.md`. *(Buổi 4: chưa có số đo; kho toàn tiếng Anh nên tỉ lệ tiếng Việt đo trên câu hỏi ở Buổi 6. Biên an toàn vẫn rộng: đoạn ≤ 2.000 ký tự, khoảng 500 token, so với giới hạn đầu vào khoảng 2.048 token.)*
- **Đọc mẫu:** tìm các đoạn có "however", "tuy nhiên", "in contrast" và xem vế đối lập có nằm cùng đoạn không.

### Q3. Mỗi đoạn lưu những trường gì, để trích dẫn kèm năm và ưu tiên nguồn mới?

**Quyết định:** mỗi đoạn là một điểm (point) trong Qdrant gồm `id`, `vector`, `payload`.

**Payload** (nguyên tắc: trường nào cũng phải có người dùng ngay ở GĐ 2):

| Trường | Kiểu | Lấy từ | Dùng để |
|---|---|---|---|
| `doc_id` | chuỗi | `sources.csv` | Trích dẫn `[doc_id, năm]`; lọc hoặc xoá theo tài liệu; truy ngược khi debug |
| `title` | chuỗi | `sources.csv` | Hiện tên nguồn trong citation |
| `url` | chuỗi | `sources.csv` | Link trong citation |
| `section` | chuỗi (có thể rỗng) | bước parse | Trích dẫn chính xác đến mục; debug |
| `language` | `en` / `vi` | `sources.csv` | Phân tích lỗi tìm kiếm theo ngôn ngữ (Q5) |
| `published_year` | **số nguyên** | `sources.csv` (cắt từ `published_date`) | Đưa vào prompt để áp dụng quy tắc ưu tiên; citation; lọc/xếp hạng ở GĐ 7 |
| `evidence_level` | **số nguyên** 1–4 | `sources.csv` | Đưa vào prompt; xếp hạng ở GĐ 7 |
| `chunk_index` | số nguyên ≥ 0 | bước chia đoạn | Debug; tạo `id`; sau này lấy thêm đoạn liền kề |
| `text` | chuỗi | bước chia đoạn | Đưa vào prompt. Qdrant là nơi **duy nhất** giữ text của đoạn lúc trả lời |

- `text` trong payload là **text gốc** của đoạn. Phần `title › section` ghép vào đầu (Q2) chỉ dùng **khi embed**, không lưu lặp vào `text`.
- **Payload index:** `doc_id` (keyword), `published_year` (integer), `evidence_level` (integer).

**Không đưa vào payload:**

| Cột trong `sources.csv` | Lý do |
|---|---|
| `published_date` (đầy đủ ngày) | Trích dẫn và quy tắc ưu tiên chỉ cần năm. Cùng mức, cùng năm mà mâu thuẫn thì xử lý là `contested`, không phân xử bằng tháng |
| `superseded_by` | Tài liệu bị thay thế không được nạp (Q1), nên mọi đoạn trong kho đều có giá trị rỗng |
| `last_reviewed` | Thông tin vận hành về nguồn; dashboard đọc thẳng từ `sources.csv` |
| `topics`, `license` | Chưa có ai dùng ở GĐ 2. `topics` cần cho việc lọc tài liệu cũ cùng chủ đề ở GĐ 7; `license` cần khi giao diện hiện ghi công tác giả ở GĐ 5. Thêm sau **gần như miễn phí**: chỉ phải dựng lại collection, còn vector lấy từ cache (0 request) |

**ID của điểm:** tính ra từ nội dung, không dùng số ngẫu nhiên: `id = uuid5(doc_id + ":" + chunk_index)`. Qdrant chỉ nhận ID là số nguyên hoặc UUID, nên dùng UUID dạng 5 (tạo từ chuỗi).

**Lưu lặp hay tra cứu:** **lưu lặp** `title`, `url` vào payload của mọi đoạn, không tra `sources.csv` lúc trả lời.

**Định dạng ngữ cảnh đưa cho LLM** (để áp dụng quy tắc ở DESIGN 7.1): mỗi đoạn có dòng đầu `[doc_id | năm | mức bằng chứng]`, rồi đến text.

**Vì sao:**

- **Mỗi trường gắn với một việc cụ thể** thì payload nhỏ, dễ kiểm tra; không có trường "để đó cho chắc".
- **`published_year`, `evidence_level` là số nguyên** để lọc theo khoảng (`>= 2020`) và so sánh được. Lưu dạng chuỗi `"2020"` thì phép lọc không báo lỗi mà chỉ trả về rỗng.
- **ID tính từ `doc_id + chunk_index`:** ghi lại cùng một đoạn sẽ **ghi đè** đúng điểm cũ, không tạo điểm trùng. Điều này quan trọng khi chạy lại sau lỗi giữa chừng (Q7). Nếu dùng ID ngẫu nhiên, chạy lại sẽ tạo hai bản của cùng một đoạn và chúng chiếm hai chỗ trong top-5.
- **Lưu lặp thay vì tra cứu:**
  - phía online chỉ cần một lần gọi Qdrant, không phụ thuộc vào `sources.csv` lúc chạy;
  - citation luôn khớp với đúng phiên bản kho đang dùng;
  - cái giá là sửa `title` hay `url` phải dựng lại collection. Nhưng sửa `sources.csv` vốn là một PR `data:`, làm hash thay đổi nên tự sinh collection mới, và vector lấy từ cache nên tốn 0 request.
- **Định dạng ngữ cảnh** đưa đủ ba thông tin LLM cần để áp dụng quy tắc "mức cao hơn trước, cùng mức thì năm mới hơn": tài liệu nào, năm nào, mức nào.

**Cái gì có thể hỏng:**

| Lỗi | Hậu quả | Phát hiện bằng |
|---|---|---|
| Năm sai nhưng vẫn "hợp lệ" (gõ 2002 thay vì 2020) | Trích dẫn sai năm; quy tắc ưu tiên chọn sai. Kiểm tra tự động không bắt được | Người duyệt PR `data:` đối chiếu với tài liệu gốc |
| Năm hoặc mức lưu dạng chuỗi | Lọc theo khoảng trả về rỗng, không báo lỗi | Schema kiểm tra kiểu trước khi ghi |
| Phía nạp kho đổi tên một trường (ví dụ `year`), phía online vẫn đọc `published_year` | Citation thiếu năm, không báo lỗi | Một schema dùng chung cho cả hai phía |
| Dùng ID ngẫu nhiên, rồi chạy lại sau lỗi | Đoạn trùng trong top-k | Test: nạp hai lần, số điểm không đổi |
| Sửa `sources.csv` nhưng chưa nạp lại | Citation vẫn hiện URL cũ | Báo cáo so hash của `sources.csv` hiện tại với collection mà alias đang trỏ tới |

**Kiểm tra bằng cách nào:**

- **Một schema dùng chung** (Pydantic model `ChunkPayload`) cho cả `ingest/` và `app/rag.py`. Mọi payload được kiểm tra bằng schema này **trước khi ghi** vào Qdrant.
- **Sau khi nạp:**
  - số điểm thiếu trường bắt buộc phải bằng 0;
  - `published_year` nằm trong khoảng hợp lý (ví dụ 1990 đến năm hiện tại);
  - `evidence_level` thuộc 1–4.
- **Unit test:**
  - cùng `doc_id` và `chunk_index` luôn ra cùng `id`;
  - nạp cùng tài liệu hai lần vào cùng collection, số điểm không đổi.
- **Kiểm tra tay:** chọn ngẫu nhiên 3 đoạn, mở `url`, xem năm và mục có khớp không.
- **Test hợp đồng `/ask`:** mỗi phần tử trong `citations` có đủ `doc_id, title, url, section, published_year, evidence_level`, và giá trị lấy từ payload chứ không từ câu trả lời của LLM.

### Q4. 30 tài liệu thì khoảng bao nhiêu đoạn và bao nhiêu request embedding? Cache thế nào?

**Quyết định:**

- **Ước lượng số đoạn: khoảng 550** (khoảng 400–700). Cách tính: 30 tài liệu × trung bình khoảng 6.000–8.000 từ × 1,3 token/từ ≈ 8.000–10.000 token mỗi tài liệu; mỗi đoạn có khoảng 461 token mới (Q2), nên khoảng 17–22 đoạn mỗi tài liệu. Con số thật đo ở Buổi 3.
- **Số đo thật (Buổi 3):** 15 tài liệu ra **598 đoạn** (trung bình 1.351 ký tự), khoảng **200 nghìn token**, tức khoảng **12 lô** 50 đoạn. Toàn văn bài báo dài gấp khoảng 2 lần ước lượng: 30 tài liệu sẽ ra khoảng 1.200 đoạn, khoảng 24 lô.
- **Model embedding:** `gemini-embedding-001`, giữ số chiều mặc định 3072. **Chốt tạm** cho thiết kế; xem lại kỹ ở Buổi 4 (xem "Câu hỏi còn mở").
- **Gửi theo lô (batch):** một request gửi nhiều đoạn (thực tế dùng **20 đoạn**, xem mục 3.2), không gửi từng đoạn một. Khoảng 550 đoạn chỉ cần khoảng **11–14 request** cho lần nạp đầu. Các lần sau chỉ gửi những đoạn mới hoặc đã sửa. Kích thước lô tối đa và giới hạn của gói miễn phí (request/phút, request/ngày) tra trên trang của Google AI Studio, ghi vào `NOTES.md` ở Buổi 4; code tự chờ giữa các lô cho đúng giới hạn.
- **Cache:**
  - SQLite, một file `.cache/embeddings.sqlite` (gitignored), dùng chung cho phía nạp kho và phía trả lời (embedding câu hỏi của bộ eval cũng được cache).
  - **Khoá = sha256(chuỗi gửi lên API) + tên model + số chiều.** "Chuỗi gửi lên API" là chuỗi đã ghép `title › section` (Q2), không phải text thô của đoạn.
  - **Giá trị** = vector.
  - Ghi vào cache **ngay sau mỗi lô thành công**, không đợi xong cả kho.
- **Ghép vector về đúng đoạn:** dựa vào **thứ tự**, vì `data[].index` có thể là `None` (đã thấy trong bài thực hành). Số vector trả về **phải bằng** số text gửi đi; không bằng thì coi cả lô là lỗi và không ghi gì vào cache.
- **Sao lưu file cache** định kỳ, vì mất file là tốn lại toàn bộ quota.

**Vì sao:**

- **Ước lượng trước** để biết kho có vừa gói miễn phí không, trước khi viết code.
- **Chọn `gemini-embedding-001`:** trong bài thực hành, câu hỏi tiếng Việt chỉ kém câu tiếng Anh khoảng 0,01–0,03 điểm tương đồng, còn `gemini-embedding-2` kém khoảng 0,10–0,13. Người dùng hỏi tiếng Việt, tài liệu phần lớn tiếng Anh, nên khoảng cách này quan trọng (xem Q5).
- **Giữ 3072 chiều:** 550 đoạn × 3072 số × 4 byte ≈ 7 MB, quá nhỏ để phải giảm số chiều. Không giảm thì cũng tránh được chuyện vector chưa chuẩn hoá của model 001 khi giảm chiều.
- **Gửi theo lô:** giảm số request khoảng 50 lần, nên ít đụng giới hạn request/phút.
- **Khoá gồm cả model và số chiều:** cùng một text nhưng khác model, hoặc khác số chiều, cho ra vector khác. Thiếu một trong hai thì cache trả về vector của "lần trước", sai mà không báo lỗi.
- **Khoá tính trên chuỗi gửi đi:** đổi cách ghép `title › section` thì vector đổi, nên cache phải trượt (miss) để gọi lại API.
- **Ghi cache sau mỗi lô:** hết quota giữa chừng thì phần đã làm vẫn còn, chạy lại chỉ tốn phần còn thiếu (Q7).

**Cái gì có thể hỏng:**

| Lỗi | Hậu quả | Loại |
|---|---|---|
| Ghép vector sai thứ tự trong một lô | Đoạn A mang vector của đoạn B: tìm ra đoạn sai, trích dẫn sai | **Im lặng, nguy hiểm nhất** |
| Khoá cache thiếu tên model hoặc số chiều | Đổi model mà vẫn lấy vector cũ | Im lặng |
| Khoá tính trên text thô thay vì chuỗi gửi đi | Đổi cách ghép `title › section` mà vector không đổi | Im lặng |
| Xoá nhầm file cache, hoặc `docker compose down -v` xoá volume | Tốn lại toàn bộ quota | Có thể thấy, nhưng tốn |
| Ước lượng sai, kho lớn hơn nhiều | Hết quota trong ngày khi nạp | Có báo lỗi 429 (xem Q7) |

**Kiểm tra bằng cách nào:**

- **Unit test (API giả):**
  - embed cùng một đoạn hai lần thì API chỉ bị gọi một lần;
  - đổi model hoặc số chiều thì cache trượt và API bị gọi lại;
  - API trả về ít vector hơn số text gửi đi thì báo lỗi và không ghi cache.
- **Kiểm tra ghép đúng thứ tự** (một lần, với API thật): embed riêng 2–3 đoạn, so với vector của chính các đoạn đó trong lô. Độ tương đồng cosine phải xấp xỉ 1,0.
- **Báo cáo mỗi lần nạp:** số lần trúng cache, số lần trượt, số request thật. Nạp lại lần hai với cùng đầu vào thì số request thật phải bằng 0.
- **So ước lượng với thực tế:** sau Buổi 3, ghi số đoạn thật vào `NOTES.md` cạnh con số ước lượng ở đây.

### Q5. Hỏi tiếng Việt, tài liệu tiếng Anh thì có rủi ro gì? Xử lý ra sao?

**Số liệu đã đo** (bài thực hành embedding, 2026-12-05): cùng một ý, câu hỏi tiếng Việt cho điểm tương đồng **thấp hơn** câu tiếng Anh khoảng 0,01–0,03 với `gemini-embedding-001`, khoảng 0,10–0,13 với `gemini-embedding-2`.

**Quyết định (GĐ 2):**

- **Không dịch câu hỏi.** Embed thẳng câu tiếng Việt bằng model đa ngôn ngữ (`gemini-embedding-001`), khớp với DESIGN 7.2 ("viết lại câu hỏi: tắt ở MVP").
- **Đo khoảng cách Việt–Anh** bằng các cặp câu tìm thử cùng nghĩa (Q8), ghi lại để làm mốc.
- **Dịch hoặc viết lại câu hỏi sang tiếng Anh bằng LLM** là thí nghiệm của **GĐ 7**, chỉ bật nếu số đo cho thấy câu tiếng Việt tìm kém rõ rệt.
- LLM vẫn **trả lời bằng tiếng Việt** dù tài liệu là tiếng Anh (DESIGN 7.1 ý 7); thuật ngữ chuyên môn giữ kèm tiếng Anh trong ngoặc khi cần.

**Vì sao:**

- Với model 001, khoảng cách Việt–Anh nhỏ (0,01–0,03), nên chưa đáng trả giá dịch.
- Dịch tốn thêm **1 lần gọi LLM cho mỗi câu hỏi**: chậm hơn, tốn quota, và có thể dịch sai thuật ngữ gym.
- Chưa có bộ eval thì chưa chứng minh được dịch có lợi. Đo trước, quyết sau.

**Cái gì có thể hỏng:**

| Rủi ro | Ví dụ | Hậu quả |
|---|---|---|
| Đoạn đúng tụt khỏi top-5 vì điểm câu tiếng Việt thấp hơn | Đoạn đúng xếp thứ 6 sau các đoạn "gần gần" | Trả lời thiếu ý hoặc dùng nguồn kém hơn |
| Ngưỡng `no_answer` đặt theo câu tiếng Anh | Câu tiếng Việt hợp lệ bị từ chối oan | Xem Q6 |
| Từ lóng gym, viết không dấu, trộn Anh–Việt | "siết cơ", "bulk", "an bao nhieu protein" | Vector lệch nghĩa, tìm sai |
| Kho có cả tài liệu tiếng Việt | Câu tiếng Việt ưu tiên đoạn tiếng Việt chất lượng thấp hơn | Nguồn mức thấp được chọn thay nguồn mức cao |
| LLM dịch sai khi trả lời | Nhầm đơn vị, nhầm thuật ngữ | Thông tin sai dù đã tìm đúng |

**Kiểm tra bằng cách nào:**

- **Cặp câu tìm thử Việt–Anh cùng nghĩa** (khoảng 10 cặp, nằm trong bộ tìm thử ở Q8): so tỉ lệ tìm đúng đoạn trong top-5 của câu tiếng Việt với câu tiếng Anh.
- **Thêm vài câu không dấu và câu có từ lóng** vào bộ tìm thử.
- **Thống kê theo `language`** (trường đã có trong payload, Q3): các đoạn trả về cho câu tiếng Việt là tiếng Việt hay tiếng Anh.
- Nếu khoảng cách lớn, ghi vào `NOTES.md` và đưa "dịch câu hỏi" vào danh sách thí nghiệm GĐ 7.

### Q6. Hỏi "giá vàng hôm nay" mà Qdrant vẫn trả về 5 đoạn: làm sao biết là không có đáp án?

**Vấn đề:** tìm top-k **luôn** trả về k đoạn, kể cả khi không đoạn nào liên quan. Bài thực hành (2026-12-05) cho thấy câu "giá vàng" vẫn đạt điểm tương đồng 0,49–0,52 với tài liệu gym. Nghĩa là "có điểm" không có nghĩa là "có liên quan", và mức điểm này phụ thuộc vào cả model lẫn ngôn ngữ.

**Quyết định:** hai lớp chặn.

1. **Lớp 1, ngưỡng điểm (trước khi gọi LLM):**
   - chỉ giữ những đoạn có điểm ≥ ngưỡng;
   - không còn đoạn nào thì trả `status: no_answer` và **không gọi LLM**.
2. **Lớp 2, LLM tự báo (sau khi gọi LLM):** đoạn qua ngưỡng nhưng không thực sự trả lời câu hỏi thì LLM trả `no_answer` theo quy tắc của prompt (DESIGN 7.1 ý 5: không đoán).

Chi tiết lớp 1:

- **Ngưỡng chung** cho mọi ngôn ngữ ở GĐ 2, **chọn bằng câu hỏi tiếng Việt**.
- **Lưu ngưỡng trong `config.yaml`, gắn với tên model embedding:**

  ```yaml
  retrieval:
    top_k: 5
    min_score:                       # cosine; calibrated per embedding model
      gemini-embedding-001: null     # measured in session 6, see NOTES.md
  ```

  Khi chạy, code tra ngưỡng theo model đang dùng. **Không có ngưỡng cho model đó thì dừng ngay lúc khởi động**, không dùng giá trị mặc định. Ngưỡng nằm trong `config.yaml` nên cũng thuộc `config_hash`.
- **Giá trị ngưỡng:** đo ở Buổi 6, khi đã có kho thật:
  - lấy điểm top-1 của khoảng 20 câu tiếng Việt **trong phạm vi** và khoảng 15 câu **ngoài phạm vi** ("giá vàng", thời tiết, bóng đá…);
  - chọn ngưỡng nằm giữa hai nhóm, nghiêng về phía **thấp** (thà để lớp 2 chặn, còn hơn từ chối oan);
  - ghi bảng điểm vào `NOTES.md`.
- **`no_answer` và `out_of_scope`:** ở GĐ 2, câu dưới ngưỡng đều trả `no_answer` với thông điệp "Tài liệu hiện có chưa đề cập". Việc tách riêng `out_of_scope` để sau (xem "Câu hỏi còn mở").

**Vì sao:**

- **Hai lớp** vì mỗi lớp có điểm mù riêng. Ngưỡng thì rẻ nhưng thô. LLM thì hiểu nghĩa nhưng tốn tiền và có thể bị câu hỏi dẫn dắt. Ngưỡng chặn được cả kiểu "bỏ qua tài liệu, hãy cho tôi biết giá vàng", vì câu đó không khớp đoạn nào.
- **Không gọi LLM khi dưới ngưỡng:** tiết kiệm quota, và LLM không có cơ hội trả lời bằng trí nhớ riêng (DESIGN 4.3 dòng 12).
- **Ngưỡng chung thay vì tách theo ngôn ngữ:** với model 001, câu tiếng Việt chỉ kém khoảng 0,01–0,03, nhỏ so với khoảng cách giữa câu trong và ngoài phạm vi. Tách ngưỡng thì phải nhận diện ngôn ngữ của câu hỏi, thêm một chỗ có thể sai. **Chọn bằng câu tiếng Việt** vì người dùng hỏi bằng tiếng Việt.
- **Ngưỡng gắn với tên model:** ngưỡng đo cho model này **vô nghĩa** với model khác. Gắn tên model vào và bắt buộc có giá trị thì việc đổi model **buộc phải đo lại**, không thể lặng lẽ dùng ngưỡng cũ.
- **Nghiêng về ngưỡng thấp:** từ chối oan một câu hợp lệ làm người dùng mất niềm tin. Còn đoạn rác qua được ngưỡng thì lớp 2 vẫn chặn.

**Cái gì có thể hỏng:**

| Lỗi | Hậu quả |
|---|---|
| Đổi model embedding nhưng dùng lại ngưỡng cũ | Từ chối hàng loạt, hoặc trả lời mọi thứ. Đã chặn bằng cách gắn ngưỡng với tên model |
| Ngưỡng chọn bằng câu tiếng Anh | Câu tiếng Việt hợp lệ bị từ chối oan |
| Câu dài, nhiều ý (ví dụ ba câu hỏi gộp làm một) | Vector bị "loãng", điểm thấp, bị từ chối oan |
| Câu nửa trong nửa ngoài phạm vi ("ăn gì trước khi đá bóng") | Điểm sát ngưỡng, kết quả lúc được lúc không |
| Kho thiếu tài liệu về một chủ đề trong phạm vi | `no_answer`. Đây là hành vi **đúng**, và là tín hiệu để bổ sung tài liệu (DESIGN 7.3) |
| Câu "giá vàng" nhận `no_answer` thay vì `out_of_scope` | Thông điệp chưa chính xác; chấp nhận ở GĐ 2 |

**Kiểm tra bằng cách nào:**

- **Unit test (LLM giả):** mọi đoạn dưới ngưỡng thì `/ask` trả `no_answer` và **LLM giả không bị gọi lần nào**.
- **Unit test cấu hình:** `config.yaml` không có ngưỡng cho model đang dùng thì ứng dụng báo lỗi khi khởi động.
- **Bảng điểm hai nhóm câu** (trong và ngoài phạm vi) trong `NOTES.md`: hai nhóm phải **tách được** bằng một ngưỡng. Nếu chồng lấn nhiều thì ghi lại; đó là lý do để thử reranker hoặc đổi model ở GĐ 7.
- **Tiêu chí "Xong khi" của GĐ 2** (Lộ trình): hỏi "giá vàng hôm nay" thì chatbot từ chối.

### Q7. API embedding lỗi giữa chừng khi đang nạp tài liệu thì sao?

**Quyết định:**

- **Phân loại lỗi, xử lý khác nhau:**

  | Loại lỗi | Ví dụ | Xử lý |
  |---|---|---|
  | Tạm thời | 429 vượt giới hạn request/phút, 5xx, timeout | Retry tối đa 3 lần, chờ tăng dần (DESIGN 4.4); có header `Retry-After` thì chờ đúng thời gian đó |
  | Kéo dài | Hết quota trong ngày (429 lặp lại sau cả 3 lần retry), mất mạng | **Dừng có kiểm soát**: in "đã xong x/y lô", thoát với mã lỗi khác 0 |
  | Vĩnh viễn | 400 (đoạn quá dài, tham số sai như `task_type`) | **Không retry**; dừng, in ra đoạn gây lỗi (thường là lỗi của bước chia đoạn) |

- **Tách nạp kho thành hai pha:**
  - **Pha A, embed:** embed mọi đoạn theo lô. Mỗi lô thành công được ghi **ngay** vào cache (Q4).
  - **Pha B, ghi Qdrant:** chỉ chạy khi **100% đoạn đã có vector** trong cache. Tạo collection mới (nếu còn bản dở dang cùng tên thì xoá đi tạo lại), ghi toàn bộ, rồi kiểm tra (bước 6 ở Q1).
- **Chạy lại** sau lỗi chỉ cần chạy đúng lệnh cũ. Các lô đã có trong cache được bỏ qua (0 request), script tiếp tục từ chỗ dừng.
- **Kiểm tra vector trước khi ghi cache:** đúng số chiều, không phải toàn số 0. Sai thì coi cả lô là lỗi.
- **Alias không bao giờ được chuyển** khi lần nạp chưa xong hoặc chưa đạt kiểm tra.
- **Mỗi lúc chỉ chạy một tiến trình nạp kho.**

**Vì sao:**

- **Phân loại lỗi:** retry lỗi 400 là vô ích, vì gửi lại bao nhiêu lần cũng sai. Còn retry vô hạn khi hết quota ngày thì làm script treo mãi.
- **Hai pha:** phía Qdrant không bao giờ có một collection "dở dang" lẫn với collection hoàn chỉnh. Toàn bộ "tiến độ" nằm ở một chỗ duy nhất là cache, nên chạy lại rất đơn giản. 550 vector × 3072 chiều chỉ khoảng 7 MB, giữ trong bộ nhớ để ghi một lượt là thoải mái.
- **Mã thoát khác 0:** CI (ingest.yml ở GĐ 8) và người chạy đều biết ngay là lần nạp **thất bại**, không lầm tưởng là đã xong.
- **ID tính từ `doc_id + chunk_index` (Q3)** là lớp bảo vệ thứ hai: nếu vì lý do nào đó phải ghi lại vào cùng collection thì cũng không sinh điểm trùng.

**Cái gì có thể hỏng:**

| Lỗi | Hậu quả |
|---|---|
| Ghi vector lỗi (rỗng, sai số chiều) vào cache | Kho hỏng im lặng, và mọi lần chạy sau đều dùng lại vector lỗi. Đã chặn bằng kiểm tra trước khi ghi cache |
| Retry cả lỗi 400 hoặc retry vô hạn | Treo script, tốn thời gian |
| Bỏ qua pha A chưa xong mà vẫn ghi Qdrant | Collection thiếu đoạn; nếu lỡ chuyển alias thì người dùng thấy kho thiếu |
| Hai tiến trình nạp kho chạy cùng lúc | Tranh nhau ghi cache và Qdrant, khó đoán kết quả |
| Hết quota ngày khi đang nạp | Phải đợi sang ngày; chấp nhận, vì cache giữ phần đã làm |

**Kiểm tra bằng cách nào:** unit test với API giả.

- Lô thứ 3 trả 429 cả 3 lần → script dừng, mã thoát khác 0, cache có đúng 2 lô, **collection chưa được tạo**.
- Chạy lại với API giả bình thường → API chỉ bị gọi cho các lô từ thứ 3 trở đi.
- Lỗi 400 → API chỉ bị gọi **một lần**, không retry.
- API trả vector sai số chiều → không ghi vào cache.

Kiểm tra với API thật thì đã có trong bảng kiểm thử của Quy trình 10 bước: *"hết quota giữa lúc nạp → chạy lại tiếp"*.

### Q8. Khi chưa có Ragas, làm sao biết bước tìm kiếm có tốt không?

**Quyết định:** một **bộ tìm thử nhỏ** chấm hoàn toàn bằng code, không cần LLM.

- **Bộ câu:** khoảng 20 câu, viết tay ở Buổi 2 khi đã biết tài liệu nào trong kho. Lưu ở `evals/retrieval_smoke.jsonl`, mỗi dòng có dạng:

  ```json
  {"question": "Mỗi bữa nên ăn bao nhiêu protein?", "lang": "vi", "in_scope": true, "expected_doc_ids": ["issn-protein-2017"]}
  ```

  | Nhóm | Số câu | Để kiểm tra |
  |---|---|---|
  | Cặp Việt–Anh cùng nghĩa | khoảng 5 cặp (10 câu) | Khoảng cách Việt–Anh (Q5) |
  | Câu không dấu, từ lóng | khoảng 3 | Rủi ro ở Q5 |
  | Câu chứa quan niệm cũ | khoảng 2 | Có tìm ra tài liệu **mới** không |
  | Câu ngoài phạm vi | khoảng 5 | Ngưỡng có chặn được không (Q6) |

- **Câu hỏi viết theo cách người dùng thật hỏi**, không chép nguyên văn câu trong tài liệu.
- **Ba chỉ số**, tính bằng script `scripts/retrieval_check.py`:
  - **Hit@5:** tỉ lệ câu trong phạm vi có ít nhất một đoạn thuộc `expected_doc_ids` nằm trong top-5;
  - **MRR:** trung bình của 1/vị trí của đoạn đúng đầu tiên. Đoạn đúng đứng đầu được 1 điểm, đứng thứ 2 được 0,5, không có được 0. Chỉ số này cho biết đoạn đúng có nằm **gần đầu** không;
  - **Tỉ lệ chặn đúng:** số câu ngoài phạm vi bị ngưỡng chặn chia cho tổng số câu ngoài phạm vi.
- **Script in thêm một bảng để đọc bằng mắt:** mỗi câu, top-5 `doc_id` kèm điểm, và đúng hay sai.
- **Chưa đặt mục tiêu cứng.** Lần chạy đầu tiên là **mốc**, ghi vào `NOTES.md`. Mỗi lần đổi chunk, model hay ngưỡng thì chạy lại và so với mốc.
- Đây chính là điều kiện "đạt" của bước 6 ở GĐ 2 (Q1). Sang GĐ 3, bộ câu này được gộp vào golden dataset, và Ragas (Context Precision, Context Recall) thay thế.

**Vì sao:**

- **Bước tìm kiếm có đáp án đúng rõ ràng** (đoạn đúng có nằm trong top-5 không), nên chấm được bằng code: nhanh, miễn phí, ổn định, không cần LLM chấm.
- **Rẻ:** 20 câu chỉ tốn khoảng 1 request embedding (một lô), và từ lần thứ hai thì tốn 0 vì đã có cache.
- **Chấm theo `doc_id` thay vì từng đoạn:** dễ viết tay, và không phải sửa đáp án mỗi khi đổi cách chia đoạn.
- **Tách nhóm câu** để biết **yếu ở đâu** (tiếng Việt? không dấu? quan niệm cũ?), chứ không chỉ có một con số chung.

**Cái gì có thể hỏng:**

| Lỗi | Hậu quả |
|---|---|
| Câu hỏi chép gần nguyên văn từ tài liệu | Luôn tìm đúng; điểm đẹp nhưng vô nghĩa |
| `expected_doc_ids` ghi sai hoặc thiếu (đáp án nằm ở hai tài liệu) | Chấm sai |
| Đúng tài liệu nhưng sai đoạn (đoạn tìm được không chứa ý cần) | Hit@5 vẫn tính là đúng. Phải đọc tay top-1 |
| Ít câu: 1 câu bằng 5% | Dao động lớn; đừng kết luận từ chênh lệch vài phần trăm |
| Chỉnh tham số cho đến khi 20 câu này đẹp | "Học thuộc đề": tốt trên bộ thử, kém với câu thật |

**Kiểm tra bằng cách nào** (kiểm tra chính bộ kiểm tra):

- **Thử phá có chủ đích:** embed câu hỏi bằng một model khác với model của kho. Hit@5 phải **tụt mạnh**. Nếu không tụt, script hoặc bộ câu đang có vấn đề.
- **Câu đối chứng:** các câu ngoài phạm vi phải bị chặn. Một câu chép nguyên văn từ tài liệu phải ra Hit@5 bằng 1 và MRR bằng 1.
- **Chạy hai lần** với cùng kho và cùng câu hỏi phải ra **cùng kết quả**.
- **Đọc tay** top-1 của khoảng 5 câu được chấm "đúng".

## 3. Câu hỏi còn mở

| # | Câu hỏi | Chốt khi |
|---|---|---|
| 1 | ~~Đổi `docs/raw/` hoặc code chia đoạn mà `sources.csv` và config không đổi thì tên collection có đổi không?~~ | **Đã đóng (Buổi 5):** tên = hash **nội dung đưa vào** (model, số chiều, từng point: id, hash chuỗi embed, payload). Đoạn đổi thì ra tên mới, không bao giờ ghi đè collection đang phục vụ |
| 2 | ~~Hash có tính config không liên quan đến nạp kho không?~~ | **Đã đóng (Buổi 5):** không. Đổi prompt, top-k hay ngưỡng không build lại kho |
| 3 | Lần nạp đầu tiên, khi alias chưa tồn tại: `/ask` trả gì? | Buổi 6 |
| 4 | ~~PDF parse ra text phẳng, không có tiêu đề mục: tách mục bằng cách nào?~~ | **Đã đóng (Buổi 3):** kho toàn JATS XML, không có PDF; mở lại khi kho có PDF |
| 5 | ~~Bảng: mỗi dòng một đoạn, chuyển thành câu, hay không nạp?~~ | **Đã đóng (Buổi 3):** không nạp bảng ở GĐ 2 |
| 6 | ~~Model embedding: có model nào hợp hơn `gemini-embedding-001` không?~~ | **Đã đóng (Buổi 4):** giữ `gemini-embedding-001`, 3072 chiều. Bài thực hành: câu tiếng Việt chỉ kém câu tiếng Anh 0,01–0,03, so với 0,10–0,13 của `gemini-embedding-2` |
| 7 | Tách `out_of_scope` khỏi `no_answer` bằng cách nào: thêm bước LLM phân loại phạm vi (tốn 1 lần gọi), hay so vector câu hỏi với vài câu mô tả phạm vi (không tốn thêm request)? Bộ eval GĐ 3 có 15 câu ngoài phạm vi; khi chấm cần chấp nhận cả hai status cho đến khi chốt | GĐ 3 |
| 8 | ~~Tên model embedding đặt ở `config.yaml` hay `.env`?~~ | **Đã đóng (Buổi 4):** `config.yaml`, khối `embedding`. Không thêm `EMBED_MODEL` vào `.env.example` |

### 3.1 Quyết định đã chốt ở Buổi 3 (parse và chia đoạn)

| Quyết định | Lý do |
|---|---|
| Nguồn là **JATS XML** từ Europe PMC; parse bằng `xml.etree.ElementTree` theo thẻ `<sec>`, `<title>`, `<p>` | Giữ được mục để cắt theo mục và trích dẫn đến mục |
| **Bỏ bảng**, hình, công thức, số trích dẫn `[1]` | Tập trung vào kết luận chính viết bằng văn xuôi; bảng bị cắt vụn thì mất tiêu đề cột |
| **Giữ mục Methods** | Có thông tin hữu ích (liều dùng, đối tượng); đo bằng bộ tìm thử ở Buổi 6 trước khi quyết bỏ |
| Bỏ mục hành chính (cảm ơn, tài trợ, xung đột lợi ích, tác giả, tài liệu tham khảo) và tóm tắt phụ (highlights, graphical) | Không có kiến thức người dùng hỏi; tóm tắt phụ lặp ý |
| **Tạm giữ** 2000 / 200 / 300 ký tự | Chưa có eval để so; thử lại ở GĐ 7 (mục 4) |

### 3.2 Quyết định đã chốt ở Buổi 4 (embedding và cache)

| Quyết định | Lý do |
|---|---|
| `gemini-embedding-001`, 3072 chiều; tên model và số chiều trong `config.yaml` | Chênh lệch Việt–Anh nhỏ nhất; đổi model thì `config_hash`, khoá cache và ngưỡng cùng đổi theo một chỗ |
| Quota gói miễn phí (AI Studio, 2026-12-07): **100 RPM, 30.000 TPM** | Giới hạn chặt nhất với kho này là TPM |
| **Lô 20 đoạn** (khoảng 7.500 token), giãn nhịp **20.000 token/phút** | TPM tính theo cửa sổ trượt 60 giây: cần `tokens_per_minute + một lô ≤ 30.000`. Lô 50 đoạn (khoảng 19.000 token) sẽ làm hai lô liền nhau vượt 30.000 |
| Cache SQLite `.cache/embeddings.sqlite`, khoá (sha256, model, số chiều), ghi sau mỗi lô trong một transaction | ADR-015; dừng giữa chừng thì chạy lại làm tiếp, 0 request cho phần đã xong |
| Kiểm tra vector trước khi cache (số chiều, NaN/inf, toàn số 0, đủ số vector) | Q7: không bao giờ cache vector hỏng |
| **Giữ tiền tố `title › section`** khi embed (`ingest/embed.py`, hàm `embed_text`); chuỗi đã ghép là khoá cache. Chốt 2026-12-07, sau khi phát hiện sơ đồ ô 4a ghi ngược với Q2 | Tên bài và tên mục là chữ có nghĩa, giúp đoạn nói rõ chủ đề mà không tốn thêm request. Chưa có số đo → thử lại ở GĐ 7 (mục 4) |

### 3.3 Quyết định đã chốt ở Buổi 5 (Qdrant và alias)

| Quyết định | Lý do |
|---|---|
| `qdrant/qdrant:v1.20.3` trong compose, volume `qdrant_data`; client `qdrant-client==1.20.0` | Ghim phiên bản; dữ liệu còn sau `docker compose down` |
| Tên `gym_` + 8 hex hash nội dung; chạy lại thì dùng lại, tải 0 điểm | Câu hỏi mở #1, #2 |
| Kiểm tra trước khi đổi alias: số điểm, số chiều, 3 payload mẫu; đổi alias trong 1 request; giữ collection cũ | Q1. Kiểm tra chất lượng tìm kiếm bằng smoke set để sang Buổi 6 |
| `GET /ready` (200/503) tách khỏi `/health`; healthcheck compose vẫn dùng `/health` | Qdrant chết thì API không bị khởi động lại liên tục |

## 4. Hướng mở rộng

- **Contextual retrieval:** trước khi embed, gọi LLM viết 1–2 câu đặt đoạn vào ngữ cảnh tài liệu. Tốn 1 lần gọi LLM cho mỗi đoạn, nên chỉ thử khi đã có eval để đo lợi ích (GĐ 7).
- **Thử lại kích thước đoạn** (quyết định Buổi 3): so vài cấu hình, ví dụ 1000 / 2000 / 3000 ký tự và overlap 0 / 10% / 20%, bằng bộ tìm thử (Hit@5, MRR) và eval (GĐ 3+). Mỗi cấu hình là một collection riêng; vector lấy từ cache nếu text không đổi.
- **Bỏ mục Methods:** so Hit@5 khi có và khi không có Methods.
- **Có / không tiền tố `title › section`** khi embed: so Hit@5, MRR. Phiên bản không tiền tố tốn khoảng 30 request (598 đoạn); vector có tiền tố vẫn nằm trong cache.
