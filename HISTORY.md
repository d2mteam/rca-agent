# Quá trình cải tiến

Các thay đổi về kiến trúc và công cụ của project, theo thứ tự thời gian (năm 2026). Mỗi giai đoạn ghi vấn đề gặp
phải, thay đổi đã làm và kết quả. Thay đổi về giao diện web và về model không ghi ở đây. Cách dùng từng công cụ xem ở
[README](README.md).

## 0. Trước 28/10: console triển khai hạ tầng

Repo ban đầu là một console triển khai hạ tầng có người duyệt: gateway → planner → executor → verifier trên LangGraph,
hệ đích chạy bằng Docker Compose, luật cứng viết thành policy Rego/OPA. Ngày 28/10 đề tài được thu hẹp về một bài toán
cụ thể là chẩn đoán nguyên nhân sự cố (RCA). Code cũ lưu ở nhánh `archive/hitl-infra` (tag `hitl-infra-final`).

## 1. 28–29/10: chọn OpenRCA, dựng kho dữ liệu và bộ chấm

**Vấn đề**
- Một cửa sổ 30 phút của bộ Bank có từ nửa triệu tới hơn một triệu span, tức hàng chục triệu token, nên không đưa
  thẳng cho LLM được.
- Agent gốc của OpenRCA tự viết code để đọc dữ liệu. Trong lời giải lưu sẵn của nó, 28,6% thời điểm trả lời nằm ngoài
  cửa sổ được hỏi, và 76,1% lỗi mạng bị trả lời thành lỗi tài nguyên.

**Thay đổi**
- Kho dữ liệu: CSV chuyển sang Parquet theo ngày, truy vấn bằng DuckDB qua bốn view chung `metric_app`,
  `metric_container`, `trace`, `log`. Không dùng ELK vì tốn RAM và khó nối span cha với span con.
- Bộ chấm viết lại theo đúng `evaluate.py` của OpenRCA, khớp 136/136 với kết quả gốc. Các baseline đối chiếu: `oracle`,
  `random`, và lời giải của agent OpenRCA.
- Baseline không dùng LLM: z-score và IQR trên mọi chuỗi metric, với lý do lỗi suy từ tên KPI qua một bảng viết sẵn;
  BARO qua gói `fse-baro`.
- Trace của Bank không ghi loại span, nên loại span được suy từ dạng span id. Nhờ vậy tách được thời gian bên gọi chờ
  với thời gian bên được gọi xử lý; hiệu của hai thời gian này là dấu hiệu của lỗi mạng.
- Sửa lỗi dữ liệu: câu hỏi có hai lỗi được ghép nhãn theo `scoring_points` thay vì theo thứ tự dòng; timestamp của
  trace lúc giây lúc mili giây; lỗi escape `""` trong CSV log.

**Kết quả.** Chạy và chấm lại được mọi câu hỏi. Phạm vi ban đầu là 40 câu của Bank trong hai ngày; ngày 30/10 mở rộng
lên đủ 10 ngày, 136 câu.

## 2. 30/10: công cụ đầu tiên và luồng do code dẫn

**Vấn đề**
- Cần công cụ chuẩn bị sẵn, thay cho việc agent tự viết code đọc dữ liệu.
- Trace của Bank không phủ hết hệ thống. Apache là điểm vào nhưng không có span. Mysql và Redis là nút lá không có
  span; thời gian của chúng nằm trong span gọi ra của MG. Lời gọi không có phản hồi là timeout.

**Thay đổi**
- Bộ công cụ đầu tiên, agent gọi qua CLI `python -m rca tool`: `question`, `overview` (KPI nghiệp vụ, lượng log và
  span), `anomalies` (z-score trên mọi chuỗi), `series`, `traces` (MicroRank), `logs`, `submit`.
- Luồng do code dẫn (`rca/workflow.py`): tóm tắt triệu chứng → BARO và đồ thị (MicroRank, cùng tỉ lệ lưu lượng giữa các
  bản sao: bản nào mất lưu lượng, bản nào nhận thêm) → danh sách ứng viên → bằng chứng → LLM chọn đáp án dạng JSON →
  code kiểm bằng chứng, cho thử lại tối đa hai lần. Mục đích là ép một quy trình cố định, và để model nhỏ chạy trên
  máy cũng ra được đáp án.
- Thử thêm TraceRCA, BARO đa nguồn và TORAI (xem [Đã thử và bỏ](#đã-thử-và-bỏ)).

**Kết quả.** Luồng do code dẫn chạy được với model nhỏ, nhưng mọi quyết định phụ thuộc vào bằng chứng code đã chọn sẵn
(xem giai đoạn 3). Đo trên các cửa sổ không có lỗi: mỗi cửa sổ có 130–330 chuỗi metric hệ điều hành đạt điểm BARO ≥ 3,
nên thống kê từng chuỗi riêng lẻ không tách được lỗi khỏi nhiễu.

## 3. 31/10–4/11: sửa bên trong công cụ, rồi dọn lại

**Vấn đề**
- BARO bỏ những chuỗi phẳng trước điểm tách (`drop_constant`), nên chuỗi như FIN-WAIT 0 → 59 không bao giờ được chấm,
  và lỗi mạng biến mất khỏi bảng xếp hạng. Gói `fse-baro` chỉ chấm chiều tăng, còn công thức trong bài báo lấy trị
  tuyệt đối.
- Code MicroRank của tác giả lệch khỏi bài báo ở nhiều chỗ (ngưỡng ở Eq. 1, trọng số ở Eq. 7 và Eq. 8).
- Đếm xem điểm mất ở đâu: khoảng 44% số lỗi đã thiếu thành phần đúng, thiếu bằng chứng khớp, hoặc lệch giờ ngay trong
  dữ liệu đưa cho LLM. Chỗ nghẽn nằm ở bằng chứng code đưa vào, không nằm ở model.
- Span của bên gọi gồm cả thời gian chờ bên được gọi, nên độ trễ lan ngược lên mọi thành phần phía trên.

**Thay đổi**
- BARO thêm tùy chọn `two_sided` theo bài báo; mặc định vẫn một chiều như gói gốc.
- MicroRank viết lại theo bài báo, có test tái hiện ví dụ trong bài.
- Thêm **exclusive time** (theo CRISP). Mỗi thành phần có hai chuỗi theo phút, so với giờ trước: thời gian tự xử lý
  (span phục vụ trừ phần của các span con) và thời gian mạng vào (span gọi tới nó trừ span phục vụ tương ứng). Một bên
  gọi chỉ đang chờ bên chậm không còn bị đổ lỗi.
- Gỡ hết các bản vá thêm vào để tăng điểm trên những câu đã xem: BARO đa nguồn, MicroRank tính theo self time,
  TraceRCA, TORAI và các tùy chọn thử nghiệm. Bản đầy đủ lưu ở nhánh `backup/experiments-2026-11-04`.

**Kết quả.** Exclusive time trở thành công cụ khoanh vùng tốt nhất trên Bank, nhất là với lỗi mạng. Giới hạn: không
thấy thành phần không có span, và không phân biệt được trễ mạng với mất gói.

## 4. 4–6/11: bỏ luật gán nghĩa, agent tự gọi công cụ

**Vấn đề**
- Luồng do code dẫn và `anomalies` chứa nhiều kiến thức viết sẵn: bảng tên KPI → lý do lỗi, các nhóm lỗi và luật kiểm
  trong workflow, gợi ý trong mô tả công cụ. Một phần được rút ra từ đáp án của các câu đã xem, nên chỉ khớp với những
  câu đó.
- Log gần như không ghi sự kiện lỗi: chỉ 5/154 lỗi có một loại dòng log mới tăng lên ở máy lỗi; mã HTTP 5xx chỉ có ở
  khoảng một phần ba số lỗi mất gói, và không có ở lỗi trễ. Ý nghĩa của tín hiệu phải để LLM tự đọc.
- Eq. 1 của MicroRank cộng dồn thời gian của các span lồng nhau, nên ngưỡng cao hơn độ trễ thật hàng trăm lần: ở 70/136
  cửa sổ, không trace nào bị coi là bất thường.
- Agent chỉ đi xác nhận ứng viên đầu tiên, và hiếm khi mở log.

**Thay đổi** (commit `8814a2b`)
- Bộ công cụ viết lại cho vòng lặp agent, chia hai nhóm. Nhóm đọc dữ liệu: `question`, `overview`, `calls`, `series`,
  `logs`. Nhóm phân tích theo phân phối: `baro` trên mọi chuỗi (không lọc theo tên), `exclusive`, `traces`. Bỏ
  `anomalies` cùng cột lý do của nó.
- `calls` (mới): các cặp gọi → được gọi lấy từ trace, kèm số lời gọi và độ trễ so với giờ trước, để agent thấy cấu trúc
  gọi và chặng nào chậm đi.
- `traces` đổi định nghĩa trace bất thường: chậm hơn p99 của các trace cùng dạng cây gọi trong giờ trước, hoặc có một
  lời gọi bình thường luôn có phản hồi mà nay không có. Phần còn lại giữ theo bài báo; chỗ lệch được ghi trong code.
- Vòng giả thuyết: mỗi câu có một sổ giả thuyết (`hypothesis add|test|list`). `submit` từ chối nếu đáp án không khớp
  một giả thuyết đã được ủng hộ, hoặc nếu chưa bác được giả thuyết nào khác.
- Hồ sơ hệ thống: một agent khảo sát các cửa sổ `normal-…` (cách mọi cửa sổ câu hỏi ít nhất một giờ) rồi viết
  `profiles/bank.md`, gồm topology, nguồn dữ liệu của từng máy, mức bình thường và báo động giả của từng công cụ. Mục
  đích là giúp agent nhận ra nhiễu thường ngày. Hồ sơ bị bỏ ngày 26/11 (giai đoạn 10).

**Kết quả.** Vòng giả thuyết và hồ sơ làm agent bớt chốt vội, nhưng mức tăng đo được chưa vượt biên dao động giữa các
lần chạy.

## 5. 18–19/11: `onset`, bỏ luồng do code dẫn, chạy trên Telecom

**Vấn đề**
- OpenRCA chỉ cho một cửa sổ, không cho thời điểm lỗi. BOCPD của BARO chỉ chạy trên cột độ trễ và lỗi nghiệp vụ, và
  điểm tách thường rơi về đầu cửa sổ. Agent cần biết một thành phần lệch từ lúc nào, và lệch trước hay sau bên gọi nó.
- Mức độ lệch theo percentile (OpenRCA 2.0) cộng phép kiểm thứ tự thời gian dùng để *tìm* thành phần lỗi thì kém, nhưng
  dùng để *kiểm* một giả thuyết trên đúng chuỗi thì chính xác.
- Bộ công cụ chỉ chạy được trên Bank: danh sách thành phần, lý do lỗi và tên nguồn dữ liệu đều viết cứng cho Bank.

**Thay đổi**
- `onset <thành phần>` (commit `839536d`): với mỗi chuỗi của thành phần đó, tìm các đợt lệch kéo dài, xếp mức lệch so
  với 15 mẫu ngay trước (theo OpenRCA 2.0), lùi điểm bắt đầu về đầu đợt (theo FChain), và in thời điểm các bên gọi nó
  bắt đầu chậm để so thứ tự.
- Xóa luồng do code dẫn (`rca/workflow.py`, các lệnh `workflow` và `flow`). Từ khi agent tự gọi công cụ, luồng này
  không còn dùng.
- Telecom (commit `4cb23da`): thêm lớp hệ thống, mỗi hệ có danh sách thành phần và lý do lỗi riêng, khai nguồn dữ liệu
  của mình rồi ánh xạ về cùng bốn view. View `trace` thêm hai cột `is_call` và `call_target`: database của Telecom
  không có span, nhưng span JDBC ghi tên database, nên database trở thành một nút được gọi tới. `exclusive`, `traces`
  và `onset` dùng hai cột này.

**Kết quả.** Bộ công cụ chạy trên hệ thứ hai mà không phải sửa phần phân tích. Còn sót lỗi mạng ở các host Telecom
không nằm trên đường trace.

## 6. 19–20/11: Market và OTel Demo tự chạy

**Vấn đề.** Cần thêm hệ để chắc công cụ không chỉ đúng với Bank, và cần một hệ tự bơm lỗi được, để biết chắc nguyên
nhân.

**Thay đổi** (commit `285bb8f`)
- Market (cloudbed-1 và cloudbed-2 của OpenRCA): gộp metric container, mesh, node và runtime vào một bảng; thành phần ở
  ba cấp pod, node, service; thời lượng span đổi từ µs sang ms; một span được coi là lời gọi khi span con chạy trên pod
  khác.
- OpenTelemetry Demo chạy trên máy: collector ghi trace, metric, log ra file; script bật lỗi qua cờ flagd, trước mỗi
  cửa sổ có 60 phút không lỗi để giờ tham chiếu sạch; nhãn là thời điểm bật cờ. Bộ chuyển đổi đưa OTLP về cùng bố cục
  dữ liệu, KPI nghiệp vụ lấy từ request vào `frontend-proxy`, nên công cụ và bộ chấm dùng lại nguyên.

**Kết quả.** Bốn hệ (Bank, Telecom, Market, OTel Demo) dùng chung một bộ công cụ.

## 7. 20–22/11: agent chỉ dùng công cụ của project, trả lời tự do

**Vấn đề**
- Agent gọi công cụ qua shell, nên đọc được cả file ngoài công cụ, kể cả nhãn. Nó cũng hay gọi sai cú pháp CLI và nối
  lệnh bằng vòng lặp shell.
- Nhiều phần bị đóng khuôn theo OpenRCA: cửa sổ 30 phút cố định, danh sách đáp án đóng, prompt nhắc tới cách chấm, công
  cụ chỉ đọc trong cửa sổ, và ngày 05/3 làm mốc dự phòng chỉ vì `record.csv` không có lỗi nào trong ngày đó.
- Bảng tên KPI → lý do vẫn nằm trong baseline z-score và IQR, nên điểm của hai baseline này cao hơn thực chất.

**Thay đổi**
- Công cụ được đưa cho agent dưới dạng tool có kiểu, qua một server MCP nhỏ; agent không còn shell (commit `7dcc9fe`).
  Thêm `batch` (nhiều lời gọi trong một lượt, thay cho vòng lặp shell) và `filter`/`head`/`tail` để cắt output.
- Trả lời tự do (commit `48bb644`):
  - prompt chỉ còn câu hỏi và một câu về công cụ;
  - agent không còn `question`, `submit`, `hypothesis`; ba công cụ này chỉ còn ở CLI;
  - mọi công cụ nhận `start`/`end` do agent chọn;
  - phân tích xét mọi thành phần có trong dữ liệu, không chỉ danh sách đáp án;
  - bỏ mốc dự phòng ngày 05/3;
  - trả lời xong, agent khai lại câu trả lời theo định dạng của bộ chấm ngay trong phiên đó; server chỉ kiểm định dạng
    và cho sửa một lần.
- Baseline bỏ bảng tên KPI → lý do, chỉ còn trả thành phần và thời điểm.

**Kết quả.** Phần điều tra không còn biết gì về cách chấm. OpenRCA chỉ còn là một bộ chấm.

## 8. 22–23/11: tách lõi, lớp nhận dữ liệu và lớp OpenRCA

**Vấn đề.** Project hướng tới RCA cho hệ bất kỳ, nhưng công cụ vẫn nhận đầu vào là một case của OpenRCA.

**Thay đổi**
- Tách gói (commit `b47c8d0`):
  - `rca/core`: hợp đồng dữ liệu bốn bảng, file `store.json` của từng kho (tên hệ, múi giờ, cách suy ra các cột riêng
    của nguồn), cùng mọi công cụ và thuật toán. Công cụ nhận (kho, start, end) thay cho một case. Lệnh `inspect` chạy
    công cụ trên khoảng thời gian bất kỳ.
  - `rca/ingest`: các bộ chuyển đổi (CSV theo ngày, nguồn OpenRCA, OTLP).
  - `rca/openrca`: câu hỏi, danh sách đáp án, bộ chấm, baseline, bước khai lại đáp án.
  - Một test thất bại nếu lõi import `ingest` hay `openrca`. Kết quả của 21 lệnh khớp hoàn toàn với bản chụp trước khi
    tách.
- Dữ liệu OTel Demo chứa span, metric và log của chính hệ thống cờ (flagd), tức agent đọc được cờ lỗi nào đang bật. Bộ
  chuyển đổi bỏ toàn bộ phần này, và có test thất bại nếu tắt bộ lọc (commit `032909f`).
- Đóng gói quy trình OTel Demo (commit `2136ddd`): `otel/otel.sh` với các lệnh `setup`, `session`, `status`, `stop`,
  `cases`; bộ bơm lỗi và cấu hình collector nằm trong repo, không sửa file nào của demo. Xem [OTEL.md](OTEL.md).

## 9. 25/11: thành phần không có trace, công cụ RED

**Vấn đề**
- Phân tích các phiên sai: agent thường chỉ tìm ra nguyên nhân khi nó là tín hiệu nổi bật nhất, tức đứng đầu một bảng
  xếp hạng của công cụ.
- Khi BOCPD không tìm được điểm đổi, `baro` vẫn in phút đầu cửa sổ như một điểm đổi, và agent coi đó là một phát hiện.
- Những câu không model nào giải được phần lớn có lỗi nằm ở apache. Apache không có span nào, nên mọi công cụ dựa trên
  trace (`calls`, `exclusive`, `traces`, phần bên gọi của `onset`) không thấy nó. Dữ liệu vẫn có dấu vết: lượng access
  log mỗi phút của bản apache lỗi tụt mạnh, bản còn lại nhận thêm tải. Nhưng `overview` chỉ cộng lượng log của cả cửa
  sổ nên một đợt tụt 5 phút bị pha loãng, còn `baro` và `onset` không xét lượng log.
- Đây là vấn đề chung: hệ thật hiếm khi được trace đủ (load balancer, proxy, database, dịch vụ cũ). Cách làm phổ biến
  là đổi access log thành RED theo phút, và so lưu lượng ở hai đầu một chặng.

**Thay đổi**
- `baro` ghi rõ khi không tìm thấy điểm đổi (commit `f6d69cb`).
- Công cụ `red` (commit `6e74427`): với mọi thành phần, kể cả không có trace, các chuỗi theo phút về lượng request (dòng
  log, span), lỗi (dòng log mang mã HTTP 5xx, span lỗi nếu dữ liệu có ghi) và thời lượng span. Mỗi cổng vào nghiệp vụ
  có thêm số request, tỉ lệ lỗi và thời gian phản hồi. Phút lệch so với mấy phút ngay trước được đánh dấu ↑/↓ bằng chính
  phép kiểm của `onset`, xét cả hai chiều.
- `overview` thêm độ phủ trace (thành phần có metric hay log mà không có span) và tóm tắt những chỗ RED lệch, thay cho
  bảng tổng log và span cũ.
- `logs --value`: agent đưa một regex lấy con số trong dòng log, công cụ tính trung vị và p95 theo phút. Thời gian xử lý
  trong log không có vị trí chuẩn, nên công cụ không tự đoán.
- Mô tả của mỗi công cụ ghi rõ nó không thấy gì, ví dụ công cụ dựa trên trace chỉ thấy thành phần có span.
- Mỗi lời gọi công cụ phải kèm ba trường `previous`, `hypothesis`, `expect`: kết quả trước cho thấy gì, lời gọi này
  kiểm điều gì, kết quả nào thì ủng hộ hay bác bỏ. Thiếu trường thì công cụ không chạy. Lý do: agent gọi công cụ hàng
  loạt mà không nói để kiểm điều gì.
- View `trace` của OTel Demo thêm cột `error`.
- Cùng commit có công cụ `conclude`, quy trình 6 bước kèm nhiều lời dặn, và một quy tắc riêng cho chuỗi đếm rơi về 0.
  Cả ba bị gỡ ngày hôm sau (giai đoạn 10).
- Không làm công cụ USE. Muốn xếp metric vào CPU, RAM, đĩa, mạng và vào mức dùng, bão hòa, lỗi thì phải viết bảng ý
  nghĩa tên metric cho từng hệ. Agent tự quét USE bằng `series`, `baro --component` và `onset`.

**Kết quả.** `red` bắt được lỗi làm đổi lưu lượng hoặc lỗi trả về ở thành phần không có trace. Nó không bắt được lỗi
tài nguyên không làm dịch vụ thay đổi, ví dụ đĩa đầy hay CPU cao ở apache trong khi request vẫn bình thường; những lỗi
đó chỉ hiện ở metric của chính máy.

## 10. 26/11: bỏ hồ sơ hệ thống và các luật rút từ case, thêm agent phản biện

**Vấn đề**
- Một phần câu chữ thêm ở giai đoạn 9 được rút ra từ đáp án của các câu đã xem: các lời dặn trong quy trình ("xem thành
  phần không có trace", "thành phần đổi đầu tiên", "bất thường có từ trước"), hai mục bắt buộc của `conclude`, câu
  khuyên trong mô tả `baro`, và quy tắc cho chuỗi đếm rơi về 0. Câu "tìm thành phần đổi đầu tiên" còn sinh ra một kiểu
  neo mới: agent chọn bất thường sớm nhất, kể cả bất thường đã có từ trước.
- Hồ sơ hệ thống dựng trên "cửa sổ khỏe", mà cửa sổ khỏe chỉ được định nghĩa là cách xa các cửa sổ có nhãn; không ai
  kiểm là nó khỏe thật. Trong vận hành thật cũng không ai biết trước lúc nào hệ thống khỏe. Hồ sơ chứa phán đoán viết
  sẵn ("Tomcat02 lúc nào cũng GC nặng", "một core 100% là bình thường"), và agent áp chúng như luật, kể cả khi đó là
  một sự cố đang diễn ra. Hồ sơ còn nằm trong ngữ cảnh suốt phiên.
- Agent hay tin kết quả đứng đầu của công cụ (automation bias). Các nghiên cứu cho thấy sửa câu chữ trong prompt hay
  trong output công cụ giúp rất ít; thí nghiệm sửa câu chữ của `baro` cho kết quả tương tự. Kiểm chứng độc lập trong một
  lượt riêng giúp nhiều hơn.

**Thay đổi** (commit `27b0512`)
- Bỏ hồ sơ hệ thống, các cửa sổ `normal-…`, các file `profiles/*.md`, cùng công cụ đọc và viết hồ sơ. Những dữ kiện
  tĩnh như thành phần nào có dữ liệu gì, ai gọi ai, định dạng log thì agent tự lấy bằng `overview`, `calls`, `series`,
  `logs`.
- Bỏ `conclude`, quy tắc cho chuỗi đếm rơi về 0 và các câu khuyên. Prompt trở về gồm câu hỏi và một câu về công cụ,
  thêm quy trình 6 bước theo sách Google SRE, chỉ gồm tên từng bước: Triage, RED, USE, liệt kê ứng viên, kiểm, kết
  luận. Bước USE theo đúng định nghĩa gốc của Brendan Gregg: mọi tài nguyên của mọi thành phần.
- Giữ `red`, độ phủ trace, `logs --value`, ba trường lý do, và các câu nói công cụ không thấy gì.
- Thêm agent phản biện (tùy chọn). Nó chạy trong một phiên riêng, đọc những gì agent điều tra đã viết, các lời gọi công
  cụ kèm ba trường lý do, và kết luận. Nó không đọc output công cụ; cần thì tự gọi lại. Nó kiểm trên dữ liệu bằng cùng
  bộ công cụ rồi trả lời UPHELD hoặc REFUTED kèm lý do. Lời phản biện được gửi lại agent điều tra đúng một lần, sau đó
  mới khai lại đáp án cho bộ chấm.

**Kết quả.** Mỗi case giờ độc lập, không còn thứ gì mang từ case này sang case khác. Thử trên một nhóm nhỏ case đã xem:
phản biện sửa được vài kết luận sai do dùng sai thước đo hoặc bỏ sót tín hiệu (đánh giá lỗi mạng bằng CPU, bỏ qua một
phân vùng đĩa đầy dần), và chưa làm hỏng kết luận đúng nào. Chưa có lần đánh giá trên case chưa xem.

## 11. 26/11: các hệ tự chạy trên máy

**Vấn đề**
- OpenRCA là dữ liệu ghi sẵn: agent chỉ quan sát, không kiểm được giả thuyết trên hệ đang chạy. Nhãn là thời điểm bơm
  lỗi, có lúc lệch vài phút với lúc hiện tượng xuất hiện, và có sự cố thật không được gán nhãn. OpenRCA được giữ làm
  benchmark; hướng chính chuyển sang các hệ chạy được trên máy.
- Bộ chuyển đổi OTel Demo viết cứng tên dịch vụ cổng vào và hệ thống cờ.

**Thay đổi** (commit `05f6708`)
- Một bộ chuyển đổi OTLP dùng chung (`rca/ingest/otlp.py`). Mỗi hệ chỉ khai một cấu hình: dịch vụ nào là cổng vào, và
  thành phần nào thuộc hệ thống bơm lỗi nên phải loại khỏi dữ liệu. OTel Demo thành một cấu hình như vậy, kết quả giống
  hệt bản cũ.
- Một collector dùng chung cho các hệ chưa có sẵn collector: trace qua OTLP và Zipkin, metric `docker_stats` của từng
  container, log của container.
- Bộ bơm lỗi qua docker (`envs/inject.py`), làm từ bên ngoài nên hệ không biết: `stop`, `pause`, `delay` và `loss` (tc
  netem chạy trong một container phụ dùng chung network namespace), `cpu` (giới hạn `--cpus`). Mỗi lần bật, tắt được
  ghi làm nhãn. Câu hỏi của case chỉ nói người dùng gặp vấn đề lúc nào.
- `envs/env.sh <hệ> setup|up|down|session|status|stop|cases` cho Online Boutique (compose dựng từ manifest Kubernetes
  chính thức v0.10.3) và Sock Shop. Xem [ENVIRONMENTS.md](ENVIRONMENTS.md).

**Kết quả.** Cả pipeline chạy được trên một hệ thật: dựng hệ, bơm lỗi, thu telemetry, tạo case, điều tra, phản biện,
chấm. Ở Online Boutique v0.10.3, `currencyservice` và `paymentservice` crash khi bật tracing (lỗi của upstream) nên
chạy không có trace. Sock Shop ở tải mặc định sinh khoảng 2,5 GB telemetry mỗi giờ.

## Công cụ: thêm khi nào, vì sao

| Công cụ | Thêm | Vì sao cần | Hiện nay |
|---|---|---|---|
| `overview` | 30/10 | Xem tổng quan trước khi đi sâu: KPI nghiệp vụ theo phút, lượng log và span của từng thành phần. Ngày 25/11 thêm độ phủ trace và tóm tắt RED. | còn |
| `series` | 30/10 | Đọc thô metric của một thành phần theo phút; pattern rỗng liệt kê tên metric. | còn |
| `logs` | 30/10 | Grep log, số dòng theo phút, dòng mẫu. Ngày 25/11 thêm `--value` để lấy con số trong dòng log. | còn |
| `traces` | 30/10 | MicroRank: xếp thành phần theo trace bất thường. Ngày 4/11 đổi định nghĩa trace bất thường, vì Eq. 1 gần như không đánh dấu được trace nào trên Bank. | còn |
| `anomalies` | 30/10 | z-score trên mọi chuỗi, kèm cột lý do. | bỏ 4/11: cột lý do lấy từ bảng tên KPI viết sẵn |
| `question`, `submit` | 30/10 | Đọc câu hỏi, nộp đáp án theo định dạng OpenRCA. | chỉ còn ở CLI từ 22/11: agent nhận câu hỏi trong prompt và khai lại đáp án sau khi trả lời |
| `exclusive` | 3/11 | Tách thời gian tự xử lý với thời gian mạng vào, vì độ trễ lan lên các bên gọi. | còn |
| `baro` | 4/11 | Xếp hạng mọi chuỗi metric theo mức lệch sau điểm đổi (từ 30/10 đã dùng trong luồng do code dẫn). Ngày 25/11 ghi rõ khi không có điểm đổi. | còn |
| `calls` | 4/11 | Cấu trúc gọi, và chặng nào chậm đi. | còn |
| `hypothesis` (và chốt của `submit`) | 5/11 | Agent chỉ đi xác nhận ứng viên đầu tiên. | chỉ còn ở CLI từ 22/11 |
| Hồ sơ hệ thống | 5/11 | Giúp agent nhận ra nhiễu thường ngày. | bỏ 26/11: dựng trên "cửa sổ khỏe" chưa kiểm, chứa phán đoán viết sẵn |
| `onset` | 18/11 | Một thành phần lệch từ lúc nào, trước hay sau bên gọi nó. | còn |
| `batch` | 20/11 | Nhiều lời gọi trong một lượt, thay cho vòng lặp shell. | còn |
| `red` | 25/11 | Thành phần không có trace không xuất hiện trong bảng xếp hạng nào. | còn |
| `conclude` | 25/11 | Bắt kết luận ghi ứng viên đã loại và bất thường có từ trước. | bỏ 26/11: hai mục bắt buộc rút từ case đã xem, không làm agent bớt neo |
| Ba trường `previous`, `hypothesis`, `expect` | 25/11 | Agent gọi công cụ hàng loạt mà không nói để kiểm điều gì. | còn |
| Agent phản biện | 26/11 | Agent tin kết quả đứng đầu của công cụ; kiểm chứng độc lập giúp nhiều hơn sửa câu chữ. | còn, tùy chọn |

## Đã thử và bỏ

| Hướng | Thử | Vì sao bỏ |
|---|---|---|
| TraceRCA | 30/10 | Chỉ thấy thành phần có span; thành phần nằm trên mọi đường gọi (IG, MG) luôn bị đổ lỗi; độ trễ lan lên span cha. |
| BARO đa nguồn: thêm cột lượng log, số span, độ trễ span | 30/10 | Tín hiệu mới bị chìm dưới metric nhiễu; độ trễ lan theo chuỗi gọi được điểm cao hơn nguyên nhân. |
| TORAI | 30/10 | Giả định của bài không hợp Bank: dữ liệu theo phút, 60–100 metric hệ điều hành mỗi máy, phân cụm GMM trên 14 điểm. |
| Đổi công thức điểm của BARO (sàn IQR, MAD, KS) | 30/10 | Không công thức nào tách được lỗi khỏi nhiễu; thứ còn thiếu là ngữ cảnh, không phải công thức. |
| Luồng do code dẫn | 30/10–19/11 | Bước cố định bỏ sót bằng chứng quyết định; agent tự gọi công cụ làm tốt hơn. |
| MicroRank tính theo self time | 2/11 | Lệch bài báo, gỡ trong đợt dọn 4/11; thay bằng định nghĩa trace bất thường mới. |
| Đồ thị sự kiện kiểu Groot | 3/11 | Luật nhân quả phải viết tay; khoảng nửa số case không ra được chuỗi nhân quả nào. |
| Vòng giả thuyết có chốt `submit` | 5/11–22/11 | Gỡ khỏi agent khi chuyển sang trả lời tự do; mức tăng đo được chưa vượt biên dao động. |
| Cảnh báo kiểu SLO làm điểm tách cho BARO | 18/11 | Hiếm khi trúng thời điểm lỗi, và báo cả ở cửa sổ khỏe vì độ trễ tăng theo tải. |
| Mức lệch kiểu OpenRCA 2.0 để tìm thành phần lỗi | 18/11 | Kém khi dùng để tìm; giữ lại để kiểm, thành `onset`. |
| Lượng log làm cột của BARO | 25/11 | Một đợt tụt từ vài trăm về 0 chỉ được vài điểm, trong khi metric gần như hằng số được hàng nghìn điểm. |
| `conclude`, quy tắc cho chuỗi đếm rơi về 0 | 25/11–26/11 | Rút từ case đã xem. |
