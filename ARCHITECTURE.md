# Kiến trúc hiện tại (26/11/2026)

Project là một **trợ lý RCA**: khi một hệ thống nhiều dịch vụ gặp sự cố, agent LLM tìm xem lỗi bắt đầu lúc nào, ở
thành phần nào và vì sao. Agent chỉ được dùng công cụ và dữ liệu, rồi tự suy luận bằng kiến thức của mình. Code không
viết sẵn luật suy luận nào.

Dữ liệu đến từ hai nguồn:
- **hệ thống chạy thật trên máy**, gồm Online Boutique, Sock Shop và OpenTelemetry Demo. Ta tự bơm lỗi vào nên biết
  chắc nguyên nhân. Đây là hướng chính;
- **bộ benchmark OpenRCA** (Bank, Telecom, Market), giữ lại để làm thước đo sau này.

## Các lớp

```text
 envs/ (Online Boutique, Sock Shop)        otel/ (OpenTelemetry Demo)          bộ dữ liệu OpenRCA
   docker compose + collector OTel           demo chính thức + collector         CSV theo ngày
   envs/inject.py: lỗi qua docker            otel/inject.py: lỗi qua cờ flagd
            │ telemetry/*.jsonl, labels.jsonl          │                                │
            ▼                                          ▼                                ▼
 rca/ingest ── otlp.py (mọi collector OTLP; một Spec cho mỗi hệ)    openrca.py    csv_days.py
            │
            ▼
 kho dữ liệu: data/parquet/<hệ>/, gồm các file Parquet theo ngày và store.json
            │  4 view: trace, log, metric_container, metric_app
            ▼
 rca/core ── công cụ: overview, red, calls, series, logs, baro, exclusive, traces, onset
            │  (không biết gì về OpenRCA, về đáp án hay về cách chấm)
            ▼
 rca/ui ──── agent: Claude Code, Codex hoặc Claude API, chỉ có tool rca (qua MCP), không có shell
            │  prompt = câu hỏi + quy trình 6 bước; mỗi lần gọi tool phải ghi lý do; có thể bật agent phản biện
            ▼
 rca/openrca ── case (query.csv, record.csv), khai lại câu trả lời theo định dạng chấm, chấm điểm
```

Có hai ranh giới mà test kiểm tra:
- `rca/core` không import `rca.ingest` hay `rca.openrca`;
- các tool chỉ đưa ra dữ liệu và thống kê, không kèm phán đoán nào kiểu "chuỗi này là nhiễu".

## Kho dữ liệu

Mỗi hệ có một kho riêng, gồm 4 view, đọc bằng DuckDB ([rca/core/store.py](rca/core/store.py)):

| View | Cột chính | Nguồn ở hệ tự chạy |
|---|---|---|
| `trace` | `ts`, `cmdb_id`, `trace_id`, `span_id`, `parent_id`, `duration` (ms), `is_call`, `call_target`, `error` (nếu có) | span OTLP hoặc Zipkin |
| `log` | `ts`, `cmdb_id`, `log_name`, `value` | file log docker của từng container, hoặc log OTLP |
| `metric_container` | `ts`, `cmdb_id`, `kpi_name`, `value` | `docker_stats` (CPU, RAM, mạng, đĩa) và metric OTLP |
| `metric_app` | `ts`, `tc`, `sr` (% thành công), `mrt` (thời gian TB), `cnt` | span server của dịch vụ đầu vào, hoặc log request của nó (Sock Shop) |

`store.json` ghi tên hệ, múi giờ (UTC+8) và các cột suy ra. Telemetry lấy từ docker chỉ ghi tên hoặc id của container,
nên `containers.tsv` cho biết container nào thuộc dịch vụ compose nào. Collector và load generator chạy cạnh hệ, không
thuộc hệ, nên bị bỏ.

## Công cụ của agent

Mọi tool đều nhận khoảng thời gian do agent chọn. Mức "bình thường" là giờ ngay trước khoảng đó.

| Tool | Cho biết gì |
|---|---|
| `overview` | KPI ở điểm vào theo từng phút; thành phần nào có metric, log, trace; **thành phần nào trace không phủ tới**; tóm tắt chỗ lệch RED |
| `red` *(mới)* | lưu lượng, lỗi và độ trễ của **mọi** thành phần theo từng phút, lấy từ bất cứ thứ gì nó để lại: số dòng log, dòng HTTP 5xx, số span, span lỗi, thời lượng span. Đánh dấu các phút tăng hoặc tụt so với 15 phút trước |
| `calls` | các cặp bên gọi và bên được gọi trong trace: số lời gọi và thời lượng |
| `series` | giá trị từng phút của các metric của một thành phần (pattern rỗng: liệt kê tên mọi metric) |
| `logs` | số dòng log mỗi phút và vài dòng mẫu; **`value` *(mới)***: lấy một con số trong dòng log mà agent chỉ ra bằng regex, rồi tính trung vị và p95 theo phút |
| `baro` | BARO: tìm điểm thay đổi trên KPI, rồi xếp hạng mọi metric theo mức lệch |
| `exclusive` | thời gian xử lý riêng của từng thành phần (thời lượng span trừ đi các span con), lấy từ trace |
| `traces` | MicroRank: thành phần hay có mặt trong các trace chậm hoặc lỗi |
| `onset` | một thành phần bắt đầu lệch lúc nào (metric xét chiều tăng; lưu lượng xét cả tăng lẫn tụt), và các thành phần gọi nó lệch lúc nào |

Mô tả của mỗi tool chỉ nói tool đọc dữ liệu nào, không khuyên cách đọc kết quả. Ví dụ: "chỉ thấy thành phần có span".
Các tool chạy bằng `python -m rca --system <hệ> inspect --start ... --end ... <tool>`. Agent chạy chúng qua
[rca/ui/toolspec.py](rca/ui/toolspec.py).

## Agent

Luồng của một case ([rca/ui/agents.py](rca/ui/agents.py)):

1. **Điều tra.** Agent nhận:
   - câu hỏi. Câu hỏi chỉ nói khoảng thời gian có sự cố, không nói thành phần hay lý do;
   - danh sách tool;
   - quy trình 6 bước của SRE, theo sách Google SRE kết hợp RED và USE: Triage, Examine top-down (RED), Examine
     bottom-up (USE, với mọi tài nguyên của mọi thành phần), Diagnose, Test, Conclude. Đây là phương pháp, không ép
     thứ tự gọi tool.

   Mỗi lần gọi tool phải kèm `previous` (lần trước cho thấy gì), `hypothesis` (đang kiểm điều gì) và `expect` (kết
   quả nào thì ủng hộ, kết quả nào thì bác bỏ). Thiếu thì tool không chạy.
2. **Phản biện (tùy chọn).** Bật ở Settings, mục "Agent phản biện", chọn Codex hoặc Claude. Một agent khác, chạy trong
   phiên riêng, đọc những gì agent điều tra đã viết, lý do của từng lần gọi tool và kết luận. Nó tự kiểm lại bằng cùng
   bộ tool rồi trả lời UPHELD hoặc REFUTED. Lời phản biện được gửi lại agent điều tra đúng một lần.
3. **Khai lại** câu trả lời theo định dạng chấm (OpenRCA), rồi chấm điểm.

Agent chạy được bằng ba backend: Claude Code CLI, Codex CLI hoặc Claude API. Cả ba dùng chung bộ tool qua một MCP
server nhỏ ([rca/ui/mcp_tools.py](rca/ui/mcp_tools.py)).

## Những thứ đã bỏ, và vì sao

| Đã bỏ | Lý do |
|---|---|
| Hồ sơ hệ thống và "cửa sổ khỏe" | "khỏe" chỉ có nghĩa là không có nhãn ở gần; hồ sơ chứa phán đoán viết sẵn mà model làm theo không kiểm, và nằm cố định trong ngữ cảnh |
| Các luật suy luận trong prompt ("thành phần đổi đầu tiên", "bất thường có từ trước") và tool `conclude` | chúng rút ra từ các case đã xem đáp án; agent làm theo và chọn bất thường sớm nhất |
| Quy tắc "im lặng" trong `red` | được thêm sau khi xem một case cụ thể |
| Vòng giả thuyết có chốt và luồng do code dẫn dắt | code quyết thay model; agent tự do kèm quy trình làm tốt hơn |

## File nằm ở đâu

| Thư mục | Nội dung |
|---|---|
| [envs/](envs/) | Online Boutique, Sock Shop, collector dùng chung, bộ bơm lỗi docker, script `env.sh` |
| [otel/](otel/) | OpenTelemetry Demo: script, bộ bơm lỗi bằng cờ, phần thêm cho collector |
| [rca/ingest/](rca/ingest/) | chuyển dữ liệu nguồn thành kho: `otlp.py` (hệ tự chạy), `openrca.py`, `csv_days.py` |
| [rca/core/](rca/core/) | kho dữ liệu và các tool: `tools.py`, `red.py`, `onset.py`, `baro.py`, `microrank.py`, `exclusive_time.py` |
| [rca/ui/](rca/ui/) | server web, agent và backend, phản biện, MCP, session |
| [rca/openrca/](rca/openrca/) | case, định dạng câu trả lời, chấm điểm, baseline thống kê |
| [ui/](ui/) | mã nguồn giao diện React (bản build nằm ở `rca/ui/static/`) |
| [tests/](tests/) | test (`uv run pytest`) |
