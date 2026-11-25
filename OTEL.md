# Tạo sự cố thử nghiệm bằng OpenTelemetry Demo

Tài liệu này hướng dẫn tự tạo sự cố có đáp án chắc chắn để thử agent. Thứ tự các việc:
1. Chạy **OpenTelemetry Demo** (còn gọi là Astronomy Shop: một cửa hàng online gồm khoảng 14 microservice) trên máy mình.
2. Bật lỗi theo lịch.
3. Thu metrics, logs và traces trong lúc chạy.
4. Biến dữ liệu thu được thành các case mà công cụ `rca` đọc và chấm được.

Trước khi đọc tài liệu này, máy phải đã cài xong project theo [SETUP.md](SETUP.md). Mọi lệnh bên dưới chạy từ thư mục gốc của repo.

## 1. Cách hoạt động

```
otel/otel.sh session ──► docker compose up (demo 3.1.0 + collector ghi file)
                         │
                         ├─ otel/inject.py bật/tắt cờ lỗi của flagd theo lịch, ghi đáp án vào labels.jsonl
                         │
                         └─ hết lịch ──► docker compose down
otel/otel.sh cases   ──► telemetry/*.jsonl ──(rca.ingest.oteldemo)──► CSV theo ngày ──► kho Parquet
                         labels.jsonl      ──(rca.openrca.oteldemo)──► query.csv, record.csv
```

- **Gây lỗi:** dùng các cờ (feature flag) có sẵn của demo. Bật cờ thì service tương ứng hỏng thật: tốn CPU, rò bộ nhớ, khóa bảng database, không gọi tới được. Thời điểm bật, service nào, kiểu lỗi gì đều được ghi vào `labels.jsonl`, nên đáp án là chắc chắn.
- **Không để lộ đáp án:** khi chuyển dữ liệu, bộ chuyển bỏ đi toàn bộ phần dùng để gây lỗi:
  - flagd và flagd-ui;
  - các lời gọi tới flagd;
  - route `/flagservice` của proxy;
  - metric `feature_flag.*`, vốn ghi thẳng tên cờ và giá trị đang bật.

  Agent chỉ thấy triệu chứng, không thấy cờ nào đang bật.
- **Không sửa gì trong bản demo:** script truyền mọi tùy chỉnh qua biến môi trường khi gọi `docker compose`:
  - ghim image về bản 3.1.0;
  - dùng thêm lớp cấu hình collector [otel/collector-extras.yml](otel/collector-extras.yml);
  - gắn thư mục dữ liệu bằng [otel/compose.rca.yaml](otel/compose.rca.yaml).

## 2. Cần chuẩn bị

| | Yêu cầu |
|---|---|
| Docker | Docker Engine có plugin `docker compose` |
| RAM | còn trống khoảng 6–8 GB trong lúc demo chạy |
| Đĩa | dữ liệu tăng khoảng **0,7 GB mỗi giờ chạy**; một phiên 2 case (khoảng 3 giờ) mất khoảng 2 GB |
| Mạng | lần đầu phải tải khoảng 20 image; cổng 8080 phải đang trống |
| Phần mềm | `git`, `uv`, `python3` |

Mặc định, bản demo và dữ liệu nằm ở `../otel-demo`, cạnh repo. Muốn đặt chỗ khác thì đặt biến `OTEL_DEMO_DIR`:

```
<OTEL_DEMO_DIR>/
  src/             bản clone opentelemetry-demo 3.1.0
  telemetry/       dữ liệu collector ghi ra (traces/metrics/logs *.jsonl)
  labels.jsonl     đáp án: mỗi lần bật/tắt cờ một dòng, ghi nối thêm qua các phiên
  inject.log       lịch của phiên gần nhất
  session.log      nhật ký các phiên
```

## 3. Cài lần đầu

```bash
otel/otel.sh setup    # clone demo 3.1.0, kiểm tra cờ và lý do lỗi, báo RAM và đĩa còn trống
otel/otel.sh up       # tải image và chạy thử; mở http://localhost:8080 xem cửa hàng
otel/otel.sh down
```

Chạy `setup` lại nhiều lần không sao: nếu đã có bản clone thì nó chỉ kiểm tra.

## 4. Chạy một phiên có gây lỗi

```bash
otel/otel.sh session 2 2    # seed 2, chạy 2 lỗi
otel/otel.sh status         # xem lịch, lỗi nào đã bật, dung lượng
```

- **Chạy ngầm và tách khỏi terminal:** đóng terminal hay agent dừng thì phiên vẫn chạy tiếp. Hết lịch, phiên tự tắt demo.
- **Lịch:**
  - Cửa sổ đầu tiên bắt đầu ở mốc nửa giờ kế tiếp, sau ít nhất 60 phút chạy sạch. Giờ ghi theo **UTC+8**, sớm hơn giờ Việt Nam 1 tiếng, vì công cụ `rca` đọc kho theo đồng hồ này.
  - Mỗi case là một cửa sổ 30 phút. Các cửa sổ cách nhau 90 phút, nên giờ trước mỗi cửa sổ luôn sạch để làm mức bình thường.
  - Trong cửa sổ, một cờ được bật vào một phút ngẫu nhiên, kéo dài 8–10 phút.
  - Phiên chỉ kết thúc khi cửa sổ cuối đã đóng, cộng thêm 2 phút để collector ghi nốt.
- **Thời gian chạy:** khoảng 60 + 90 × (số lỗi − 1) + 32 phút. Với 2 lỗi là khoảng 3 giờ; với cả 4 lỗi là khoảng 6 giờ.
- **Các lỗi hiện có** (danh sách `FAULTS` trong [otel/inject.py](otel/inject.py)):

  | Cờ | Service | Lý do (nhãn chấm) | Bật trong |
  |---|---|---|---|
  | `adHighCpu` | ad | high CPU usage | 8 phút |
  | `emailMemoryLeak` | email | memory leak | 10 phút |
  | `paymentUnreachable` | payment | service unreachable | 8 phút |
  | `productCatalogLockContention` | product-catalog | database lock contention | 8 phút |

- **Seed** quyết định thứ tự lỗi và phút bật. Cùng seed thì ra cùng lịch. Hai lỗi đầu tiên theo từng seed:

  | Seed | 2 lỗi đầu |
  |---|---|
  | 0 | paymentUnreachable, adHighCpu |
  | 2 | emailMemoryLeak, paymentUnreachable |
  | 5 | adHighCpu, emailMemoryLeak |
  | 6 | productCatalogLockContention, paymentUnreachable |

**Dừng giữa chừng:** `otel/otel.sh stop`. Lệnh này dừng bộ gây lỗi, tắt mọi cờ, rồi tắt demo. Case nào có cửa sổ chưa đóng thì sẽ thiếu dữ liệu, nên đừng dùng case đó.

**Mỗi lúc chỉ chạy một phiên.** Script từ chối mở phiên thứ hai khi phiên trước còn chạy.

## 5. Tạo case từ dữ liệu

```bash
otel/otel.sh cases
```

Lệnh này làm 4 việc:
1. Chuyển toàn bộ `telemetry/` thành CSV theo ngày trong `data/openrca/OtelDemo/telemetry`, đồng thời bỏ phần dùng để gây lỗi (mục 1). Có báo số dòng đã bỏ.
2. Từ `labels.jsonl`, ghi `query.csv` (đề bài, một câu cho mỗi lần bật cờ) và `record.csv` (đáp án).
3. Dựng lại kho `data/parquet/OtelDemo`, kèm `store.json`.
4. In danh sách case.

Hai thư mục trong `data/` được dựng lại từ đầu mỗi lần chạy, nên luôn khớp với dữ liệu mới nhất. Riêng bước chuyển mất vài phút cho mỗi GB dữ liệu.

## 6. Dùng case

- **Trên UI:** `uv run --group ui python -m rca ui serve`. Chọn hệ **OtelDemo**, rồi chạy case như với Bank.
- **Từ dòng lệnh**, không cần mã case:

  ```bash
  uv run --group baro python -m rca --system OtelDemo inspect --start "2026-11-22 15:00" --end "2026-11-22 15:30" overview
  ```

- **Chấm điểm:** `uv run python -m rca --system OtelDemo score runs/<tên lượt chạy>/predictions.jsonl --detail`

## 7. Thêm loại lỗi

1. Chọn một cờ có trong `src/src/flagd/demo.flagd.json` của bản demo. Bản 3.1.0 có 18 cờ, mô tả ở [trang feature flags của demo](https://opentelemetry.io/docs/demo/feature-flags/).
2. Thêm một dòng vào `FAULTS` trong [otel/inject.py](otel/inject.py): `(cờ, giá trị khi bật, số phút bật, service, lý do)`.
3. Lý do phải có trong `REASONS` của [rca/openrca/oteldemo.py](rca/openrca/oteldemo.py); nếu chưa có thì thêm vào đó.
4. Chạy `otel/otel.sh setup` để kiểm tra lại cả hai điều trên.

Thêm lỗi thì thứ tự sinh ra từ mỗi seed sẽ đổi, nên lịch cũ không lặp lại được nữa.

## 8. Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `port is already allocated` khi `up` | Cổng 8080 đang bị chiếm. Tắt chương trình đang dùng nó, hoặc tắt demo cũ bằng `otel/otel.sh down`. |
| `status` báo `containers: 0 up` khi phiên đang chạy | Xem `session.log`. Thường là thiếu RAM hoặc đĩa, hoặc tải image lỗi. |
| Case có dữ liệu dừng giữa cửa sổ | Phiên bị dừng trước khi cửa sổ đóng. Bỏ case đó và chạy lại một phiên với seed cho ra lỗi ấy. |
| Đĩa đầy | Xóa bớt file xoay vòng cũ trong `telemetry/` (`traces-*.jsonl`, …) **sau khi** đã chạy `cases` cho dữ liệu cần giữ. |
| Agent thấy `flagd` trong dữ liệu | Không thể xảy ra nếu tạo case bằng `otel/otel.sh cases`. Nếu thấy, hãy kiểm tra xem kho có được dựng bằng bộ chuyển cũ không. |
