# Chạy hệ thống thật trên máy và tạo case cho agent

Tài liệu này hướng dẫn chạy các hệ microservice trên máy mình, bơm lỗi vào chúng, rồi chuyển telemetry thu được
thành case để agent điều tra. Ta biết chắc nguyên nhân của từng sự cố, vì chính ta gây ra nó.

| Hệ | Lệnh | Quy mô | RAM cần | Trace |
|---|---|---|---|---|
| Online Boutique (Google, v0.10.3) | `envs/env.sh boutique ...` | 11 dịch vụ và load generator | khoảng 3 GB | 6 dịch vụ Go/Python gửi trace qua OTLP; cartservice (C#), adservice (Java), currencyservice, paymentservice (Node.js) và redis không có trace |
| Sock Shop (Weaveworks) | `envs/env.sh sockshop ...` | 14 dịch vụ và load generator | khoảng 3 GB | các dịch vụ Java và Go gửi trace qua Zipkin; front-end, edge-router và các database không có trace |
| OpenTelemetry Demo (Astronomy Shop) | `otel/otel.sh ...`, xem [OTEL.md](OTEL.md) | khoảng 20 dịch vụ | 6–8 GB | gần như đủ |

Mỗi lần chỉ chạy một hệ. Máy 16 GB RAM chạy một hệ thì thoải mái, chạy hai hệ cùng lúc thì các phép đo sẽ ảnh
hưởng lẫn nhau.

## Luồng dữ liệu

```text
envs/env.sh NAME session ──► hệ thống (docker compose) + collector OTel ──► telemetry/*.jsonl
                         └─► envs/inject.py bơm lỗi qua docker         ──► labels.jsonl
envs/env.sh NAME cases   ──► telemetry ──(rca.ingest.otlp)──► CSV theo ngày ──► kho Parquet
                             labels    ──(rca.openrca.selfrun)──► query.csv, record.csv
agent (UI hoặc CLI)      ──► công cụ rca đọc kho Parquet
```

Collector ([envs/collector.yml](envs/collector.yml)) được thêm vào chính project compose của hệ. Nó thu:
- **trace:** OTLP (cổng 4317, 4318) và Zipkin (9411);
- **metric:** `docker_stats`, tức CPU, RAM, mạng và đĩa của từng container;
- **log:** file log mà docker ghi cho từng container.

Cả ba được ghi ra file OTLP-JSON, cùng định dạng với OTel Demo, nên một bộ chuyển đổi đọc được cả hai.
`containers.tsv` cho biết container nào thuộc dịch vụ compose nào, vì telemetry đến từ docker chỉ ghi tên hoặc id
của container. Collector và load generator chạy bên cạnh hệ, không thuộc hệ, nên bị bỏ khỏi dữ liệu. Load generator
đóng vai người dùng, mà người vận hành thì không có telemetry từ phía người dùng.

## Cài đặt

Cần có docker và plugin compose (người dùng phải thuộc nhóm `docker`), [uv](SETUP.md) và python3.

```bash
envs/env.sh boutique setup     # kiểm tra máy, kéo ảnh (khoảng 3 GB)
envs/env.sh boutique up        # chạy thử: http://localhost:8090
envs/env.sh boutique down
```

Với Sock Shop, thay `boutique` bằng `sockshop`; địa chỉ là http://localhost:8091. Dữ liệu của mỗi lần chạy nằm ở
`../rca-runs/<tên>/`, gồm `telemetry/`, `labels.jsonl`, `containers.tsv` và các file log. Đổi chỗ lưu bằng biến
`RCA_RUNS_DIR`.

## Một phiên có lỗi

```bash
envs/env.sh boutique session 0 4    # chạy ngầm: bật hệ, bơm 4 lỗi theo seed 0, xong thì tắt hệ
envs/env.sh boutique status         # lịch bơm lỗi và tiến độ
envs/env.sh boutique stop           # dừng ngay: dừng bộ bơm, gỡ mọi lỗi, tắt hệ
envs/env.sh boutique cases          # telemetry + nhãn -> data/openrca/Boutique và kho Parquet, rồi in danh sách case
```

Mỗi case là một cửa sổ 30 phút. Trước cửa sổ đầu tiên có 60 phút không lỗi, vì các công cụ lấy giờ ngay trước làm mức
bình thường. Các cửa sổ cách nhau 90 phút, và mỗi lỗi kéo dài 8 phút ở một phút ngẫu nhiên trong cửa sổ. Như vậy một
phiên N lỗi mất khoảng 60 + 90·N phút. Muốn thử nhanh thì rút ngắn thời gian, nhưng dữ liệu sẽ kém sạch hơn:

```bash
INJECT_ARGS="--warmup 20 --window 20 --spacing 25 --minutes 5" envs/env.sh boutique session 7 2
```

Lỗi được bơm từ bên ngoài, qua docker ([envs/inject.py](envs/inject.py)), nên bên trong hệ không có gì biết về lỗi:

| Loại (`faults.json`) | Cách làm | Lý do ghi trong đáp án |
|---|---|---|
| `stop` | `docker stop`, sau đó `start` | service down |
| `pause` | `docker pause`, sau đó `unpause` | service unresponsive |
| `delay` | `tc netem delay 300ms 50ms`, chạy trong network namespace của container | network latency |
| `loss` | `tc netem loss 30%` | network packet loss |
| `cpu` | `docker update --cpus 0.1`, sau đó nâng lên bằng số CPU của máy | CPU limit |

Câu hỏi của mỗi case chỉ nói trong khoảng thời gian nào hệ có sự cố. Nó không nêu thành phần lỗi hay lý do.

## Cho agent điều tra

```bash
uv run python -m rca ui serve        # http://127.0.0.1:8765, chọn hệ Boutique hoặc SockShop, chọn case, chạy agent
uv run python -m rca --system Boutique inspect --start "YYYY-MM-DD HH:MM" --end "..." overview   # công cụ, không cần case
```

Thời gian trong kho, trong câu hỏi và trong công cụ đều theo UTC+8.

## Lượt thử trực tiếp: agent kiểm tra và sửa hệ đang chạy

Ở chế độ này, agent không trả lời câu hỏi về dữ liệu đã ghi mà làm việc trên hệ đang chạy. Một lỗi được bơm rồi giữ
nguyên; agent nhận cảnh báo, tự kiểm tra, rồi sửa.

```bash
envs/env.sh boutique up                                 # hệ phải đang chạy, và không có phiên session nào
uv run python -m rca.ops.episode boutique --seed 0      # bơm lỗi đầu tiên theo seed 0, giữ nó, rồi giao cho agent
```

- **Cảnh báo** agent nhận: "Users report problems with the Boutique system." Không có giờ, thành phần hay nguyên
  nhân.
- **Agent có một shell thật:** Claude Code chỉ với công cụ Bash, trong một thư mục làm việc mới. Agent tự thao tác
  trên hệ đang chạy như một kỹ sư (`docker`, `curl`...). Không có các công cụ phân tích của rca, không có agent phản
  biện. Hook [rca/ops/guard.py](rca/ops/guard.py) từ chối lệnh đụng tới file của chính bài thử (repo này, bộ bơm lỗi,
  danh sách lỗi, nhãn). Hook chỉ chặn đường tắt và sơ suất, vì agent điều khiển được docker; mọi lệnh agent chạy được
  lưu cùng phiên.

- **Chấm trên chính hệ**, không theo nhãn:
  - lỗi còn trên container không: còn dừng, còn bị pause, còn rule netem, còn giới hạn CPU;
  - request từ bên ngoài đã trở lại mức trước lỗi chưa: tỉ lệ thành công lệch không quá 2 điểm, p95 không quá 1,5
    lần;
  - agent đã thay đổi những gì, trên dịch vụ nào.
- Phiên hiện trong "Lịch sử phiên" của giao diện. Kết quả nằm ở tab "Đáp án" và trong `runs/<run>/episode.json`;
  nhãn ghi vào `../rca-runs/<hệ>/episodes.jsonl`. Cuối lượt, mọi lỗi được gỡ (`inject.py --off`), dù agent đã làm gì.
- Tùy chọn: `--index` (lỗi thứ mấy theo seed), `--wait` (số phút từ lúc bơm tới lúc báo, mặc định 3), `--budget`
  (số phút cho agent, mặc định 30), `--requests` (số request đo mức trước lỗi và sau khi sửa, mặc định 30). Lượt thử
  hiện chỉ chạy với Claude Code: backend Codex và Claude API chưa có shell cho chế độ này.

## Lỗi đã gặp

- **currencyservice và paymentservice (Node.js) của Online Boutique v0.10.3 crash khi bật tracing**, với lỗi
  `provider.addSpanProcessor is not a function`. Vì vậy hai dịch vụ này chạy không có tracing.
- **Lệnh `docker update --cpus 0` không gỡ được giới hạn CPU.** Bộ bơm nâng giới hạn lên bằng số CPU của máy, về hiệu
  quả thì như không giới hạn.
- **Trên máy bật SELinux**, collector (đọc docker socket và log container) và queue-master của Sock Shop phải chạy với
  `label:disable`. Cả hai đã được đặt sẵn.

## Thêm một hệ mới

1. `envs/<tên>/compose.yaml`: các dịch vụ của hệ, gửi trace tới `otel-collector` (OTLP hoặc Zipkin).
2. `envs/<tên>/env.conf`: `SYSTEM`, `PROJECT`, `URL`, `RAM`.
3. `envs/<tên>/faults.json`: danh sách lỗi, mỗi lỗi gồm `component` (tên dịch vụ compose) và `fault` (một loại ở bảng trên).
4. `rca/ingest/selfrun.py`: thêm một `Spec` cho hệ, gồm dịch vụ đầu vào và những dịch vụ chạy bên cạnh hệ.
5. `rca/openrca/selfrun.py`: danh sách thành phần của hệ, để bộ chấm dùng.
