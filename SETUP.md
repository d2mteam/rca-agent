# Hướng dẫn cài đặt và chạy

Tài liệu này dành cho người mới: cài project, chạy một hệ thật trên máy và bơm lỗi vào nó, cho agent điều tra; hoặc
dùng bộ dữ liệu OpenRCA làm benchmark. Giải thích chi tiết về từng công cụ nằm trong [README.md](README.md).

## 1. Tóm tắt project

- **Bài toán.** Khi một hệ thống phần mềm nhiều máy gặp sự cố, cần tìm ra sự cố bắt
  đầu **lúc nào**, ở **máy nào**, và **vì sao**. Bài toán này gọi là root cause
  analysis (RCA).
- **Dữ liệu.** Có hai nguồn:
  - các hệ chạy thật trên máy, gồm Online Boutique, Sock Shop và OpenTelemetry Demo. Ta tự bơm lỗi vào, nên biết
    chắc nguyên nhân (mục 4);
  - bộ benchmark [OpenRCA](https://github.com/microsoft/OpenRCA) của Microsoft (ICLR 2025). Mỗi câu hỏi đưa ra
    một khoảng 30 phút có sự cố, kèm metric, log và trace. Project dùng hệ **Bank** (136 câu hỏi) và đã thử trên
    hệ **Telecom** (51 câu hỏi) (mục 5).
- **Cách làm.** Không bắt LLM đọc dữ liệu thô (xem mục "Agent hoạt động như thế nào" trong [README.md](README.md)).
  - Project có sẵn các công cụ. Mỗi công cụ so dữ liệu với lúc bình thường, rồi in ra một bảng ngắn.
  - Một agent LLM (Claude Code, Codex hoặc Claude API) tự gọi các công cụ theo quy trình troubleshoot của SRE, rồi
    trả lời. Có thể bật thêm một agent thứ hai phản biện kết luận một lần.
- **Chấm điểm.** Theo luật của OpenRCA. Thời điểm được lệch tối đa 60 giây; tên máy
  và lý do phải đúng từng chữ. Một câu chỉ tính là giải đúng khi mọi trường được
  hỏi đều đúng. Với hệ thật, đáp án là nhãn do bộ bơm lỗi ghi lại.

## 2. Cần chuẩn bị

| Thứ cần | Ghi chú |
|---|---|
| Linux hoặc macOS | Các lệnh dưới đây viết cho shell bash. Các hệ thật mới chạy thử trên Linux. |
| [uv](https://docs.astral.sh/uv/) | Trình quản lý Python. Nếu máy chưa có Python 3.13 trở lên, uv tự tải về. |
| docker và plugin compose | Chỉ cần cho hệ thật. Người dùng phải thuộc nhóm `docker`. Script bơm lỗi chạy bằng `python3` của máy. |
| `claude` CLI đã đăng nhập | Để chạy agent bằng Claude Code, backend mặc định. Muốn dùng Codex thì cần Codex CLI đã đăng nhập; muốn dùng Claude API thì cần API key. |
| RAM | **Hệ thật:** Online Boutique và Sock Shop mỗi hệ khoảng 3 GB, OpenTelemetry Demo 6–8 GB; mỗi lần chỉ chạy một hệ. **OpenRCA:** mỗi lệnh dùng tới khoảng 2–3 GB. |
| Ổ đĩa trống | **Online Boutique:** ảnh docker khoảng 3 GB, telemetry khoảng 150 MB mỗi giờ. **Sock Shop:** ảnh khoảng 2,5 GB, telemetry khoảng 2,5 GB mỗi giờ ở tải mặc định. **Bank:** khoảng 31 GB (file zip 2,8 GB + giải nén 26 GB + Parquet 2,5 GB). **Telecom:** thêm khoảng 22 GB nếu giải nén đủ 15 ngày. |

## 3. Cài project

```bash
git clone https://github.com/d2mteam/rca-agent.git
cd rca-agent
uv sync --group ui --group baro --group dev   # thư viện của project, giao diện web, BARO và pytest
```

## 4. Chạy trên hệ thật

Có ba hệ để thử nghiệm. Mỗi lần chỉ chạy một hệ: hai hệ cùng chạy thì các phép đo ảnh hưởng lẫn nhau.

| Hệ | Script | Quy mô | RAM | Cửa hàng | Lỗi bơm được |
|---|---|---|---|---|---|
| Online Boutique (Google, v0.10.3) | `envs/env.sh boutique` | 11 dịch vụ và load generator | khoảng 3 GB | http://localhost:8090 | 8 lỗi, qua docker |
| Sock Shop (Weaveworks) | `envs/env.sh sockshop` | 14 dịch vụ và load generator | khoảng 3 GB | http://localhost:8091 | 8 lỗi, qua docker |
| OpenTelemetry Demo 3.1.0 | `otel/otel.sh` | khoảng 20 container | 6–8 GB | http://localhost:8080 | 4 lỗi, qua cờ flagd |

### 4.1 Luồng chung

Ba hệ đi qua cùng các bước, chỉ khác script:

| Lệnh | Việc |
|---|---|
| `setup` | kiểm tra máy, tải những gì hệ cần |
| `up`, `down` | chạy thử hệ khi chưa có lỗi, rồi tắt |
| `session [SEED] [N]` | chạy ngầm: bật hệ, bơm N lỗi theo lịch, xong thì tắt hệ |
| `status` | lịch bơm lỗi, tiến độ, dung lượng dữ liệu |
| `stop` | dừng ngay: dừng bộ bơm, gỡ mọi lỗi, tắt hệ |
| `cases` | telemetry và nhãn → kho dữ liệu, rồi in danh sách case |

- **Lịch:** 60 phút đầu không có lỗi, vì các công cụ lấy giờ ngay trước làm mức bình thường. Mỗi lỗi có một cửa sổ
  30 phút, các cửa sổ cách nhau 90 phút; lỗi bật ở một phút ngẫu nhiên trong cửa sổ và kéo dài 8 phút (OTel Demo:
  8–10 phút). Một phiên 2 lỗi mất khoảng 3 giờ, 4 lỗi khoảng 6–6,5 giờ.
- **Seed** quyết định thứ tự lỗi và phút bật; cùng seed thì cùng lịch.
- Phiên chạy ngầm, nên tắt terminal không ảnh hưởng gì.
- **Nếu máy tắt hoặc khởi động lại giữa phiên**, phiên dừng lại. Với Online Boutique và Sock Shop, docker còn tự bật
  lại hệ khi máy lên; lúc đó `status` báo `session: not running` mà vẫn còn container chạy. Chạy `stop` để gỡ lỗi và
  tắt hẳn hệ. Những case có cửa sổ đã đóng trước lúc máy tắt vẫn dùng được.
- **`cases`** dựng lại toàn bộ từ telemetry và nhãn đang có, nên chạy lại sau mỗi phiên. Mỗi lỗi đã bơm thành một case;
  câu hỏi của case chỉ nói trong khoảng thời gian nào hệ có sự cố. Danh sách in ra **kèm đáp án**, nên đừng chạy lệnh
  này trong phiên làm việc của agent.
- **Dữ liệu của mỗi phiên** (telemetry, `labels.jsonl` là nhãn, log của phiên) nằm ở `../rca-runs/<hệ>/` với Online
  Boutique và Sock Shop (đổi bằng biến `RCA_RUNS_DIR`), và ở `../otel-demo/` với OTel Demo. Case và kho dữ liệu nằm ở
  `data/openrca/<Hệ>` và `data/parquet/<Hệ>`.

### 4.2 Online Boutique

```bash
envs/env.sh boutique setup          # kéo ảnh (khoảng 3 GB), build ảnh nhỏ rca-tc để bơm lỗi mạng
envs/env.sh boutique up             # chạy thử: http://localhost:8090
envs/env.sh boutique down
envs/env.sh boutique session 0 4    # 4 lỗi theo seed 0, khoảng 6–6,5 giờ
envs/env.sh boutique status
envs/env.sh boutique cases          # -> data/openrca/Boutique và kho Parquet
```

- **Lỗi** (`envs/boutique/faults.json`): stop `cartservice`, stop `recommendationservice`, pause `redis-cart`, delay
  `productcatalogservice`, delay `shippingservice`, loss `paymentservice`, cpu `currencyservice`, cpu `adservice`.
  Lỗi được làm từ bên ngoài qua docker, nên bên trong hệ không có gì biết về lỗi.
- **Trace:** trong dữ liệu thu được, chỉ `frontend`, `checkoutservice`, `productcatalogservice`,
  `recommendationservice` và `emailservice` có span. Các dịch vụ còn lại và Redis chỉ có metric và log.
  `currencyservice` và `paymentservice` của bản v0.10.3 crash khi bật tracing (lỗi của upstream), nên chạy không có
  tracing.
- **Dung lượng:** telemetry khoảng 150 MB mỗi giờ. Với 1,2 GB telemetry, `cases` mất khoảng 1,5 phút.
- **Thử nhanh:** rút ngắn lịch như dưới đây, mất khoảng 1–1,5 giờ. Đổi lại, giờ trước cửa sổ có thể còn dính lỗi
  trước đó, nên mức bình thường kém sạch hơn.

  ```bash
  INJECT_ARGS="--warmup 20 --window 20 --spacing 25 --minutes 5" envs/env.sh boutique session 7 2
  ```

### 4.3 Sock Shop

```bash
envs/env.sh sockshop setup          # kéo ảnh (khoảng 2,5 GB), build ảnh rca-tc nếu chưa có
envs/env.sh sockshop up             # chạy thử: http://localhost:8091
envs/env.sh sockshop down
INJECT_ARGS="--warmup 20 --window 20 --spacing 25 --minutes 5" envs/env.sh sockshop session 7 2
envs/env.sh sockshop status
envs/env.sh sockshop cases          # -> data/openrca/SockShop và kho Parquet
```

- **Lỗi** (`envs/sockshop/faults.json`): delay `catalogue`, delay `catalogue-db`, loss `user`, stop `payment`, stop
  `shipping`, pause `orders-db`, cpu `carts`, cpu `carts-db`.
- **Trace:** các dịch vụ Java và Go gửi trace qua Zipkin; `front-end`, `edge-router` và các database không có trace.
  KPI ở cổng vào lấy từ log của `front-end`.
- **Nặng:** ở tải mặc định, hệ nhận khoảng 5.800 request mỗi phút và sinh khoảng 2,5 GB telemetry mỗi giờ, nên một
  phiên 4 lỗi đầy đủ cần khoảng 15 GB ổ đĩa. Vì vậy lệnh mẫu ở trên dùng lịch rút gọn với 2 lỗi; theo dõi dung lượng
  bằng `status`.
- Ảnh của Sock Shop có từ 2017–2018 và không còn được cập nhật. Trên máy bật SELinux, `queue-master` và collector phải
  chạy với `label:disable`; cả hai đã được đặt sẵn.

### 4.4 OpenTelemetry Demo

```bash
otel/otel.sh setup        # clone demo 3.1.0 vào ../otel-demo/src, kiểm tra cờ lỗi, báo RAM và đĩa còn trống
otel/otel.sh up           # tải khoảng 20 image và chạy thử: http://localhost:8080
otel/otel.sh down
otel/otel.sh session 2 2  # seed 2, 2 lỗi, khoảng 3 giờ
otel/otel.sh status
otel/otel.sh cases        # -> data/openrca/OtelDemo và kho Parquet
```

- **Lỗi** bật bằng cờ có sẵn của demo:

  | Cờ | Dịch vụ | Lý do (nhãn chấm) |
  |---|---|---|
  | `adHighCpu` | ad | high CPU usage |
  | `emailMemoryLeak` | email | memory leak |
  | `paymentUnreachable` | payment | service unreachable |
  | `productCatalogLockContention` | product-catalog | database lock contention |

- `cases` bỏ toàn bộ phần dùng để gây lỗi (flagd, các lời gọi tới flagd, metric `feature_flag.*`), nên agent chỉ thấy
  triệu chứng, không thấy cờ nào đang bật.
- **Trace:** gần như mọi dịch vụ đều có span.
- **Tài nguyên:** cần 6–8 GB RAM trống và cổng 8080 còn trống; telemetry khoảng 0,7 GB mỗi giờ. Bản demo và dữ liệu nằm
  ở `../otel-demo`; đổi chỗ bằng biến `OTEL_DEMO_DIR`.
- Thứ tự lỗi theo từng seed và cách thêm cờ lỗi: [OTEL.md](OTEL.md).

### 4.5 Cho agent điều tra

```bash
uv run python -m rca ui serve    # mở http://127.0.0.1:8765
```

Trên giao diện, chọn hệ (`Boutique`, `SockShop` hoặc `OtelDemo`), chọn case, chọn backend rồi chạy agent. Trang phiên hiện từng
lần gọi công cụ kèm lý do, câu trả lời cuối và kết quả chấm. Trong Settings:
- model của từng backend; Claude Code mặc định dùng `sonnet`;
- **Agent phản biện:** mặc định tắt. Bật lên thì sau mỗi lần điều tra, một agent khác (Codex, Claude Code hoặc Claude
  API) kiểm lại kết luận một lần.

Dùng công cụ bằng tay trên một khoảng thời gian bất kỳ, không cần case:

```bash
uv run python -m rca --system Boutique inspect --start "2026-11-26 17:40" --end "2026-11-26 18:00" overview
uv run python -m rca --system Boutique inspect --start "2026-11-26 17:40" --end "2026-11-26 18:00" red
```

Thời gian trong kho, trong câu hỏi và trong công cụ đều theo UTC+8.

## 5. Dữ liệu OpenRCA (benchmark)

### 5.1 Tải

Tải dữ liệu từ thư mục
[Google Drive của OpenRCA](https://drive.google.com/drive/folders/1wGiEnu4OkWrjPxfx5ZTROnU37-5UDoPM?usp=drive_link).
Chỉ cần `Bank.zip`; thêm `Telecom.zip` nếu muốn thử Telecom. `Market.zip` không
dùng. Đặt các file vào thư mục `data/` của repo:

```text
rca-agent/
  data/
    Bank.zip
    Telecom.zip
```

Thư mục `data/` đã nằm trong `.gitignore`, nên dữ liệu không bị đưa lên git.

### 5.2 Giải nén

```bash
unzip -q data/Bank.zip -d data/openrca          # 10 ngày, khoảng 26 GB
```

Với Telecom, có thể giải nén cả archive (15 ngày, khoảng 18 GB), hoặc chỉ những
ngày cần dùng. Ví dụ, lệnh dưới đây chỉ giải nén hai ngày chứa 15 câu đã thử (26/5 và 27/5):

```bash
unzip -q data/Telecom.zip 'Telecom/query.csv' 'Telecom/record.csv' \
  'Telecom/telemetry/2020_05_26/*' 'Telecom/telemetry/2020_05_27/*' \
  -d data/openrca
```

Giải nén xong, cấu trúc thư mục trông như sau:

```text
data/openrca/Bank/
  query.csv                  # câu hỏi
  record.csv                 # đáp án
  telemetry/2021_03_09/
    metric/metric_app.csv  metric/metric_container.csv
    trace/trace_span.csv
    log/log_service.csv
  telemetry/...              # các ngày khác
```

### 5.3 Chuẩn hóa sang Parquet

Bước này đổi CSV của từng ngày sang Parquet, với cùng tên cột cho mọi hệ (xem
README, mục 2.2). Chỉ cần làm một lần. Bước này có thể mất vài phút cho mỗi ngày,
vì riêng file trace của một ngày Bank đã khoảng 2,4 GB.

```bash
uv run python -m rca prepare                     # Bank: mọi ngày đã giải nén
uv run python -m rca --system Telecom prepare    # Telecom
uv run python -m rca prepare 2021_03_09          # hoặc chỉ một ngày
```

Mỗi ngày xong, lệnh in ra số dòng của từng bảng. Kết quả nằm ở
`data/parquet/<hệ>/<ngày>/`, kèm file `data/parquet/<hệ>/store.json` mô tả kho. Ngày
nào đã có file Parquet thì lệnh bỏ qua, nên chạy lại không mất công. Kho chuẩn bị từ
trước khi có `store.json` thì chạy lại `prepare` một lần để ghi file này.

### 5.4 Kiểm tra

```bash
uv run python -m rca tool question bank-114
```

Lệnh này in ra đề bài của câu bank-114. Nếu thấy đề bài, khoảng thời gian và danh
sách máy, thì dữ liệu đã sẵn sàng.

Lệnh `python -m rca cases` liệt kê mọi câu hỏi **kèm đáp án**. Đừng chạy nó trong
phiên làm việc của agent.

## 6. Dùng thử các công cụ bằng tay

Trên dữ liệu OpenRCA, mọi công cụ có dạng `uv run python -m rca tool <công cụ> <mã câu hỏi> ...`. Mã câu
hỏi là `bank-001` … `bank-136` và `telecom-001` … `telecom-051`, đánh số theo thứ
tự dòng trong `query.csv`. Với hệ thật, dùng `inspect` như ở mục 4.5.

```bash
T="uv run python -m rca tool"
$T question  bank-114                      # đề bài, danh sách máy và lý do
$T overview  bank-114                      # KPI nghiệp vụ từng phút, độ phủ trace, chỗ RED lệch
$T red       bank-114                      # lưu lượng, lỗi, độ trễ của từng máy theo phút
$T calls     bank-114                      # cặp máy gọi nhau: số lời gọi, thời lượng
$T exclusive bank-114                      # thời gian tự xử lý / mạng vào, theo máy
$T traces    bank-114                      # xếp hạng MicroRank
$T baro      bank-114 --top 15             # xếp hạng BARO
$T series    bank-114 Tomcat02 CPU         # metric của Tomcat02 có tên chứa "CPU"
$T series    bank-114 Tomcat02 ""          # liệt kê tên mọi metric của Tomcat02
$T logs      bank-114 Tomcat02 --grep GC   # log của Tomcat02 có chứa "GC"
$T onset     bank-114 Tomcat02             # Tomcat02 lệch từ lúc nào, trước hay sau máy gọi nó
```

Khi chạy agent từ dòng lệnh (mục 7.2), agent ghi giả thuyết và nộp đáp án bằng hai lệnh dưới đây. Ở đây `--run demo`
là tên của lần chạy; kết quả nằm ở `runs/demo/`:

```bash
$T hypothesis bank-114 add --run demo --component Tomcat02 --reason "high CPU usage" \
   --if-true "CPU Tomcat02 tăng trước các máy gọi nó" --if-false "CPU Tomcat02 không đổi"
$T hypothesis bank-114 add --run demo --component Mysql02 --reason "high disk I/O read usage" \
   --if-true "đọc đĩa Mysql02 tăng trước" --if-false "đọc đĩa Mysql02 không đổi"
$T hypothesis bank-114 test 1 --run demo --status supported --evidence "onset: CPU 27.6 -> 79.9 từ 16:22"
$T hypothesis bank-114 test 2 --run demo --status refuted --evidence "series sdc: DSKRead gần 0"
$T submit bank-114 --run demo --time "2021-03-09 16:22:00" --component Tomcat02 --reason "high CPU usage"
uv run python -m rca score runs/demo/predictions.jsonl --cases bank-114 --detail
```

Ba quy tắc về tham số hay gây nhầm:

- **Tham số chung đứng trước tên lệnh con.** `--data`, `--system`, `--runs` phải
  viết trước, ví dụ `python -m rca --system Telecom prepare`.
- **`--run` chỉ dùng cho `hypothesis` và `submit`.** Các công cụ còn lại báo lỗi nếu
  thêm `--run`.
- **Mã câu hỏi luôn đứng trước tên máy.** Viết `logs bank-114 Tomcat02`, không viết
  `logs Tomcat02 bank-114`.

## 7. Chạy agent trên OpenRCA

### 7.1 Qua giao diện web

Giống mục 4.5: `uv run python -m rca ui serve`, chọn hệ `Bank` hoặc `Telecom`, chọn câu hỏi rồi chạy. Agent chỉ dùng
được các công cụ của project, và kết quả được chấm ngay trên trang phiên.

### 7.2 Từ dòng lệnh, bằng Claude Code

Cách này chạy agent theo vòng giả thuyết (`hypothesis`, `submit`), không qua giao diện web. Mở Claude Code ở thư mục
gốc của repo. Đưa cho nó lời dặn dưới đây, sau khi thay hai chỗ: danh sách câu hỏi và tên run. Mỗi agent nên giải
khoảng 10 câu. Muốn chạy nhiều lô song song thì mở nhiều phiên hoặc nhiều subagent, nhưng tính đủ RAM (mục 2).

```text
You are doing root-cause analysis (RCA) on incidents of a system. Solve each of these cases on your own,
one at a time, finishing one before starting the next: bank-001, bank-002, ..., bank-010.

## Rules (blind test, strict)
- Gather evidence ONLY through `uv run python -m rca tool <name> ...`,
  run from the repository root.
- Do NOT read or grep anything under data/, runs/, README.md, SETUP.md, docs/, tests/ or any .py file.
  Do NOT run `python -m rca cases`, `score` or `baseline`, and do not run ad-hoc Python or SQL against
  the data. Those reveal the answers or skip the reasoning this test measures.
- Do not edit any files.

## How to work
Start every case with `uv run python -m rca tool question <case>`: it prints the query, the time window,
the components and reasons you must answer with, the available tools and how to submit. Follow the
hypothesis protocol the question describes.
The fault time is graded within ±60 seconds of when the root cause started. Component and reason must be
exact strings from the lists the question prints.
Always add `--run my-run` to every hypothesis and submit command. Submit one answer per failure
(`--append` for the second and later failures of a multi-failure query). Always submit time, component
and reason even if only some are asked. Budget: about 15–25 tool commands per case. Never leave a case
without a submission.

## Final report
For each case give: the submitted answer(s); the hypotheses you tested and why each was supported or
refuted (one line each); and your confidence (low/med/high).
```

Lời dặn viết bằng tiếng Anh vì đề bài, tên máy và tên lý do trong dữ liệu đều là
tiếng Anh.

### 7.3 Chấm điểm

```bash
uv run python -m rca score runs/my-run/predictions.jsonl --detail \
  --days 2021_03_04 2021_03_06 2021_03_07 2021_03_10 2021_03_12 2021_03_23 2021_03_24
```

- Nếu không truyền `--days`, lệnh `score` của Bank chỉ chấm các câu thuộc hai ngày
  9/3 và 25/3. Đó là 40 câu đã được dùng lúc phát triển.
- Bảy ngày trong lệnh trên chứa 96 câu còn lại, là tập dùng để đánh giá.
- Câu nào không có đáp án vẫn được tính vào mẫu số, với 0 điểm. Muốn chỉ chấm các
  câu đã giao cho agent, thêm `--cases bank-001 bank-002 ...`.
- Với Telecom, thêm `--system Telecom` trước `score`.

### 7.4 Soát lại phiên làm việc

Với cách chạy từ dòng lệnh, sau mỗi lần chạy, mở transcript của agent và kiểm tra rằng nó chỉ chạy lệnh `rca tool`.
Nếu agent đã đọc `data/`, `runs/` hay mã nguồn, kết quả của lần chạy đó không còn giá trị.

## 8. Các phương pháp so sánh

Các phương pháp này không dùng LLM. Mỗi lệnh ghi đáp án vào `runs/<tên>/`.

```bash
D="2021_03_04 2021_03_06 2021_03_07 2021_03_10 2021_03_12 2021_03_23 2021_03_24"
uv run python -m rca baseline oracle --days $D            # dùng chính đáp án: để kiểm tra bộ chấm
uv run python -m rca baseline random --seed 0 --days $D   # đoán ngẫu nhiên
uv run python -m rca baseline zscore --days $D            # z-score: thời điểm và thành phần, không đoán lý do
uv run --group baro python -m rca baseline baro --days $D # BARO: thời điểm và thành phần, không đoán lý do
uv run python -m rca score runs/oracle/predictions.jsonl runs/random/predictions.jsonl \
  runs/zscore-before/predictions.jsonl --days $D
```

`zscore` và `baro` chạy được trên mọi hệ. Chúng chỉ trả lời thời điểm và thành phần,
lý do để trống. Với câu không có dữ liệu ở giờ trước cửa sổ, `zscore` không trả lời
nếu hệ đó không có ngày bình thường để so (như Telecom).

## 9. Lỗi thường gặp

| Thông báo | Nguyên nhân và cách sửa |
|---|---|
| `permission denied ... docker.sock` | Người dùng chưa thuộc nhóm `docker`. Chạy `sudo usermod -aG docker $USER`, rồi đăng nhập lại. |
| `a session is already running` | Hệ đó đang có một phiên. Xem bằng `envs/env.sh <hệ> status`, hoặc dừng bằng `envs/env.sh <hệ> stop`. |
| `status` báo `session: not running` nhưng vẫn còn container chạy | Phiên đã dừng giữa chừng, thường do máy tắt; docker tự bật lại hệ khi máy lên. Chạy `envs/env.sh <hệ> stop`. |
| `no telemetry at ...` khi chạy `cases` | Hệ đó chưa chạy phiên nào, hoặc `RCA_RUNS_DIR` trỏ sai chỗ. |
| Trên giao diện web không thấy hệ hay case | Chưa chạy `cases` (hệ thật) hoặc `prepare` (OpenRCA). Chạy xong thì tải lại trang. |
| `unrecognized arguments: --run ...` | `--run` chỉ dùng cho `hypothesis` và `submit`. Bỏ nó ở các công cụ khác. |
| `no case Tomcat02` | Viết mã câu hỏi trước tên máy: `logs bank-114 Tomcat02`. |
| Báo thiếu `baro` | Chạy `uv sync --group ui --group baro --group dev`. |
| `score` in ra `0/0` | Câu hỏi không thuộc các ngày mặc định. Thêm `--days ...` như ở mục 7.3. |
| Câu Telecom lúc 00:00 không có mức bình thường | Dữ liệu Telecom chỉ có từ 00:00 đến 06:00 mỗi ngày, nên không có "giờ trước" để so sánh. Đây là giới hạn của dữ liệu. |
| Máy hết RAM | Hệ thật: mỗi lần chỉ chạy một hệ. OpenRCA: giảm số agent chạy cùng lúc, mỗi lệnh dùng tới khoảng 2 GB. |
