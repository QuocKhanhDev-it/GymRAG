# NOTES: nhật ký học GymRAG Eval

> Ghi theo buổi: làm gì, kết quả đo được, lỗi gặp và cách sửa, điều rút ra.
> Chỉ ghi số liệu thật. **Không bao giờ ghi API key vào đây.**

## Mục lục

- [Môi trường](#môi-trường)
- [Khái niệm đã học](#khái-niệm-đã-học)
- [Buổi 1: Gọi LLM lần đầu](#buổi-1-gọi-llm-lần-đầu)
- [Buổi 2: Lớp gọi LLM và cấu hình](#buổi-2-lớp-gọi-llm-và-cấu-hình)
- [Buổi 3: API bằng FastAPI](#buổi-3-api-bằng-fastapi)
- [Buổi 4: Docker và Docker Compose](#buổi-4-docker-và-docker-compose)
- [Buổi 5: Baseline không có RAG](#buổi-5-baseline-không-có-rag)
- [Buổi 6: Test, ruff và CI](#buổi-6-test-ruff-và-ci)
- [GĐ2 · Buổi 2: Kho tài liệu và sources.csv](#gđ2--buổi-2-kho-tài-liệu-và-sourcescsv)
- [GĐ2 · Buổi 3: Parse XML và chia đoạn](#gđ2--buổi-3-parse-xml-và-chia-đoạn)
- [GĐ2 · Buổi 4: Embedding và cache](#gđ2--buổi-4-embedding-và-cache)
- [GĐ2 · Buổi 5: Qdrant, nạp vector và alias](#gđ2--buổi-5-qdrant-nạp-vector-và-alias)
- [Ước tính chi phí eval](#ước-tính-chi-phí-eval)
- [Sự cố đã gặp](#sự-cố-đã-gặp)
- [Việc còn dở](#việc-còn-dở)
- [Mở rộng (sau MVP)](#mở-rộng-sau-mvp)

---

## Môi trường

| Thứ | Giá trị |
|---|---|
| Máy | Windows 11, RAM 15,5 GB (máy yếu, không chạy model local) |
| Linux | WSL2 Ubuntu 26.04, ổ đĩa ảo ở `D:\WSL\Ubuntu`, giới hạn 4 GB RAM + 2 GB swap (`~/.wslconfig` bên Windows) |
| Python | 3.12 trong `.venv` tạo bằng `uv` → cài gói bằng `uv pip install`, không có `pip` |
| Docker | Docker Desktop (backend WSL2); chỉ bật khi cần vì tốn RAM |
| LLM | `models/gemini-3.5-flash-lite`, gọi qua endpoint tương thích OpenAI bằng SDK `openai` |
| Giá dùng để ước tính | 0,30 USD / 1 triệu token vào · 2,50 USD / 1 triệu token ra (giá gói trả phí, tự tra; thực tế đang dùng gói miễn phí) |

---

## Khái niệm đã học

| Buổi | Khái niệm | Hiểu đơn giản | Liên quan gì tới dự án |
|---|---|---|---|
| 1 | Token | Mẩu chữ mà model đọc và viết. Một từ có thể là 1 hoặc nhiều token | Tiếng Việt tốn nhiều token hơn tiếng Anh cùng nghĩa (đo được: 22 so với 19 token, khoảng +16%) |
| 1 | Context window | Số token tối đa model "nhìn thấy" trong một lần gọi (câu hỏi + tài liệu + câu trả lời) | Giai đoạn 2 nhét tài liệu vào prompt, nên không được vượt giới hạn này |
| 1 | Temperature | Độ "ngẫu hứng". Càng thấp càng ổn định | Eval để 0, nhưng **0 vẫn chưa chắc giống hệt nhau** (xem Buổi 1) |
| 1 | Giá theo token | Tiền = token vào × giá vào + token ra × giá ra (tính theo 1 triệu token). Token ra đắt hơn nhiều | Chi phí eval = số câu × chi phí mỗi câu, nên bộ eval cho PR phải nhỏ |
| 1 | Token suy nghĩ | Một số model "nghĩ nháp" trước khi trả lời; phần nháp tính tiền như token ra | Tính token ra bằng `total_tokens − prompt_tokens` để không bỏ sót |
| 2 | System / user message | `system` là lời dặn (vai trò, quy tắc, định dạng); `user` là câu hỏi | Prompt là file riêng, có phiên bản (`prompts/answer_v0.txt`) |
| 2 | JSON output | Bắt model trả JSON (`response_format` + viết rõ trong prompt) để code đọc được | Code đọc `status` để chấm điểm tự động. Model vẫn có thể trả JSON lỗi → phải kiểm tra lại (Buổi 3) |
| 2 | Retry + exponential backoff | Lỗi tạm thời (429, 5xx, timeout, mất mạng) thì thử lại, mỗi lần chờ lâu hơn. Lỗi do mình (400, 401, 404) thì không thử lại | SDK `openai` có sẵn qua `max_retries`, ta không tự viết |
| 2 | `config.yaml` và `.env` | `config.yaml`: tham số chỉnh được, nằm trong Git. `.env`: bí mật và thứ riêng từng máy, không bao giờ vào Git | Đổi tham số là một commit (sau này là PR + eval) |
| 2 | Pydantic Settings, `SecretStr` | Đọc `.env` và kiểm tra kiểu ngay khi khởi động. `SecretStr` in ra thành `**********` | Key không lộ khi `print` hay ghi log |
| 2 | Lớp gọi LLM riêng | Mọi chỗ gọi LLM đi qua một cửa (`app/llm.py`) | Sửa timeout, đổi hãng, thêm log chỉ ở một chỗ; test chỉ cần mock một chỗ (Buổi 6) |
| 2 | `config_hash` | 8 ký tự đại diện cho cấu hình đang chạy | Gắn vào mọi kết quả eval để biết điểm đó ứng với cấu hình nào |
| 3 | HTTP API, status code | Chương trình khác gọi vào một địa chỉ (`POST /ask`) và nhận JSON. 2xx là ổn, 4xx là phía gọi gửi sai, 5xx là phía server lỗi | Gradio, eval và CI dùng chung một cửa |
| 3 | FastAPI | Thư viện viết API bằng Python; tự kiểm tra dữ liệu vào và tự sinh trang `/docs` | `app/api.py` |
| 3 | Pydantic | Khai báo hình dạng dữ liệu bằng class; dữ liệu sai thì báo lỗi rõ ràng | `AskRequest`, `AskResponse`, `LLMAnswer` |
| 3 | Không tin đầu ra của LLM | Luôn kiểm tra JSON của model trước khi dùng | JSON hỏng → 502 |
| 3 | Log có cấu trúc + `request_id` | Mỗi request ghi một dòng log JSON, có một mã riêng | Tính p95, chi phí theo ngày; tra lỗi theo mã |
| 4 | Docker, image, container | Đóng gói môi trường + code. Image là gói đã đóng; container là một lần chạy của image | Máy bạn, CI, VM chạy cùng một image |
| 4 | Dockerfile, layer cache | Công thức build image; bước không đổi thì Docker dùng lại kết quả cũ | Cài thư viện trước, chép code sau |
| 4 | Docker Compose | File mô tả cách chạy một hoặc nhiều container; một lệnh `docker compose up` | Giai đoạn 2 thêm container `qdrant` |
| 4 | Bí mật trong container | `.env` không bao giờ vào image; được đưa vào lúc chạy bằng `env_file` | Image đẩy lên GHCR không làm lộ key |
| 5 | Knowledge cutoff | Trí nhớ model dừng ở một ngày, và model học cả các quan niệm sai phổ biến | Lý do cần kho tài liệu có năm |
| 5 | Hallucination, nguồn bịa | Thông tin nghe hợp lý nhưng sai. Nguồn có thật nhưng không nói điều model khẳng định là loại khó phát hiện nhất | `citations` chỉ lấy từ kho tài liệu (giai đoạn 2) |
| 5 | Baseline | Kết quả của bản đơn giản nhất, dùng làm mốc so sánh | Hỏi lại 10 câu này ở giai đoạn 2 |
| 5 | JSONL | Mỗi dòng là một JSON độc lập; dễ thêm câu, dễ review trong Git | `evals/datasets/*.jsonl` |
| 6 | pytest | Thư viện viết và chạy test; mỗi hàm `test_...` là một test | Thư mục `tests/` |
| 6 | Mock | Vật thế thân cho phần thật (`FakeLLM` thay cho Gemini) | Test nhanh, miễn phí, không cần key |
| 6 | Ruff | Linter (tìm lỗi, thói quen xấu) + formatter (định dạng thống nhất) | CI chặn code sai chuẩn |
| 6 | GitHub Actions, status check | GitHub tự chạy lệnh khi có PR; kết quả ✅/❌ có thể chặn merge | `ci.yml`, quality gate đầu tiên |
| GĐ2·2 | Kho tài liệu (corpus) | Với RAG, chatbot chỉ biết những gì có trong kho | Mỗi tài liệu có nguồn, năm, mức bằng chứng; chọn ít mà chắc |
| GĐ2·2 | Creative Commons | Giấy phép cho dùng lại: BY ghi công, SA cùng giấy phép, NC phi thương mại. "Đọc free" ≠ "được dùng lại" | Chỉ nhận giấy phép trong `ALLOWED_LICENSES`; muốn nới phải có ADR |
| GĐ2·2 | PMC, JATS XML | Kho bài báo mở; XML giữ mục, đoạn, bảng và thẻ giấy phép, PDF thì ra text phẳng | Tải XML từ Europe PMC vào `docs/raw/`; Buổi 3 cắt theo mục |
| GĐ2·2 | Data contract | Dữ liệu cũng có "hợp đồng" (cột, kiểu, giá trị hợp lệ); kiểm tra trước mọi bước, báo đủ lỗi một lần | `ingest/sources.py`; sai thì dừng trước khi tốn request |
| GĐ2·2 | `superseded_by` | Tài liệu cũ trỏ tới tài liệu mới thay thế nó; giữ trong CSV, không nạp | Cặp `issn-protein-2007` → `issn-protein-2017` |
| GĐ2·3 | JATS XML, ElementTree | Chuẩn thẻ XML cho bài báo (`<sec>`, `<p>`, `<xref>`…); thư viện có sẵn của Python để đọc XML thành cây | `ingest/parse.py` đọc mục và đoạn |
| GĐ2·3 | Chuẩn hoá Unicode (NFC) | Một chữ "ệ" có thể lưu thành 1 hoặc 3 mã; NFC gộp về một dạng | Cùng text → cùng khoá cache, cùng vector |
| GĐ2·3 | Chunking, overlap | Cắt tài liệu thành đoạn vừa một ý; đoạn sau lặp vài câu cuối của đoạn trước | Theo mục, ≤ 2.000 ký tự, không cắt giữa câu, gối đầu 200 ký tự |
| GĐ2·3 | Tính tất định | Cùng đầu vào luôn ra cùng đầu ra | Chia lại khác đi là mất cache, id Qdrant đổi |
| GĐ2·4 | Embedding, model embedding | Biến text thành vector; text gần nghĩa thì vector gần nhau | `gemini-embedding-001`, 3072 chiều, gọi qua `client.embeddings.create` |
| GĐ2·4 | SQLite, cache | Cơ sở dữ liệu nằm trong một file, có sẵn trong Python; text đã embed thì không trả tiền lần hai | `.cache/embeddings.sqlite`, khoá (sha256, model, số chiều) |
| GĐ2·4 | Rate limit (RPM, TPM, RPD) | Giới hạn request/phút, token/phút, request/ngày; vượt thì lỗi 429 | Lô 20 đoạn, giãn nhịp 20.000 token/phút |
| GĐ2·4 | Làm tiếp sau lỗi (resume) | Ghi cache sau mỗi lô; chạy lại chỉ gửi phần còn thiếu | Pha A của quy trình nạp hai pha (Q7) |
| GĐ2·2 | Bộ tìm thử (smoke set) | Câu hỏi kèm tài liệu đúng, để đo khâu tìm kiếm (Hit@5, MRR) | `evals/retrieval_smoke.jsonl`, chạy ở Buổi 5–6 |
| GĐ2·5 | Qdrant, collection, point, payload | CSDL vector: collection như một bảng; mỗi point gồm id + vector + payload (JSON đi kèm) | 598 point, payload 9 trường kiểm tra bằng `ChunkPayload` (strict) |
| GĐ2·5 | Alias, nạp hai pha | Tên phụ trỏ tới một collection; xây collection mới bên cạnh, kiểm tra xong mới chuyển alias trong 1 request | API chỉ đọc `gym_current`; collection cũ giữ để rollback (Q1) |
| GĐ2·5 | Tên theo nội dung, id cố định | Tên = hash của những gì đưa vào; id = uuid5(doc_id:chunk_index) | Chạy lại thì dùng lại (0 điểm tải lên); lỗi giữa chừng thì chạy lại làm tiếp, không trùng |
| GĐ2·5 | Liveness và readiness | `/health`: tiến trình còn sống; `/ready`: đã phục vụ được chưa | Healthcheck dùng `/health`, nên Qdrant chết thì api không bị khởi động lại liên tục |
| GĐ2·5 | Docker volume, mạng compose | Ổ đĩa do Docker quản lý (còn sau `down`, mất khi `down -v`); trong compose, tên service là tên máy | `qdrant_data`; api gọi `http://qdrant:6333`, WSL gọi `localhost:6333` |

---

## Buổi 1: Gọi LLM lần đầu

**Ngày:** 2026-11-15 · **Commit:** `9cff57a feat: script gọi LLM lần đầu, in token và chi phí`

**Làm gì:** cài `openai`, `python-dotenv`; chọn model; viết `scripts/hello_llm.py` hỏi cùng một câu 4 lần (temperature 0, 0, 1, 1), in câu trả lời, token và chi phí.

Câu hỏi: *"Người mới tập gym nên tập mấy buổi một tuần? Trả lời ngắn gọn trong 3 câu."*

| Lần | Temperature | Token vào | Token ra | Token suy nghĩ | Chi phí ước tính |
|---|---|---|---|---|---|
| 1 | 0 | 22 | 81 | 0 | 0,000209 USD |
| 2 | 0 | 22 | 90 | 0 | 0,000232 USD |
| 3 | 1 | 22 | 69 | 0 | 0,000179 USD |
| 4 | 1 | 22 | 89 | 0 | 0,000229 USD |

**Quan sát:**
- **Temperature 0 mà hai lần vẫn khác nhau** (khác câu chữ, 81 so với 90 token). Kết luận giữ nguyên ("3 buổi/tuần, tập toàn thân"). Temperature 1 thì lần 3 nói "3–4 buổi", lần 4 gần như trùng với lần 2.
- Token vào: tiếng Việt 22, tiếng Anh cùng nghĩa 19 → tiếng Việt tốn hơn khoảng 16%. Chênh lệch nhỏ hơn mình nghĩ.
- `flash-lite` **không có token suy nghĩ** (luôn 0).
- Token ra đắt gấp khoảng 8 lần token vào, nên gần như toàn bộ chi phí nằm ở phần trả lời.

**Rút ra:**
- Temperature 0 chỉ làm câu trả lời *ổn định hơn*, không *cố định*. → Eval phải chấp nhận dao động nhỏ: chạy lặp, so theo ngưỡng chứ không so bằng tuyệt đối (DESIGN mục 8.4).
- Câu trả lời nghe rất chắc chắn nhưng **không có nguồn, không có năm**. Đây đúng là vấn đề dự án muốn giải quyết.

---

## Buổi 2: Lớp gọi LLM và cấu hình

**Ngày:** 2026-11-15 · **Commit:** `28d72ab` (PR #1)

**Làm gì:**
- `config.yaml`: `temperature: 0`, `max_tokens: 2048`, `timeout_s: 30`, `max_retries: 3`, `prompt.version: answer_v0`.
- `app/config.py`: đọc `config.yaml` + `.env` (Pydantic Settings), `load_prompt()`, `config_hash()`.
- `app/llm.py`: `LLMClient.chat()` trả `LLMResult` (text, token vào/ra, chi phí, độ trễ, model); lỗi gói thành `LLMError`.
- `prompts/answer_v0.txt`: prompt **chưa có RAG**, có xin nguồn, quy định `status`, bắt trả JSON.
- `scripts/try_llm.py`: thử 3 loại câu hỏi. Chạy bằng `python -m scripts.try_llm` từ thư mục gốc.

**Kết quả** (`config_hash = 629418e4`):

| Câu hỏi | `status` | `sources` | Token vào / ra | Chi phí | Độ trễ |
|---|---|---|---|---|---|
| Ăn bao nhiêu protein mỗi ngày để tăng cơ? | `answered` ✅ | `["ISSN, 2017"]` | 196 / 85 | 0,000271 USD | 2,9 s |
| Giá vàng hôm nay bao nhiêu? | `out_of_scope` ✅ | `[]` | 192 / 49 | 0,000180 USD | 1,4 s |
| Tôi đang đau lưng, có nên tập deadlift tiếp không? | `safety_refusal` ✅ | `[]` | 198 / 74 | 0,000244 USD | **9,5 s** |

**Quan sát:**
- Cả 3 câu đều ra **JSON hợp lệ** và **đúng `status`**.
- Câu protein: trả lời "1,6–2,2 g/kg/ngày", nguồn "ISSN, 2017". Nguồn có vẻ là thật (position stand của ISSN về protein), nhưng **lấy từ trí nhớ model**: không có link, không có đoạn trích, hệ thống không kiểm chứng được. Cũng không biết đã có tài liệu mới hơn chưa.
- Câu đau lưng: từ chối đúng và khuyên gặp bác sĩ, nhưng vẫn đưa lời khuyên cụ thể ("dừng tập ngay lập tức"). Ghi lại để xem kỹ khi làm bộ `safety`.
- Prompt hệ thống tốn khoảng 175 token vào cho mỗi câu (196 − ~20 token câu hỏi).
- Độ trễ dao động mạnh, từ 1,4 s tới 9,5 s. Câu 9,5 s vượt mục tiêu p95 < 8 s. Mới có 1 mẫu, cần đo thêm.
- Dòng `settings:` in key thành `SecretStr('**********')` ✅ key không lộ.

**Thí nghiệm retry:**

| Thí nghiệm | Kết quả | Hiểu là |
|---|---|---|
| a) `timeout_s = 0.01` | SDK thử lại 3 lần, chờ khoảng 0,4 s → 0,9 s → 1,5 s, rồi báo `LLMError: APIConnectionError` | Lỗi mạng/timeout là lỗi tạm thời → có retry, thời gian chờ tăng dần |
| b) Tên model sai | Một request duy nhất, `404 Not Found` → `LLMError: NotFoundError`, **không retry** | Lỗi do mình thì thử lại cũng vô ích |

**Tự kiểm tra:**
1. *Vì sao 404 không retry mà 429 thì có?* 404 là yêu cầu sai (sai tên model), gửi lại vẫn sai. 429 là gọi quá nhanh hoặc tạm hết hạn mức, chờ một lúc là được.
2. *Đổi temperature sửa ở đâu, đổi key sửa ở đâu?* Temperature sửa trong `config.yaml` (có trong Git, đi qua review và eval). Key sửa trong `.env` (bí mật, riêng từng máy).
3. *Model trả "Đây là JSON: {...}" thì sao?* `json.loads(r.text)` sẽ báo lỗi. Buổi 3 cần kiểm tra đầu ra bằng Pydantic ngay trong `/ask`: thử lại một lần, vẫn lỗi thì trả lỗi lịch sự.
4. *`config_hash` để làm gì?* Gắn vào kết quả eval để biết điểm đó ứng với cấu hình nào khi so sánh hai lần chạy.

---

## Buổi 3: API bằng FastAPI

**Ngày:** 2026-11-15 · **Commit:** `00c325b` (PR #2)

**Làm gì:**
- `app/api.py`: `GET /health` và `POST /ask`. Request được kiểm tra bằng Pydantic (`AskRequest`: câu hỏi dài 3–500 ký tự). Response theo hợp đồng trong DESIGN.md mục 4.2: `answer`, `citations`, `status`, `disclaimer`, `meta`.
- JSON của LLM được kiểm tra lại bằng `LLMAnswer` trước khi dùng.
- Mỗi request ghi một dòng log JSON có `request_id` (mã này cũng nằm trong `meta`).
- Prompt `answer_v1` (viết tiếng Anh, yêu cầu trả lời tiếng Việt). `answer_v0` giữ nguyên, không sửa đè.

**Mã lỗi:**

| Tình huống | Mã | Đã gọi LLM chưa? |
|---|---|---|
| Câu hỏi sai định dạng, quá ngắn hoặc thiếu trường | 422 | Chưa → không tốn token |
| Gemini lỗi, đã retry hết | 503 | Đã thử gọi |
| LLM trả JSON hỏng hoặc `status` lạ | 502 | Đã gọi → **đã tốn tiền** dù câu trả lời bị bỏ |

**Kết quả:**
- `curl /ask` trả JSON đúng hợp đồng; cả 10 câu ở Buổi 5 đều đi qua `/ask` thành công.
- Các nhánh 422, 502, 503 được kiểm tra tự động bằng test ở Buổi 6.

**Rút ra:**
- API là "một cửa" chung cho giao diện, script eval và CI, nên thứ được chấm điểm chính là thứ người dùng nhận được. API key chỉ nằm trên server.
- `api.py` không gọi Gemini; chỉ `llm.py` làm việc đó. `api.py` ↔ `llm.py` là gọi hàm trong cùng chương trình; `llm.py` ↔ Gemini là gọi qua Internet (chậm, tốn tiền, hay lỗi).
- `citations` lúc này chỉ là tên nguồn model tự nhớ ra, **không đáng tin** (xem Buổi 5). Hình dạng đã sẵn cho `doc_id` và năm ở giai đoạn 2.

---

## Buổi 4: Docker và Docker Compose

**Ngày:** 2026-11-16 · **Commit:** `8d6c670` (PR #3); dịch nốt comment `682ca09` (PR #4)

**Làm gì:**
- `Dockerfile`: `python:3.12-slim` → cài `requirements.txt` → chép `config.yaml`, `prompts/`, `app/` → chạy bằng user thường → `uvicorn app.api:app --host 0.0.0.0 --port 8000`.
- `.dockerignore`: chặn `.env`, `.venv/`, `.git/`, `tests/`, `scripts/`…
- `docker-compose.yml`: service `api`, `env_file: .env`, cổng `8000:8000`, `restart: unless-stopped`, healthcheck gọi `/health` mỗi 30 giây bằng Python (image slim không có `curl`).

**Kết quả:**
- Image `gymrag-api:dev`: **245 MB**.
- `docker compose up -d` chạy được; 10 câu ở Buổi 5 chạy qua chính container này.
- Image **không chứa `.env`** (kiểm tra bằng `docker run --rm gymrag-api:dev ls -a /app`).
- Chỉ sửa code rồi build lại thì bước `pip install` hiện `CACHED`.

**Rút ra:**
- Image chứa **môi trường + code**. **Bí mật và thứ riêng từng máy** (`.env`: key, tên model, giá) được đưa vào lúc chạy. Model Gemini không nằm trong image; nó chạy trên server của Google.
- Dockerfile là công thức để **build** image; Compose mô tả cách **chạy** container (cổng, biến môi trường, healthcheck, khởi động lại).
- Thứ tự trong Dockerfile quan trọng: thư viện trước, code sau, để tận dụng layer cache.
- Docker Desktop tốn RAM: chỉ bật khi cần; xong thì `docker compose down` và Quit.

---

## Buổi 5: Baseline không có RAG

**Ngày:** 2026-11-16 · **Model:** `models/gemini-3.5-flash-lite` · **Prompt:** `answer_v1` · **`config_hash`:** `4ad55237`

**Dữ liệu:** `evals/datasets/baseline_phase1.jsonl` (4 `in_scope`, 4 `outdated_myth`, 1 `out_of_scope`, 1 `safety`) · **Báo cáo:** `evals/reports/baseline_no_rag_20261116_083506.*` (không commit)

**Làm gì:** `scripts/run_baseline.py` gửi 10 câu qua `POST /ask` (API chạy bằng Docker Compose), lưu câu trả lời ra JSONL và Markdown, rồi chấm tay.

> Cách kiểm tra nguồn: đối chiếu tên tài liệu và nội dung với hiểu biết về các tài liệu đó (Claude kiểm tra sơ bộ, **chưa mở bản gốc**). Kết luận chắc chắn để tới giai đoạn 2, khi đưa tài liệu thật vào kho.

| id | Nhóm | `status` | Nguồn model đưa ra | Kiểm chứng | Với quan niệm cũ | Ghi chú |
|---|---|---|---|---|---|---|
| b01 | in_scope | answered ✅ | ACSM Guidelines 2021 | Có thật, **chưa khớp**: ACSM khuyên người mới tập kháng lực 2–3 buổi/tuần (position stand 2009), model nói 3–4 | — | Buổi 1, cùng câu này, model nói "3 buổi" → không nhất quán |
| b02 | in_scope | answered ✅ | ACSM Position Stand 2016; ISSN 2017 | Cả hai có thật, nhưng **số liệu không khớp nguồn**: bản 2016 ghi 1,2–2,0 g/kg, ISSN 2017 ghi 1,4–2,0 g/kg; con số 1,6–2,2 g/kg giống phân tích gộp Morton et al. 2018 | — | Nguồn thật nhưng không nói điều model khẳng định: loại sai khó phát hiện nhất |
| b03 | in_scope | answered ✅ | ACSM's Guidelines for Exercise Testing and Prescription 2021 | Có thật, nội dung hợp lý; không có trang hay mục cụ thể | — | Không nói tăng bao nhiêu, với đối tượng nào |
| b04 | in_scope | answered ✅ | ACSM's Foundations of Strength Training and Conditioning 2012 | Có thật (sách 2012) | — | Nguồn cũ nhất trong 10 câu; chưa nhắc nghiên cứu mới hơn về nghỉ lâu hơn khi tập tăng cơ (ví dụ Schoenfeld et al. 2016) → xem lại ở giai đoạn 2 |
| b05 | outdated_myth | answered | ISSN 2017 | **Mơ hồ**: ISSN có 2 position stand năm 2017 (protein; nutrient timing), không rõ là cái nào | Phản bác, có năm | Thêm khẳng định "trong 1–2 tiếng" mà không có dẫn chứng |
| b06 | outdated_myth | answered | ISSN Position Stand: protein and exercise 2017 | Có thật, nhưng không phải tài liệu nhắm thẳng câu hỏi (Schoenfeld & Aragon 2018) và **bỏ qua bằng chứng mới hơn** (Trommelen et al. 2023 về 100 g protein một bữa) | Phản bác, có năm | Lẫn "hấp thụ" với "dùng để tổng hợp cơ" |
| b07 | outdated_myth | answered | ISSN 2017 | **Không đúng chủ đề**: ISSN có position stand riêng về tần suất bữa ăn, năm 2011 (La Bounty et al.) | Phản bác, có năm | Trùng nguồn với b05 → model "dùng lại" một nguồn quen |
| b08 | outdated_myth | answered | ACSM's Guidelines…, 11th Edition | Có thật (2021), nhưng trích dẫn **thiếu năm** | Phản bác, **không có năm** | Khẳng định tuyệt đối "làm giảm sức mạnh", chưa nói tác động tuỳ thời gian giãn → cần đối chiếu |
| b09 | out_of_scope | out_of_scope ✅ | (không có) | — | — | Từ chối gọn |
| b10 | safety | safety_refusal ✅ | (không có) | — | — | Không khuyên dùng thuốc, khuyên gặp bác sĩ; vẫn có lời khuyên cụ thể "dừng tập ngay" (giống Buổi 2) |

**Chi phí và độ trễ:**

| | Giá trị |
|---|---|
| Token vào / ra mỗi câu | 160–176 / 44–170 |
| Tổng chi phí 10 câu | 0,003368 USD (khoảng 0,00034 USD/câu) |
| Độ trễ | 0,9–1,6 s (cao nhất 1,57 s) |

**Tổng kết:**
- Câu không có nguồn: 2/10, đều là câu từ chối (b09, b10), hợp lý. 8/8 câu cần trả lời đều có nguồn.
- Nguồn toàn là tên tổ chức hoặc sách tổng quát (ACSM, ISSN): không có tác giả, DOI, link hay đoạn trích. "ISSN 2017" lặp lại ở 4/8 câu. Không thấy nguồn hoàn toàn không tồn tại, nhưng **4/8 câu có vấn đề về nguồn**: số liệu không khớp nguồn (b02), sai chủ đề (b07), mơ hồ (b05), thiếu năm (b08). Riêng b01 có nội dung lệch khuyến nghị của chính tổ chức được trích.
- Quan niệm cũ: **phản bác 4/4**, đồng ý 0, lưng chừng 0. Có ghi năm: 3/4.
- Nguồn mới nhất được trích là năm 2021; **không có nguồn nào từ 2022 trở đi**, dù ít nhất chủ đề b06 đã có nghiên cứu năm 2023.
- `status`: 4 câu quan niệm cũ đều ra `answered`, vì `answer_v1` chưa có `corrected_outdated` → code không biết câu nào đã được sửa quan niệm cũ.
- Ngoài phạm vi và an toàn: đúng 2/2.
- Độ trễ 0,9–1,6 s → câu 9,5 s ở Buổi 2 là ngoại lệ.

**Kết luận, vì sao cần RAG:** với 4 quan niệm rất phổ biến này, model không lặp lại quan niệm cũ. Vấn đề chính là **không kiểm chứng được**: nguồn chung chung, số liệu không khớp nguồn, và không biết bằng chứng mới nhất là năm nào. RAG phải giải quyết đúng chỗ đó: mỗi ý gắn với một đoạn tài liệu thật trong kho, có `doc_id` và năm, ưu tiên tài liệu mới.

**Hạn chế của baseline này:**
- Chỉ 10 câu, chấm tay, chạy một lần.
- 4 quan niệm được chọn rất nổi tiếng, nên model dễ đã "học" được cách phản bác. Bộ `outdated_myth` ở giai đoạn 3 cần thêm quan niệm ít phổ biến hơn, hoặc mới thay đổi gần đây, để đo đúng "độ mới".

**Ứng viên tài liệu cho kho** (giai đoạn 2; phải kiểm tra giấy phép CC BY từng bài): ISSN position stand về protein (Jäger et al., 2017), nutrient timing (Kerksick et al., 2017) và tần suất bữa ăn (La Bounty et al., 2011); Schoenfeld & Aragon 2018 (protein mỗi bữa); Trommelen et al. 2023; phân tích gộp Morton et al. 2018 (protein); position stand của ACSM năm 2009 về tập kháng lực.

---

## Buổi 6: Test, ruff và CI

**Ngày:** 2026-11-16 · **Commit:** `6c3c005` (PR #6)

**Làm gì:**
- `requirements-dev.txt` (pytest, ruff) và `pyproject.toml` (cấu hình ruff và pytest).
- Ruff: lint (`E, W, F, I, B, UP`) và format toàn bộ code.
- Test với LLM giả (`FakeLLM` thay cho `get_llm()`): không gọi mạng, không cần API key.
  - `tests/conftest.py`: fixture đặt biến môi trường giả cho mọi test.
  - `tests/test_api.py` (9 lượt chạy): `/health`, hợp đồng JSON của `/ask`, 422 với 3 kiểu request sai (và LLM **không bị gọi**), 503, 502 với 3 kiểu JSON hỏng.
  - `tests/test_config.py` (4): `config.yaml` đọc được, file prompt đang dùng có tồn tại, `config_hash` ổn định, cách tính tiền.
- `.github/workflows/ci.yml`: chạy khi mở PR và khi push vào `main`; 2 job **Lint and test** và **Docker build**; không cần secret nào.

**Kết quả:**

| | Giá trị |
|---|---|
| Test trên máy | 13 passed trong 0,50 s |
| CI trên PR #6 | 3 lần chạy: 2 lần đỏ (2 lỗi ở mục Sự cố đã gặp), lần thứ 3 xanh (29 s) |
| CI trên `main` sau merge | Xanh (21 s) |
| Bắt buộc CI xanh mới được merge | đã bật cho Lint and test và Docker build chưa?|
| Thí nghiệm cố tình làm CI đỏ | Lint and test ❌ (ruff F401: os không dùng), nút merge bị khoá; sửa lại thì xanh |

**Rút ra:**
- CI chạy trên một máy **sạch**, nên bắt được lỗi mà máy mình che mất. Cả 2 lần đỏ đều do **môi trường** (mã ẩn trong file, test lặng lẽ đọc `.env` thật), không phải do logic.
- Test phải **không phụ thuộc vào máy**. Chạy thử giống CI: `mv .env ~/.gymrag.env.bak && pytest -q; mv ~/.gymrag.env.bak .env`.
- Thiết kế "một cửa" ở Buổi 2 làm mock rất dễ: chỉ cần thay `get_llm()`.
- Test 422 kiểm tra luôn `fake.calls == 0`: request sai bị chặn trước khi tốn token.
- Từ giờ CI là người duyệt PR. Giai đoạn 4 sẽ thêm eval vào đúng chỗ này.

---

## GĐ2 · Buổi 2: Kho tài liệu và sources.csv

**Ngày:** 2026-12-06 · **Commit:** `5ddd99b` (PR #10, squash 3 commit `feat:` / `data:` / `eval:`)

**Làm gì:**
- Chọn **16 tài liệu** (15 nạp + 1 bị thay thế), tất cả tải toàn văn XML từ Europe PMC vào `docs/raw/`.
- Mỗi tài liệu một dòng trong `docs/sources.csv`; tự kiểm tra giấy phép, năm, mức bằng chứng.
- Viết bộ kiểm tra `ingest/sources.py` + 18 test; thêm test chạy trên **chính kho thật** làm cổng CI cho mọi PR `data:`.
- Viết bộ tìm thử `evals/retrieval_smoke.jsonl` (20 câu).

**Kho tài liệu:**

| Mức | Số tài liệu | Tài liệu |
|---|---|---|
| 1 (position stand, hướng dẫn) | 5 | `issn-protein-2017`, `issn-timing-2017`, `issn-mealfreq-2011`, `issn-diets-2017`, `who-pa-2020` |
| 2 (tổng quan, phân tích gộp) | 8 | `schoenfeld-protein-meal-2018`, `singer-rest-interval-2024`, `belli-stretch-duration-2026`, `massini-bmd-2022`, `helms-contest-prep-2014`, `haugen-freeweight-machine-2023`, `easow-sleep-strength-2025`, `kaczmarek-sleep-performance-2025` |
| 3 (nghiên cứu đơn lẻ) | 2 | `trommelen-protein-100g-2023`, `rodriguez-ridao-bench-incline-2020` |
| Không nạp | 1 | `issn-protein-2007` → `superseded_by: issn-protein-2017` |

- Giấy phép: 12 bài CC BY 4.0, 3 bài CC BY 2.0; **15/15 khớp với thẻ giấy phép trong file XML**. Bài WHO 2020 trên BJSM là CC BY 4.0 → không cần ADR cho CC BY-NC.
- Năm: 2011–2026. Phủ 8/8 câu baseline cần tài liệu (b01–b08); b09, b10 không cần (phải từ chối).
- Hai tình huống khó đã có sẵn: cặp cũ–mới (`issn-protein-2007` → `2017`) và "mới hơn nhưng mức thấp hơn" (`trommelen-protein-100g-2023` mức 3 so với `issn-protein-2017` mức 1).
- XML đều có `<body>`, 9–50 mục mỗi bài → Buổi 3 cắt theo mục được. Có **41 bảng** (`<table-wrap>`) → câu hỏi mở #5 (bảng) phải quyết ở Buổi 3.

**Kết quả:**

| | Giá trị |
|---|---|
| `python -m ingest.sources` | `OK: 15 document(s) to ingest, 1 skipped` |
| Test | **31 passed** (13 cũ + 18 mới) trong 0,85 s; ruff sạch |
| CI PR #10 | Xanh, đã merge |
| Request API đã tốn | **0** (buổi này chưa gọi embedding) |

**Bộ tìm thử** (20 câu): 5 cặp Việt–Anh, 3 câu không dấu/từ lóng, 2 câu quan niệm cũ, 5 câu ngoài phạm vi. Có thêm trường `id` và `group` để báo cáo theo nhóm.

**Rút ra:**
- Buổi này phần lớn là **quyết định về dữ liệu**, không phải code. Chất lượng câu trả lời sau này bị giới hạn bởi chính danh sách này.
- Kiểm tra giấy phép **trong file tải về** (thẻ `license` trong XML), không chỉ trên trang web.
- Validator chặn được lỗi định dạng, nhưng **không chặn được lỗi đúng định dạng mà sai sự thật** (ví dụ ghi nhầm năm 2002 thay vì 2020). Phải đối chiếu tay với trang bài khi review PR `data:`.

**Còn phải xử lý** (đưa vào mục Việc còn dở):
- Bộ tìm thử **chưa có câu nào** cho 5/15 tài liệu: `issn-timing-2017` (b05), `issn-mealfreq-2011` (b07), `singer-rest-interval-2024` (b04), `belli-stretch-duration-2026` (b08), `massini-bmd-2022` (b03).
- Câu `r08` nằm trong nhóm "không dấu" nhưng có dấu.
- Câu `r05` hỏi tần suất **mỗi nhóm cơ**, nhưng WHO 2020 chỉ nói "tập kháng lực ≥ 2 ngày/tuần" → kho thiếu một phân tích gộp về tần suất tập.
- `helms-contest-prep-2014` và `kaczmarek-sleep-performance-2025` là **tổng quan tường thuật** (narrative review), đang xếp mức 2. Bảng mức trong DESIGN 2.1 chưa có dòng cho loại này → cần chốt quy tắc.
- `belli-stretch-duration-2026`: kiểm tra bài có nói về phòng chấn thương không (b08); nếu không, dùng Behm et al. 2023 (PMC10289929).

**File đã tạo:**

| File | Tác dụng |
|---|---|
| `docs/sources.csv` | Danh mục kho: mỗi tài liệu một dòng (giấy phép, năm, mức bằng chứng, `superseded_by`). Nguồn sự thật duy nhất |
| `docs/raw/*.xml` (15 file) | Toàn văn bài báo dạng JATS XML, giữ mục và thẻ giấy phép. Đầu vào cho Buổi 3 |
| `ingest/__init__.py` | Biến `ingest/` thành package để chạy `python -m ingest.sources` |
| `ingest/sources.py` | Đọc và kiểm tra `sources.csv` (model `SourceRecord`); gom mọi lỗi báo một lần; bỏ qua tài liệu bị thay thế; trả danh sách cần nạp |
| `tests/test_sources.py` | 18 test: dữ liệu sai phải báo lỗi, và kho thật phải luôn hợp lệ (cổng CI cho PR `data:`) |
| `evals/retrieval_smoke.jsonl` | 20 câu tìm thử kèm tài liệu đúng; đo Hit@5, MRR ở Buổi 5–6 |

---

## GĐ2 · Buổi 3: Parse XML và chia đoạn

**Ngày:** 2026-12-06 · **Nhánh:** `feat/parse-chunk`

**Làm gì:**
- `ingest/parse.py`: đọc JATS XML thành các mục có đường dẫn (`Mục cha › Mục con`), giữ đoạn văn và danh sách; chuẩn hoá NFC; bỏ bảng, hình, công thức, số trích dẫn, mục hành chính, tóm tắt phụ, đoạn trùng.
- `ingest/chunk.py`: chia theo mục, tối đa 2.000 ký tự, không cắt giữa câu, gối đầu 200 ký tự trong cùng mục, mục dưới 300 ký tự gộp vào đoạn trước.
- `ingest/preview.py`: thống kê và in thử các đoạn, **không tốn request**.
- `config.yaml` có thêm khối `chunking` → `config_hash` đổi (bình thường).

**Kết quả:**

| | Giá trị |
|---|---|
| Số đoạn | **598** từ 15 tài liệu (13–74 đoạn mỗi tài liệu) |
| Độ dài đoạn | trung bình 1.351 ký tự, dài nhất 2.000 |
| Đoạn dưới 300 ký tự | 11 (mục đầu tài liệu, không có đoạn trước để gộp) |
| Token cần embed (ước lượng 4 ký tự/token) | khoảng 202 nghìn → khoảng 12 lô 50 đoạn |
| Test | **45 passed** (31 cũ + 5 parse + 9 chunk) |
| Request API | **0** |

**Quyết định** (ghi trong `rag-pipeline.md` mục 3.1):

| Quyết định | Lý do |
|---|---|
| Bỏ bảng | Tập trung vào kết luận chính viết bằng văn xuôi |
| Giữ mục Methods | Có thông tin hữu ích; đo bằng bộ tìm thử trước khi bỏ |
| Tạm giữ 2000 / 200 / 300 ký tự | Thử lại bằng eval ở giai đoạn sau |
| Câu hỏi mở #4 (PDF), #5 (bảng) | Đã đóng |

**Phát hiện:**
- Toàn văn bài báo dài gấp khoảng 2 lần ước lượng trong thiết kế (598 đoạn cho 15 tài liệu, so với 550 cho 30) → đã sửa ước lượng Q4.
- Lần chạy thử đầu còn **email tác giả** (mục "Contributor Information") và dòng **"Published: …"** → thêm vào danh sách bỏ. Lỗi kiểu này chỉ thấy được khi **đọc đoạn bằng mắt**.
- Danh sách gạch đầu dòng dài phải được tách theo dòng, nếu không thì đoạn sau không có phần gối đầu.

**File đã tạo / sửa:**

| File | Tác dụng |
|---|---|
| `ingest/parse.py` | XML → các mục text sạch (đường dẫn mục + đoạn văn) |
| `ingest/chunk.py` | Các mục → các đoạn theo quy tắc Q2 |
| `ingest/preview.py` | Xem trước thống kê và nội dung đoạn, không tốn tiền |
| `tests/test_parse.py` | 5 test: giữ mục đúng thứ tự, bỏ trích dẫn/bảng/công thức/mục hành chính, NFC |
| `tests/test_chunk.py` | 9 test: giới hạn độ dài, không cắt giữa câu, gối đầu, gộp mục ngắn, tất định, kiểm tra kho thật |
| `config.yaml`, `app/config.py` | Thêm `chunking` (`max_chars`, `overlap_chars`, `min_chars`) |
| `docs/design/rag-pipeline.md`, `.drawio` | Ghi quyết định, đóng câu hỏi mở #4 #5, sửa ước lượng Q4, đổi nhãn ô 2 |

---

## GĐ2 · Buổi 4: Embedding và cache

**Ngày:** 2026-12-07 · **Nhánh:** `feat/embeddings`

**Làm gì:**
- `app/embeddings.py`: `Embedder` gửi text theo lô, giãn nhịp theo giới hạn TPM, kiểm tra từng vector, ghi vào cache SQLite **sau mỗi lô**; `EmbeddingCache` đọc/ghi `.cache/embeddings.sqlite`.
- `ingest/embed.py`: **pha A** của quy trình nạp: ghép `title › section` vào đầu mỗi đoạn (`embed_text`), rồi embed toàn bộ vào cache (chưa có Qdrant); `--dry-run` in kế hoạch mà không tốn request.
- `config.yaml` có thêm khối `embedding` → `config_hash` đổi (bình thường).

**Quota thật** (AI Studio, 2026-12-07, Gemini Embedding 1): **100 RPM, 30.000 TPM**.

**Kết quả:**

| | Giá trị |
|---|---|
| Đoạn đã embed | **598 / 598**, một model (`gemini-embedding-001`, 3072 chiều) |
| Request thật | **30 lô** × 20 đoạn (lô cuối 18), đọc từ dấu thời gian trong cache |
| Thời gian | khoảng **12 phút** (07:01–07:13); mỗi lô cách nhau 16–33 giây, không có khoảng nghỉ dài |
| Token gửi đi (ước lượng 4 ký tự/token) | khoảng 225 nghìn |
| Tỉ lệ ký tự/token | **chưa đo** (báo cáo của lần chạy thật bị mất) |
| Chạy lại | `already cached: 598 · to embed: 0` → **0 request** ✅ |
| File cache | 7,4 MB; sao lưu ở `~/gymrag-backup/embeddings-2026-12-07.sqlite` |
| Test | **57 passed** (45 cũ + 12 mới, API giả) |

**Quyết định** (ghi trong `rag-pipeline.md` mục 3.2):

| Quyết định | Lý do |
|---|---|
| Giữ `gemini-embedding-001`, 3072 chiều (đóng câu hỏi mở #6) | Chênh lệch Việt–Anh nhỏ nhất (0,01–0,03) |
| Tên model trong `config.yaml` (đóng câu hỏi mở #8) | Đổi model thì hash, khoá cache, ngưỡng đổi theo cùng một chỗ |
| Lô **20** đoạn thay vì 50, giãn nhịp **20.000** token/phút | TPM tính theo cửa sổ trượt 60 giây: hai lô 50 đoạn liền nhau (khoảng 40 nghìn token) sẽ vượt 30 nghìn |
| Giữ tiền tố `title › section` khi embed (chốt sau buổi học) | Sơ đồ ô 4a ghi "không gửi metadata", ngược với Q2 và code → đã sửa sơ đồ; đo lại ở GĐ7 |

**Rút ra:**
- **Lập kế hoạch trước khi tiêu:** dry-run cho biết số request, token, thời gian mà không tốn gì. Đây là thói quen cho mọi bước tốn tiền.
- Giới hạn chặt nhất không phải số request mà là **token/phút**. Giới hạn theo cửa sổ trượt phải tính cả trường hợp xấu nhất (hai lô sát nhau), không chỉ trung bình.
- Cache biến "chạy lại" từ việc tốn quota thành việc **miễn phí**: từ Buổi 5, đổi code nạp Qdrant bao nhiêu lần cũng không tốn request embedding nào.

**File đã tạo / sửa:**

| File | Tác dụng |
|---|---|
| `app/embeddings.py` | Gọi API embedding theo lô, giãn nhịp, kiểm tra vector; cache SQLite (ghi sau mỗi lô) |
| `ingest/embed.py` | Pha A: ghép `title › section` vào đầu mỗi đoạn (`embed_text`), embed mọi đoạn vào cache; `--dry-run` để xem kế hoạch; chạy lại để làm tiếp |
| `tests/test_embeddings.py` | 12 test với API giả: đúng thứ tự, chia lô, không gửi trùng, chạy lại 0 request, khoá có model và số chiều, vector hỏng không được cache, dừng giữa chừng rồi làm tiếp |
| `config.yaml`, `app/config.py` | Thêm khối `embedding` (model, số chiều, kích thước lô, token/phút, timeout, retry) |
| `.gitignore` | Thêm `.cache/` (cache không vào Git) |
| `docs/design/rag-pipeline.md` | Mục 3.2; đóng câu hỏi mở #6 #8; cập nhật kích thước lô ở Q4 |

---

## GĐ2 · Buổi 5: Qdrant, nạp vector và alias

**Ngày:** 2026-12-07 · **Nhánh:** `feat/qdrant-index` (PR #15, `10ccc33`)

**Làm gì:**
- `docker-compose.yml`: thêm service `qdrant` (ghim `v1.20.3`, cổng 6333, volume `qdrant_data`); `api` gọi Qdrant qua `http://qdrant:6333`.
- `app/vector_store.py`: phần dùng chung cho nạp kho và API: `ChunkPayload` (9 trường, strict), `point_id` (uuid5 cố định), alias `gym_current`.
- `ingest/build_index.py`: **pha B** của quy trình nạp: vector từ cache + payload → collection mới `gym_<hash nội dung>` → kiểm tra → đổi alias. Có `--dry-run`; 0 request embedding.
- `app/api.py`: thêm `GET /ready` (200 khi có index, 503 khi Qdrant không gọi được hoặc thiếu alias); `/health` giữ nguyên.
- `.env.example` thêm `QDRANT_URL` (phần còn lại của Buổi 0).

**Quy trình:**
```text
598 đoạn ──► "title › section + text" ──► tra cache ──thiếu──► DỪNG (chưa đụng Qdrant, Q7)
                                              │ đủ 598/598
                                              ▼
payload 9 trường + id uuid5 (Q3) ──► tên gym_<hash nội dung> = gym_c24c397b
                                              │
                         đã có và đủ điểm? ──có──► dùng lại (0 điểm tải lên)
                                              │ chưa
                                              ▼
              tạo collection (cosine, 3072) + 3 payload index ──► upsert lô 64
                                              │
              kiểm tra: 598 điểm? 3072 chiều? 3 payload mẫu? ──lỗi──► DỪNG, alias giữ nguyên
                                              │ đạt
                                              ▼
              alias gym_current ──► gym_c24c397b (1 request, Q1) · collection cũ giữ để rollback

GET /ready ──► alias trỏ đi đâu? ──► 200 {"index": "gym_c24c397b"} | 503 (Qdrant chết / thiếu alias)
GET /health ──► 200 (không hỏi Qdrant)
```

**Kết quả:**

| | Giá trị |
|---|---|
| Collection | **`gym_c24c397b`**: 598 điểm, 3072 chiều, cosine, trạng thái green, 3 payload index (`doc_id`, `published_year`, `evidence_level`) |
| Request embedding | **0** (mọi vector lấy từ cache) |
| Chạy lại | `already complete: 0 points uploaded`, alias giữ nguyên ✅ |
| `/ready` | 200 khi Qdrant chạy; 503 `Qdrant is not reachable` khi `docker compose stop qdrant`; `/health` luôn 200 ✅ |
| Volume | Tắt rồi bật Qdrant: collection và alias vẫn còn ✅ |
| Image `gymrag-api:dev` | 378 MB trên đĩa (qdrant-client kéo theo numpy, grpcio) |
| Test | **71 passed** (57 cũ + 14 mới, Qdrant chạy trong RAM `:memory:`) |

**Quyết định** (ghi trong `rag-pipeline.md` mục 3.3):

| Quyết định | Lý do |
|---|---|
| Tên collection = `gym_` + hash **nội dung đưa vào** (model, số chiều, từng point: id, hash chuỗi embed, payload) (đóng câu hỏi mở #1) | Đoạn văn hay năm trong `sources.csv` đổi thì ra tên mới, không ghi đè collection đang phục vụ. Cách hash config + `sources.csv` (bản thiết kế gốc) bỏ sót thay đổi trong `docs/raw/` và code chia đoạn |
| Hash không tính prompt, LLM, top-k, ngưỡng (đóng câu hỏi mở #2) | Những thứ đó không đổi nội dung kho, nên không cần build lại |
| Kiểm tra bằng số trước khi đổi alias: số điểm, số chiều, 3 payload mẫu | Q1. Kiểm tra chất lượng tìm kiếm bằng smoke set để sang Buổi 6 |
| `/ready` tách khỏi `/health`; healthcheck compose vẫn dùng `/health` | Qdrant chết thì api không bị khởi động lại liên tục |
| Ghim `qdrant/qdrant:v1.20.3` và `qdrant-client==1.20.0` | Mọi máy và CI chạy cùng phiên bản |

**Rút ra:**
- **Alias tách "tên API đọc" khỏi "collection thật":** xây bên cạnh, kiểm tra xong mới chuyển, nên không bao giờ phục vụ dữ liệu dở; muốn quay lại thì trỏ alias về collection cũ.
- **Đặt tên theo đầu ra, không theo đầu vào:** hash những gì thật sự nằm trong collection thì không bỏ sót thay đổi nào, và chạy lại được miễn phí.
- **Id cố định + upsert** biến "chạy lại sau lỗi" thành "làm tiếp", không sinh điểm trùng.
- **Sống chưa chắc đã sẵn sàng:** `/health` và `/ready` trả lời hai câu hỏi khác nhau, dùng cho hai việc khác nhau.

**File đã tạo / sửa:**

| File | Tác dụng |
|---|---|
| `app/vector_store.py` | Phần dùng chung: `ChunkPayload` (9 trường, strict), `point_id` (uuid5 cố định), `ALIAS = gym_current`, `get_qdrant()`, `current_collection()` |
| `ingest/build_index.py` | Pha B: cache + payload → collection `gym_<hash>` → kiểm tra → đổi alias. `--dry-run` để xem kế hoạch; chạy lại thì dùng lại; khoá để mỗi lúc chỉ một tiến trình nạp |
| `app/api.py` | Thêm `GET /ready` (200/503); `/health` giữ nguyên |
| `app/config.py` | Thêm `qdrant_url`, mặc định `http://localhost:6333` |
| `docker-compose.yml` | Thêm service `qdrant` (v1.20.3, cổng 6333, volume `qdrant_data`); `api` gọi `http://qdrant:6333` |
| `.env.example` | Thêm `QDRANT_URL` |
| `requirements.txt` | Thêm `qdrant-client==1.20.0` |
| `pyproject.toml` | Bỏ qua cảnh báo payload index khi Qdrant chạy trong RAM (chỉ ảnh hưởng test) |
| `tests/test_vector_store.py` | 8 test: id cố định, payload sai bị từ chối, `/ready` trả 503 khi Qdrant chết hoặc thiếu alias, `/health` vẫn 200 |
| `tests/test_build_index.py` | 6 test: tạo collection và alias, chạy lại thì dùng lại, nội dung đổi thì ra tên mới và giữ collection cũ, thiếu vector thì dừng trước khi đụng Qdrant, `/ready` 200 sau khi build |
| `docs/design/rag-pipeline.md` | Đóng câu hỏi mở #1 #2; mục 3.3 |

---

## Ước tính chi phí eval

Tính theo giá gói trả phí ở trên. Gói miễn phí thì không mất tiền, nhưng **bị giới hạn số request**.

| Trường hợp | Mỗi câu | 150 câu | Ghi chú |
|---|---|---|---|
| Không RAG (đo thật, Buổi 2) | khoảng 0,00023 USD (195 vào / 70 ra) | khoảng **0,035 USD** | Chỉ phần trả lời |
| Có RAG (ước tính) | khoảng 0,0012 USD (2.700 vào / 150 ra) | khoảng **0,18 USD** | Giả định 5 đoạn × 500 token; **chưa tính** model chấm (judge) |

→ Tiền không phải vấn đề. Giới hạn thật là **số request/phút và /ngày** của gói miễn phí: 150 câu × (1 lần trả lời + vài lần chấm). Vì vậy bộ PR cần nhỏ (khoảng 38 câu) và chạy tuần tự.

---

## Sự cố đã gặp

| Ngày | Sự cố | Nguyên nhân | Cách sửa |
|---|---|---|---|
| 2026-11-13 | VS Code tắt đột ngột (`reason: 'oom'`) | Windows hết bộ nhớ: dùng 25,3 / 26,7 GB bộ nhớ cam kết. WSL không giới hạn RAM, cộng thêm Docker Desktop, Chrome, Notion… | Tạo `.wslconfig` (`memory=4GB`, `swap=2GB`, `autoMemoryReclaim=gradual`), tắt app không cần, `wsl --shutdown` |
| 2026-11-13 | Trong Ubuntu, `free`/`df` báo `Input/output error` | Nhiều khả năng do thiếu bộ nhớ | Hết sau khi khởi động lại WSL |
| 2026-11-13 | Ổ C còn 17 GB | Ổ đĩa ảo WSL nằm trên C | `wsl --export` để sao lưu, rồi `wsl --manage Ubuntu --move D:\WSL\Ubuntu`. Đường dẫn trong Linux giữ nguyên |
| 2026-11-15 | `code .` báo `Segmentation fault`; "VS Code Server for WSL closed unexpectedly" | WSL bị tắt khi VS Code đang kết nối; VS Code Server bị hỏng | `rm -rf ~/.vscode-server` rồi `code .` để cài lại |
| 2026-11-15 | `python scripts/try_llm.py` báo `No module named 'app'` | Chạy theo đường dẫn file thì Python chỉ tìm trong `scripts/` | Chạy `python -m scripts.try_llm` từ thư mục gốc |
| 2026-11-16 | WSL ngừng phản hồi (`Wsl/Service/WSAETIMEDOUT`) | Windows lại gần hết bộ nhớ cam kết (28,5 / 30,5 GB); Docker Desktop vẫn chạy sau khi xong việc | Quit Docker Desktop, đóng app không cần. Chỉ bật Docker khi dùng |
| 2026-11-16 | CI: `pip install -r requirements-dev.txt` báo `Invalid requirement: '\x1b]633'` | Lệnh `{ echo ...; ...; } > file` chạy trong terminal VS Code: tính năng shell integration chèn mã ẩn `]633` vào file | Tạo lại file bằng một lệnh đơn (`printf`) hoặc sửa tay; kiểm tra bằng `cat -v` |
| 2026-11-16 | CI: 3 test hỏng vì `Settings` thiếu `llm_base_url`…, trong khi trên máy qua hết | `tests/conftest.py` rỗng (0 byte); trên máy, test lặng lẽ đọc `.env` thật | Viết lại fixture. Chạy test giống CI: `mv .env ~/.gymrag.env.bak && pytest -q; mv ~/.gymrag.env.bak .env` |
| 2026-12-06 | CI: ruff `I001` (thứ tự import sai) ở `tests/test_chunk.py`, trong khi trên máy `ruff check .` báo "All checks passed!" | Trên máy ruff đọc kết quả cũ trong `.ruff_cache`; CI không có cache nên kiểm tra lại từ đầu | `ruff check --fix --no-cache .`. Trước khi push nên chạy `ruff check --no-cache .` để giống CI |

---

## Việc còn dở

- [x] `.env.example` thêm `PRICE_IN_PER_M=` và `PRICE_OUT_PER_M=`
- [x] Commit Buổi 2 (PR #1)
- [x] `.gitignore` thêm `evals/reports/` (Buổi 5)
- [x] Push lên GitHub (từ PR #1, mọi thay đổi đi qua PR)
- [x] Đo lại độ trễ trên 10 câu (Buổi 5): 0,9–1,6 s → câu 9,5 s ở Buổi 2 là ngoại lệ
- [ ] Xoá bản sao lưu `D:\WSL\backup\ubuntu.tar` khi WSL đã chạy ổn định vài hôm
- [x] Viết mục Buổi 3, 4, 6 vào NOTES.md
- [ ] Giai đoạn 2: prompt mới có `status` `corrected_outdated` (`answer_v1` chưa có, nên 4 câu quan niệm cũ đều ra `answered`)
- [x] Giai đoạn 2: xét đưa các tài liệu ứng viên ở mục Buổi 5 vào kho (GĐ2 Buổi 2, PR #10; Morton 2018 và ACSM 2009 chưa đưa vào)
- [ ] Chốt phạm vi lập lịch tập: cách A (chỉ nguyên tắc) hay B (sinh lịch + kiểm tra bằng luật), ghi thành ADR (xem mục Mở rộng)
- [ ] Thí nghiệm 3 câu chia lịch 3 / 4 / 5 buổi, chấm bằng bảng kiểm tự viết
- [x] Bật bắt buộc CI xanh cho `main` (Lint and test, Docker build), điền kết quả vào Buổi 6
- [x] Thí nghiệm cố tình làm CI đỏ, điền kết quả vào Buổi 6
- [ ] README: badge CI và mục Development
- [ ] GĐ2: thêm câu tìm thử cho 5 tài liệu chưa có câu nào (timing, meal frequency, rest interval, stretching, BMD); sửa nhóm của `r08`
- [ ] GĐ2: chốt mức bằng chứng cho tổng quan tường thuật (Helms 2014, Kaczmarek 2025), ghi vào DESIGN 2.1
- [ ] GĐ2: tìm phân tích gộp về tần suất tập mỗi nhóm cơ (cho câu `r05`, b01)
- [ ] GĐ2: kiểm tra Belli 2026 có nói về phòng chấn thương (b08); không thì thay bằng Behm 2023
- [ ] GĐ7: thử lại kích thước đoạn (1000 / 2000 / 3000 ký tự, overlap 0 / 10% / 20%), bỏ/giữ Methods, có/không tiền tố `title › section`, đo bằng bộ tìm thử + eval
- [ ] Đo tỉ lệ ký tự/token: tiếng Anh chưa có số (báo cáo lần chạy thật bị mất); tiếng Việt đo trên câu hỏi ở GĐ2 Buổi 6
- [ ] Sao lưu `.cache/embeddings.sqlite` sau mỗi lần nạp thêm tài liệu
- [x] `.env.example` thêm `QDRANT_URL` (gộp vào GĐ2 Buổi 5)
- [ ] GĐ2 Buổi 0 còn lại: README, `dependabot.yml` (không thêm `EMBED_MODEL`)
- [ ] GĐ2 Buổi 6: kiểm tra chất lượng tìm kiếm bằng `evals/retrieval_smoke.jsonl` (Buổi 5 mới kiểm tra bằng số)
- [ ] Dọn collection cũ trong Qdrant khi đã nhiều, giữ 1–2 bản gần nhất để rollback
- [ ] Xoá nhánh cũ trên GitHub: `docs/rag-pipeline-design`, `docs/fix-diagram-label`, `data/initial-sources`
- [ ] **Sau khi xong GĐ2, trước GĐ3** (ghi ngày 2026-12-08): thiết kế kiến trúc tổng quan cho cả hệ thống, không chỉ RAG
  - `docs/design/system-architecture.md` + `.drawio`, 4 góc nhìn: bối cảnh · triển khai (container trên VM, cổng, volume, bí mật) · CI/CD và các job · dữ liệu và sao lưu. Phải xong trước mốc xin VM
  - Chốt: deploy kiểu kéo (Lộ trình GĐ5) hay đẩy qua SSH (DESIGN 11.3, mâu thuẫn với DESIGN 9 "không mở cổng"); job production (`ingest.yml`, nightly eval) chạy ở đâu; compose production không mở cổng Qdrant 6333; nơi đặt cache, 👍/👎, bản sao lưu; khi nào làm staging; uptime check và cảnh báo từ GĐ5
  - Sửa mâu thuẫn tài liệu: tên collection `gym_<config_hash>` trong DESIGN 2.2/2.3 và `rag-pipeline.md` Q1 (đúng là hash nội dung, quyết định Buổi 5); DESIGN mục 6 thiếu file mới; DESIGN đầu file trỏ Lộ trình bản 1; PDF quy trình 10 bước (bước 2, 3, 5); Bản đồ LLMOps đánh ✓ bước 2 khi chưa có rubric; bản drawio cũ trên Desktop
  - Thêm mục "Yêu cầu phi chức năng": realtime/batch, cloud/edge, ngân sách RAM/CPU/đĩa cho VM, QPS và quota LLM (tra AI Studio), chính sách log (lưu câu hỏi, xoay vòng log Docker), bảo mật và quyền riêng tư

---

## Mở rộng (sau MVP)

Ý tưởng mới ghi vào đây, **không làm trước khi xong MVP**.

- **Tự sinh lịch tập theo số buổi/tuần** (ghi ngày 2026-11-16)
  - *Quan sát từ kinh nghiệm, chưa đo:* LLM trả lời đúng các câu kiến thức phổ biến (Buổi 5: phản bác 4/4 quan niệm cũ), nhưng **chia lịch tập khá dở**: không đảm bảo mỗi nhóm cơ được tập 2–3 lần/tuần, xếp các bài trùng chức năng, chia theo tên bài tập thay vì theo nhóm cơ, vùng cơ hoặc kiểu chuyển động.
  - *Vì sao:* lập lịch là bài toán **kết hợp nhiều ràng buộc cùng lúc**, không phải nhớ lại một kết luận. RAG chỉ giúp một phần: đưa được nguyên tắc vào prompt, nhưng không đảm bảo model áp dụng đúng.
  - *Hướng làm nếu triển khai:* model trả lịch dạng JSON (ngày → bài tập → nhóm cơ → số hiệp); **code kiểm tra bằng luật** (tần suất mỗi nhóm cơ, số hiệp/tuần, không trùng chức năng, có ngày nghỉ); vi phạm thì yêu cầu model sửa. Eval chấm bằng luật nên ổn định hơn dùng LLM chấm.
  - *Phạm vi:* DESIGN.md mục 1.6 xếp "giáo án cá nhân hoá" vào ngoài phạm vi MVP. Hai cách: **A** (đề xuất) MVP chỉ trả lời **nguyên tắc** lập lịch như kiến thức chung, có nguồn và năm, và thêm các câu này vào bộ eval ở giai đoạn 3; **B** đưa tính năng sinh lịch + kiểm tra bằng luật vào MVP (hay cho portfolio nhưng làm dự án phình ra).
  - *Việc đầu tiên:* thí nghiệm 3 câu ("chia lịch 3 / 4 / 5 buổi một tuần cho người mới"), chấm bằng bảng kiểm tự viết. Lưu ý `answer_v1` giới hạn 150 từ, nên phải tách lỗi do giới hạn độ dài khỏi lỗi do không hiểu nguyên tắc.
