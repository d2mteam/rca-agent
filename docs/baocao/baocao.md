# RCA Agent: Xác định nguyên nhân gốc sự cố trong hệ thống nhiều service từ dữ liệu giám sát

Nguyễn Ngọc Phát, Trần Văn Minh, Dương Đình Minh
Khoa Công nghệ Thông tin, Trường Đại học Công nghệ, ĐHQGHN
Hà Nội, Việt Nam

## TÓM TẮT

Khi một hệ thống gồm nhiều service gặp sự cố, người vận hành phải xác định thành phần gây lỗi, thời điểm lỗi bắt đầu và lý do lỗi từ một lượng rất lớn dữ liệu giám sát gồm metric, trace và log. Khó khăn nằm ở chỗ nhiều thành phần cùng bất thường một lúc, trong đó chỉ một hoặc một vài thành phần là nguyên nhân gốc, còn lại là hệ quả lan ra hoặc nhiễu đã có từ trước; thành phần gây lỗi còn có thể không tự ghi trace. Các mô hình ngôn ngữ lớn hiện nay có đủ kiến thức để suy luận về một sự cố, nhưng không đọc hết được dữ liệu, và vẫn sai theo những kiểu lặp lại: bỏ sót lỗi ở thành phần không có trace, nhầm giữa các loại lỗi có triệu chứng gần nhau, chọn nhầm thời điểm, và lấy luôn bất thường nổi bật nhất làm kết luận. Báo cáo này phân tích các khó khăn đó và so sánh ba cách tiếp cận hiện có: kỹ sư tự điều tra, phương pháp thống kê và sử dụng mô hình ngôn ngữ lớn. Từ đó, nhóm xây dựng một trợ lý điều tra sự cố gồm ba phần: công cụ thống kê tính toán và tóm tắt dữ liệu; agent dùng mô hình ngôn ngữ lớn tự điều tra trên bản tóm tắt đó, theo phương pháp troubleshooting của kỹ sư SRE; và, khi được bật ở chế độ điều tra, một agent thứ hai chạy trong phiên riêng để kiểm lại kết luận bằng chính dữ liệu trước khi chốt. Độ chính xác của trợ lý được đo trên bộ dữ liệu OpenRCA; ngoài ra, trợ lý làm việc trên các hệ thống được thử nghiệm đang chạy, nơi nhóm chủ động bơm lỗi, kể cả ở chế độ trực tiếp sửa lỗi.

**Từ khóa:** phân tích nguyên nhân gốc, microservice, AIOps, mô hình ngôn ngữ lớn, OpenRCA

---

# CHƯƠNG 1: GIỚI THIỆU ĐỀ TÀI

## 1.1 Bối cảnh và vấn đề

Các hệ thống phần mềm hiện nay thường được xây dựng từ nhiều service gọi lẫn nhau. Khi xảy ra sự cố, người vận hành thường khôi phục dịch vụ trước, nhưng vẫn phải tìm ra nguyên nhân gốc (root cause) từ dữ liệu giám sát để xử lý triệt để và tránh sự cố lặp lại. Dữ liệu giám sát gồm ba loại chính: *metric* (chuỗi số đo theo thời gian như CPU, bộ nhớ, đĩa, mạng), *trace* (đường đi của từng request qua các service, gồm nhiều *span*, mỗi span ghi một bước xử lý trong một service) và *log* (các dòng nhật ký do service ghi ra). Từ những dữ liệu này, người vận hành cần trả lời ba câu hỏi:

- **Thành phần nào** gây ra lỗi?
- Lỗi **bắt đầu lúc nào**?
- **Vì sao** lỗi xảy ra?

Bài toán này khó vì ba lý do:

- **Dữ liệu rất nhiều.** Mỗi lần người dùng bấm "đặt hàng" trên một trang bán hàng, request có thể đi qua cả chục service. Mỗi service ghi lại một đoạn trace và vài dòng log, trong khi metric của từng service được đo liên tục, vài giây một lần. Với hàng nghìn người dùng mỗi phút, chỉ sau một ngày đã có hàng triệu span trace, dòng log và giá trị metric.
- **Triệu chứng thường không nằm ở chỗ gây lỗi.** Service gọi tới service hỏng cũng chậm theo, vì phải chờ. Trong khi đó, chính thành phần hỏng có thể không ghi trace nào, ví dụ một web server, một database hay một cache.
- **Lúc bình thường dữ liệu cũng có nhiễu.** CPU thỉnh thoảng tăng vọt, đĩa có những đợt đọc ngắn, còn một số chỉ số gần như không đổi nên chỉ cần thay đổi rất ít cũng trông như bất thường. Không phải chỗ nào lệch cũng là lỗi.

Vì vậy, khi sự cố xảy ra, nhiều thành phần cùng có dấu hiệu bất thường: một số là hệ quả lan ra từ nguyên nhân gốc, một số là nhiễu đã có từ trước và không liên quan. Bài toán đặt ra là xác định đúng nguyên nhân gốc giữa các hệ quả và nhiễu này, đồng thời đưa ra bằng chứng cụ thể để người vận hành đủ tin tưởng mà quyết định cách xử lý.

## 1.2 Dữ liệu sử dụng

Đề tài sử dụng hai nguồn dữ liệu: bộ benchmark OpenRCA, và các hệ thống được thử nghiệm có bơm lỗi chủ động.

### 1.2.1 Bộ dữ liệu OpenRCA

OpenRCA [1] được công bố tại ICLR 2025, được thiết kế để đánh giá khả năng tìm nguyên nhân gốc của các mô hình ngôn ngữ lớn (LLM). Các đặc điểm chính được tóm tắt ở Bảng 1.1.

**Bảng 1.1.** Đặc điểm của bộ dữ liệu OpenRCA

| Đặc điểm | Mô tả |
|---|---|
| Quy mô | 335 ca lỗi thuộc 3 hệ thống: Telecom, Bank và Market |
| Dung lượng | 68,5 GB dữ liệu giám sát |
| Loại dữ liệu | Metric, trace và log |
| Cấu trúc mỗi ca | Một câu hỏi về một khoảng thời gian 30 phút và một đáp án đúng |
| Phạm vi đề tài sử dụng | Bank là chính (136 câu hỏi thuộc 9 ngày; dữ liệu giám sát có 10 ngày); Telecom và Market mới chạy thử một phần số câu |

Mỗi câu hỏi yêu cầu xác định một hoặc nhiều trường trong số: thành phần gây lỗi, thời điểm bắt đầu lỗi và lý do lỗi. Thời điểm được phép lệch tối đa 60 giây, thành phần và lý do phải khớp đúng với danh sách đáp án. Một câu trả lời chỉ được tính là đúng khi tất cả các trường được hỏi đều đúng.

Với Bank, nhóm chia 136 câu hỏi thành tập phát triển gồm 40 câu của hai ngày 9/3 và 25/3/2021, được xem trong lúc xây dựng công cụ, và tập kiểm tra gồm 96 câu của bảy ngày còn lại. Tập kiểm tra không được dùng để chỉnh công cụ hay lời nhắc theo từng câu, nhưng một số kết quả trên tập này đã được dùng để so sánh các phương án thiết kế (mục 3.7).

Trong hệ thống Bank, không phải thành phần nào cũng có đủ ba loại dữ liệu. Các máy IG, Tomcat, MG và các container docker có ghi span, còn web server (apache), database (Mysql) và cache (Redis) thì không. Thời gian xử lý của Mysql và Redis chỉ hiện ra gián tiếp, trong span của bên gọi tới chúng; apache là điểm vào của request và không được thành phần nào gọi tới, nên không xuất hiện trong span nào. Với các thành phần này, metric và log của chính thành phần là nguồn bằng chứng trực tiếp.

### 1.2.2 Các hệ thống được thử nghiệm

OpenRCA là dữ liệu đã ghi sẵn: agent chỉ đọc được dữ liệu, không kiểm tra được giả thuyết trên hệ thống đang chạy, cũng không thao tác để khắc phục được. Vì vậy, nhóm dựng thêm ba hệ thống microservice mã nguồn mở (Bảng 1.2) làm môi trường thật cho agent làm việc. Mỗi hệ thống chạy liên tục cùng một bộ tạo tải, và gửi metric, trace và log về bộ thu thập OpenTelemetry [27]. Nhóm bơm lỗi vào hệ thống đang chạy, rồi cho agent điều tra, hoặc trực tiếp sửa lỗi như một kỹ sư trực.

**Bảng 1.2.** Các hệ thống được thử nghiệm

| Hệ thống | Quy mô | Cách bơm lỗi |
|---|---|---|
| Online Boutique [23] (Google, v0.10.3) | 11 service và bộ tạo tải | dừng, tạm dừng container; trễ mạng, mất gói (`tc netem`); giới hạn CPU |
| Sock Shop [35] (Weaveworks) | 14 service và bộ tạo tải | như trên |
| OpenTelemetry Demo [24] (3.1.0) | khoảng 20 container | các cờ lỗi có sẵn của demo |

Mỗi lần bơm lỗi, bộ bơm ghi lại thành phần, loại lỗi và thời điểm, nên nhóm biết chắc nguyên nhân để đối chiếu với kết luận của agent. Ở Online Boutique và Sock Shop, lỗi được tạo từ bên ngoài qua docker, nên không service nào của hệ thống biết lỗi đang được bơm. Ở OpenTelemetry Demo, lỗi được bật bằng cờ của chính demo, nên dữ liệu của dịch vụ quản lý cờ (flagd) được loại ra, để agent chỉ thấy triệu chứng mà không thấy cờ nào đang bật.

## 1.3 Khó khăn hiện tại

### 1.3.1 Dữ liệu quá lớn để đưa hết cho LLM

Lượng dữ liệu giám sát vượt xa sức chứa của các mô hình ngôn ngữ lớn. Lấy ví dụ một câu hỏi của bộ dữ liệu Bank về khoảng 14:30–15:00 ngày 4/3/2021: riêng phần trace đã có 589.067 span, ước tính khoảng 26,7 triệu token khi viết ra dạng văn bản. Con số này gấp khoảng 27 lần cửa sổ ngữ cảnh 1 triệu token của Claude Sonnet 5 và Sonnet 5.5, các mô hình nhóm dùng cho agent điều tra. Do đó, không thể đưa toàn bộ dữ liệu vào mô hình để mô hình tự tìm nguyên nhân; dữ liệu bắt buộc phải được lọc hoặc tóm tắt trước.

### 1.3.2 Lọc theo quy tắc cố định không đủ

Khi phải lọc, cần quyết định giữ lại phần dữ liệu nào. Một quy tắc lọc cố định được đặt ra trước khi biết nguyên nhân, nên dễ bỏ đúng phần bằng chứng quyết định. Ở phiên bản đầu của nhóm, code điều khiển việc điều tra theo một chuỗi bước cố định rồi lập danh sách ứng viên, còn mô hình chỉ chọn đáp án trong danh sách đó. Trong các câu bị trả lời sai, khoảng 44% số lỗi đã thiếu thành phần đúng, thiếu bằng chứng khớp hoặc lệch thời gian ngay trong dữ liệu đưa cho mô hình (mục 3.7.7).

Dùng phương pháp thống kê để chọn trước các chuỗi bất thường cũng không đủ, vì lúc bình thường dữ liệu đã có nhiều chỗ lệch. Chẳng hạn, trên các khoảng thời gian không có lỗi của bộ dữ liệu Bank, BARO [11], một phương pháp thống kê giới thiệu ở chương 2, vẫn chấm 130–330 chuỗi metric mỗi khoảng là lệch đáng kể, với điểm từ 3 trở lên (mục 3.7.1). Vì vậy, việc chọn phần dữ liệu cần xem phải diễn ra trong lúc điều tra, dựa trên những gì đã thấy, như cách một kỹ sư làm.

### 1.3.3 Các kiểu sai cụ thể

Với mô hình hiện nay và một bộ công cụ tóm tắt dữ liệu, agent đã trả lời đúng phần lớn số câu hỏi. Trên 96 câu của tập kiểm tra Bank, phiên bản ngày 19/11/2026 của agent, dùng Claude Sonnet 5.5, trả lời đúng 64 câu, trong đó có 8 trên 12 câu phải đúng đồng thời cả thành phần, thời điểm và lý do. Phiên bản này khác thiết kế ở chương 3 ở các điểm chính sau: agent phải ghi giả thuyết vào một sổ riêng, và chỉ được nộp đáp án khi đáp án khớp một giả thuyết đã được ủng hộ và đã bác được ít nhất một giả thuyết khác; agent còn đọc một hồ sơ hệ thống viết sẵn (mục 3.7.7); chưa có công cụ đọc lưu lượng từ log cho thành phần không có trace (mục 3.7.3); và chưa có agent phản biện. Bảng 1.3 phân loại 32 câu còn sai; kết quả của thiết kế ở chương 3 được trình bày ở chương 4.

**Bảng 1.3.** Phân loại các câu trả lời sai

| Kiểu sai | Số câu | Mô tả |
|---|:---:|---|
| Lỗi ở thành phần không có trace | 9 | Lỗi nằm ở apache, thành phần không có span nào; 9 trong 11 câu có lỗi ở apache bị trả lời sai. Agent trả lời theo một bất thường khác: nêu một thành phần phía sau như Mysql01, Redis01 hay Tomcat02, hoặc nêu thời điểm và lý do của bất thường đó |
| Nhầm hai loại lỗi có triệu chứng gần nhau | 10 | Chỉ sai lý do, và lý do được chọn gần với lý do thật: mất gói và trễ mạng (6 câu), vì cả hai đều làm request chậm đi; bộ nhớ cao, JVM hết bộ nhớ heap và JVM tải CPU cao (4 câu) |
| Sai thời điểm | 8 | Thời điểm lệch 2,5–21 phút so với nhãn |
| Khác | 5 | 2 câu có hai lỗi nhưng agent chỉ báo một, 2 câu sai thành phần, 1 câu sai lý do |

Mỗi câu chỉ được tính một lần. Các câu có lỗi ở apache được tính ở dòng đầu, kể cả khi câu hỏi không hỏi thành phần.

### 1.3.4 Thành phần không có trace

Hệ thống thật hiếm khi được gắn thư viện đo đầy đủ. Trên bộ dữ liệu Bank, apache, Mysql và Redis không tự ghi span; trên Online Boutique, 6 trong 11 thành phần không ghi span, ví dụ `shippingservice` và `paymentservice`. Một thành phần như vậy không có thao tác nào trong trace, nên các phương pháp xếp hạng theo thao tác trong trace, như MicroRank [14], không đưa được nó vào danh sách nghi vấn; nó chỉ được nhận ra khi bên gọi ghi tên nó trên span của mình. Nếu thành phần nằm ở cuối đường đi của request, như database hay `paymentservice`, thời gian của nó chỉ hiện ra trong span của bên gọi tới nó, và bên gọi rất dễ bị nhầm là nguyên nhân. Nếu thành phần nằm ở đầu đường đi, như apache của Bank, không span nào chứa thời gian của nó, và chỉ còn metric và log của chính nó để xét. Ở lần chạy trong mục 1.3.3, 9 trong 11 câu có lỗi ở apache bị trả lời sai, so với 23 trong 85 câu còn lại.

### 1.3.5 Nguyên nhân chung

Vì không thể xem hết dữ liệu, agent buộc phải chọn xem phần nào, và việc chọn này là một nguồn sai chính. Agent dễ bị thu hút bởi những bất thường dễ thấy nhưng không phải nguyên nhân gốc, như nhiễu có từ trước hay các đột biến CPU, bộ nhớ, đĩa. Khi có công cụ phân tích, agent có xu hướng lấy luôn kết quả đứng đầu của công cụ làm kết luận thay vì kiểm lại: trong 48 phiên điều tra trên Bank chạy cùng một mô hình mà nhóm phân tích (57 phiên, bỏ 9 phiên chỉ sai vì nhầm hai nhãn lỗi mạng rất gần nhau), agent giải đúng 21 trên 23 phiên mà nguyên nhân là tín hiệu nổi bật nhất, tức đứng đầu một bảng xếp hạng của các công cụ phân tích, nhưng chỉ giải đúng 7 trên 25 phiên còn lại (mục 3.7.6). Một mô hình mạnh hơn không tự khắc phục được các kiểu sai này. Khi phân tích 1.675 lần chạy agent của năm mô hình trên OpenRCA, Kim và cộng sự [33] thấy hai kiểu sai phổ biến nhất là diễn giải sai dữ liệu và khám phá dữ liệu chưa đủ; cả hai xuất hiện ở mọi mô hình, bất kể mô hình mạnh hay yếu.

## 1.4 Mục tiêu

Tóm lại, bài toán xác định nguyên nhân gốc khó vì dữ liệu lớn hơn nhiều lần sức chứa của LLM, vì lúc bình thường dữ liệu cũng có nhiều chỗ lệch, vì thành phần gây lỗi có thể không để lại trace, và vì agent dễ bị dẫn hướng bởi những bất thường nổi bật nhất. Với mô hình hiện nay, agent đã trả lời đúng phần lớn số câu, nhưng các kiểu sai này vẫn còn. Vấn đề cốt lõi vì vậy không chỉ nằm ở việc thiếu một mô hình mạnh hơn, mà ở chỗ *làm sao để agent nhìn đúng phần dữ liệu cần xem và kiểm lại kết luận của mình*.

Đề tài đặt ra các mục tiêu sau:

- Xây dựng một bộ công cụ phân tích để tính toán và tóm tắt dữ liệu thay cho LLM. Công cụ so dữ liệu với trạng thái bình thường của hệ thống nhưng không kết luận nguyên nhân, và chạy được trên mọi hệ thống có dữ liệu ở cùng một định dạng.
- Để agent tự điều tra theo phương pháp troubleshooting của kỹ sư SRE như một hướng dẫn, không ép thứ tự gọi công cụ bằng code.
- Thêm một bước phản biện tùy chọn ở chế độ điều tra: một agent thứ hai, chạy trong phiên riêng, kiểm lại kết luận bằng chính dữ liệu trước khi chốt câu trả lời.
- Cho agent làm việc trên các hệ thống được thử nghiệm đang chạy: điều tra những lỗi do nhóm bơm vào, và ở chế độ sửa trực tiếp, thao tác để khắc phục lỗi. Độ chính xác của agent được đo chủ yếu trên bộ dữ liệu OpenRCA.

---

# CHƯƠNG 2: CÁC PHƯƠNG PHÁP HIỆN CÓ

## 2.1 Quy trình xử lý sự cố

Trong thực tế, việc xử lý sự cố thường đi theo năm bước: (1) phát hiện sự cố, thường thông qua cảnh báo; (2) khoanh vùng phần hệ thống bị ảnh hưởng; (3) tìm nguyên nhân gốc; (4) xử lý; và (5) rút kinh nghiệm sau sự cố. Các cách làm hiện nay khác nhau chủ yếu ở bước thứ ba. Phần dưới đây trình bày ba cách tiếp cận chính cho bước này: kỹ sư tự điều tra, các phương pháp thống kê trên dữ liệu giám sát, và sử dụng mô hình ngôn ngữ lớn.

## 2.2 Kỹ sư tự điều tra

Hệ thống giám sát, ví dụ Prometheus [4] và Grafana [5] cho metric, ELK [6] hoặc Loki [7] cho log, gửi cảnh báo khi một chỉ số vượt ngưỡng. Kỹ sư trực sau đó xem dashboard, đọc log và trace để lần ra nguyên nhân. Sách Site Reliability Engineering của Google [8] mô tả việc này như một vòng lặp: *Triage* (đánh giá mức độ sự cố), *Examine* (xem dữ liệu), *Diagnose* (đưa ra giả thuyết), *Test* (kiểm giả thuyết) và *Treat* (xử lý). Hai phương pháp hay dùng ở bước Examine:

- **RED** [9]: với mỗi service trên đường đi của request, xem số request (Rate), số lỗi (Errors) và thời gian xử lý (Duration).
- **USE** [10]: với mỗi tài nguyên (CPU, bộ nhớ, đĩa, mạng) của mỗi thành phần, xem mức dùng (Utilisation), mức bão hoà (Saturation) và lỗi (Errors).

*Ưu điểm:*

- Kỹ sư có hiểu biết về hệ thống, nên phân biệt được nguyên nhân gốc với hệ quả lan ra.
- Việc điều tra theo trình tự hợp lý, giả thuyết được kiểm tra lại trước khi kết luận, và có thể kiểm tra trực tiếp trên hệ thống đang chạy.
- Kết luận có bằng chứng cụ thể, dễ giải thích cho người khác.

*Nhược điểm:*

- Tốn thời gian, nhất là khi nhiều cảnh báo xuất hiện cùng lúc.
- Phụ thuộc nhiều vào kinh nghiệm của người trực.
- Con người không thể tự xem hết lượng dữ liệu rất lớn, nên dễ bỏ sót dấu hiệu.

## 2.3 Các phương pháp thống kê trên dữ liệu giám sát

Nhóm phương pháp này tự động xếp hạng các thành phần hoặc các chỉ số theo mức độ khả nghi, không dùng LLM. Chúng thường chia theo nguồn dữ liệu.

**Trên metric.** Cách đơn giản nhất là so mỗi điểm với trung bình và độ lệch chuẩn (z-score) của một giai đoạn tham chiếu. BARO [11] dùng BOCPD [12], một thuật toán phát hiện điểm thay đổi trực tuyến theo phương pháp Bayes, để tìm thời điểm hệ thống đổi trạng thái trên các chuỗi độ trễ và lỗi. Sau đó, BARO chấm mỗi chuỗi metric bằng |x − trung vị| / IQR, với trung vị và IQR (khoảng tứ phân vị, tức hiệu giữa phân vị 75 và phân vị 25) tính trên giai đoạn trước thời điểm đó, rồi xếp hạng các chuỗi theo điểm cao nhất.

**Trên trace.** TraceRCA [13] đánh dấu các trace bất thường rồi tìm thành phần xuất hiện nhiều trong trace bất thường mà ít trong trace bình thường. MicroRank [14] chạy PageRank cá nhân hoá trên đồ thị giữa operation và trace cho hai nhóm trace bất thường và bình thường, rồi kết hợp bằng công thức phổ (spectrum) để xếp hạng. Phân tích đường găng như CRISP [15] tính phần thời gian mà mỗi span thực sự tự xử lý (exclusive time), để một service chỉ đang chờ service phía sau không bị tính là chậm.

**Kết hợp nhiều nguồn.** TORAI [25] dùng dữ liệu giám sát từ nhiều nguồn và không cần đồ thị gọi, nên tìm được nguyên nhân ở cả những service không có trace, vốn không xuất hiện trong đồ thị gọi dựng từ trace.

Các phương pháp này thường được đánh giá trên các benchmark như RCAEval [16], trong đó thời điểm bơm lỗi được cho sẵn.

*Ưu điểm:*

- Nhanh, chạy được trên toàn bộ dữ liệu, kết quả lặp lại được.
- Không phụ thuộc vào kinh nghiệm của người trực hay chất lượng của một mô hình ngôn ngữ.

*Nhược điểm:*

- **Dễ nhầm nhiễu với lỗi:** các phương pháp chấm từng chuỗi metric riêng lẻ, như z-score hay BARO, cho điểm rất cao cả một chuỗi gần như không đổi chỉ thay đổi rất ít, hay một tác vụ định kỳ.
- **Cần biết trước thời điểm lỗi:** nhiều phương pháp được đánh giá với thời điểm bơm lỗi cho sẵn, trong khi ngoài thực tế đó là một phần của bài toán.
- **Các phương pháp xếp hạng theo thao tác trong trace, như TraceRCA và MicroRank, chỉ xếp hạng được thành phần có span:** thành phần không tự ghi span chỉ hiện ra gián tiếp, trong span của bên gọi tới nó.
- **Kết quả chủ yếu là một bảng xếp hạng:** thường không nói được vì sao lỗi xảy ra, cũng không giải thích chuỗi diễn biến dẫn tới triệu chứng.

## 2.4 Sử dụng mô hình ngôn ngữ lớn

Gần đây, nhiều tổ chức bắt đầu dùng LLM để hỗ trợ tìm nguyên nhân gốc. Một số công ty lớn đã công bố hệ thống nội bộ theo hướng này, ví dụ RCACopilot của Microsoft [2] và hệ thống hỗ trợ điều tra sự cố của Meta [3]. Ở phía nghiên cứu, OpenRCA [1] thử nghiệm cả việc đưa dữ liệu đã lọc trực tiếp cho LLM lẫn việc để một agent LLM tự viết code truy vấn dữ liệu. Cách tổ chức agent phổ biến là vòng lặp ReAct [17]: mô hình xen kẽ giữa suy luận và gọi công cụ. Các benchmark mới hơn như AIOpsLab [18] và SREGym [19] chạy agent trên hệ thống thật, cho phép agent chạy lệnh kiểm tra và khắc phục lỗi, và chấm phần khắc phục bằng việc hệ thống có hồi phục hay không. Các nghiên cứu năm 2026 xem xét cả quá trình điều tra chứ không chỉ đáp án cuối: Kim và cộng sự [33] phân loại các kiểu sai trong 1.675 lần chạy agent của năm mô hình trên OpenRCA, còn OpenRCA 2.0 [34] gắn cho mỗi câu hỏi đường lan truyền từ nguyên nhân tới triệu chứng, để chấm cả chuỗi lập luận của agent.

*Ưu điểm:*

- Có khả năng suy luận và giải thích kết quả bằng ngôn ngữ tự nhiên, gần giống con người.
- Có sẵn kiến thức chung về hệ thống phần mềm và các loại lỗi phổ biến.
- Làm việc nhanh, không phụ thuộc vào người trực.

*Nhược điểm:*

- **Không đưa hết dữ liệu vào được:** dữ liệu giám sát lớn hơn rất nhiều lần sức chứa của mô hình.
- **Diễn giải sai dữ liệu số:** dữ liệu giám sát chủ yếu là con số và mã định danh; LLM khó tự so sánh, thống kê hay phát hiện bất thường chính xác trên loại dữ liệu này. Diễn giải sai dữ liệu là một trong hai kiểu sai phổ biến nhất mà Kim và cộng sự [33] ghi nhận.
- **Dễ bị nhiễu dẫn hướng:** LLM dễ bị thu hút bởi những bất thường rõ ràng nhưng không liên quan, như nhiễu đã có từ trước hay đột biến CPU, bộ nhớ, đĩa, thay vì nguyên nhân gốc thực sự.
- **Tin công cụ quá mức:** khi được cho công cụ, agent thường lấy luôn kết quả đứng đầu của công cụ làm kết luận, kể cả khi kết quả đó sai [20]; thêm lời dặn trong prompt chỉ giảm được một phần, còn kiểm chứng độc lập trong một lượt riêng cho hiệu quả rõ hơn [21].
- **Quy trình cứng làm hại:** agent bị code ép theo một chuỗi bước cố định đạt kết quả thấp hơn agent được tự do điều tra, vì bước cố định thường bỏ sót đúng bằng chứng quyết định [22].
- **Mô hình mạnh hơn chưa đủ:** kết quả thay đổi nhiều giữa các mô hình [1], nhưng hai kiểu sai phổ biến nhất, diễn giải sai dữ liệu và khám phá dữ liệu chưa đủ, xuất hiện ở mọi mô hình được phân tích, và chỉ sửa prompt thì không khắc phục được [33].
- **Khó kiểm chứng:** khi agent tự quyết định xem dữ liệu nào, kết luận có thể không kèm bằng chứng rõ ràng; một đáp án đúng cũng chưa chắc đi kèm chuỗi lập luận đúng [34].

## 2.5 Nhận xét

Bảng 2.1 so sánh ba cách tiếp cận theo các tiêu chí chính. Có thể thấy chúng có điểm mạnh bổ sung cho nhau. Kỹ sư có trình tự điều tra hợp lý và biết kiểm chứng, nhưng chậm và không xem hết được dữ liệu. Phương pháp thống kê tính được trên toàn bộ dữ liệu nhưng dễ nhầm nhiễu với lỗi và thường không giải thích được kết quả. LLM nhanh và suy luận được, nhưng xử lý con số kém, dễ bị nhiễu dẫn hướng và dễ tin công cụ quá mức.

**Bảng 2.1.** So sánh ba cách tiếp cận hiện có

| Tiêu chí | Kỹ sư tự điều tra | Phương pháp thống kê | Sử dụng LLM |
|---|---|---|---|
| Trình tự điều tra | Hợp lý, có kiểm chứng | Cố định theo thuật toán | Agent tự chọn dữ liệu |
| Tốc độ | Chậm | Nhanh | Nhanh |
| Lượng dữ liệu | Không xem hết | Xem hết | Không chứa hết |
| Xử lý con số | Có công cụ hỗ trợ | Tốt | Kém, dễ bị nhiễu |
| Phân biệt nhiễu với lỗi | Tốt | Dễ nhầm | Tuỳ mô hình |
| Suy luận, giải thích | Có | Hạn chế | Có |

Từ nhận xét trên, đề tài hướng tới việc kết hợp ưu điểm của cả ba cách:

- Dùng các phương pháp thống kê làm công cụ cho agent, để tính toán và tổng hợp dữ liệu thay cho phần việc mà LLM làm kém, thay vì dùng kết quả xếp hạng của chúng làm đáp án.
- Để LLM suy luận trên dữ liệu đã được tổng hợp, theo phương pháp troubleshooting của kỹ sư SRE như một hướng dẫn chứ không phải chuỗi bước cố định.
- Thêm một bước phản biện độc lập trước khi chốt kết luận, để giảm việc tin công cụ quá mức và bị nhiễu dẫn hướng.
- Kiểm nghiệm trên hệ thống chạy thật, nơi agent có thể kiểm tra giả thuyết và thao tác để khắc phục lỗi như một kỹ sư trực.

---

# CHƯƠNG 3: PHƯƠNG PHÁP CỦA NHÓM

Chương 2 cho thấy ba cách tiếp cận hiện có mạnh ở những phần việc khác nhau: kỹ sư biết kiểm chứng, phương pháp thống kê tính được trên toàn bộ dữ liệu, còn mô hình ngôn ngữ lớn suy luận được. Chương này trình bày trợ lý điều tra sự cố mà nhóm xây dựng để kết hợp ba ưu điểm đó. Mục 3.1 nêu yêu cầu đối với trợ lý, và mục 3.2 giới thiệu kiến trúc cùng luồng xử lý một sự cố. Ba mục tiếp theo đi vào từng thành phần của luồng đó: dữ liệu giám sát (mục 3.3), bộ công cụ phân tích (mục 3.4), agent điều tra và agent phản biện (mục 3.5). Mục 3.6 ghép các thành phần lại qua một phiên điều tra mẫu, cho thấy agent dùng từng công cụ để làm gì và hiểu kết quả ra sao. Mục 3.7 trình bày những vấn đề khiến agent chọn nhầm tín hiệu, và cách phương pháp khắc phục từng vấn đề; đây là lý do của các lựa chọn thiết kế ở những mục trước. Mục 3.8 đối chiếu yêu cầu với thiết kế.

Các ví dụ trong chương lấy từ cùng một sự cố thật trên hệ thống Online Boutique: từ 04:16 đến 04:24 ngày 27/11/2026, `paymentservice` bị mất gói tin mạng. `paymentservice` không ghi trace, nên sự cố này cho thấy được cả cách các công cụ nhìn thấy, hoặc không nhìn thấy, một thành phần không có trace.

## 3.1 Phân tích yêu cầu

Mục này xác định ai dùng trợ lý và trợ lý phải làm được gì. Đây là căn cứ để đối chiếu các phần thiết kế ở mục 3.8.

### 3.1.1 Tác nhân

- **Người vận hành** (kỹ sư trực): người gửi yêu cầu điều tra khi có sự cố, đọc kết luận của trợ lý, và quyết định có giao cho trợ lý trực tiếp xử lý sự cố hay không.
- **Hệ thống cần vận hành:** một hệ thống gồm nhiều service, gửi metric, trace và log về bộ thu thập OpenTelemetry (OpenTelemetry Collector) [27]. Ở chế độ sửa trực tiếp, đây cũng là nơi agent thao tác.
- **Mô hình ngôn ngữ lớn:** dịch vụ bên ngoài mà agent điều tra và agent phản biện dùng để suy luận.

### 3.1.2 Ca sử dụng

```mermaid
flowchart LR
  NV["Người vận hành"]
  subgraph TL["Trợ lý điều tra sự cố"]
    UC1(["UC1 Điều tra một sự cố"])
    UC2(["UC2 Sửa trực tiếp một sự cố đang diễn ra"])
    UC3(["UC3 Đưa một hệ thống mới vào dùng"])
  end
  HT["Hệ thống cần vận hành"]
  LLM["Mô hình ngôn ngữ lớn"]
  NV --- UC1
  NV --- UC2
  NV --- UC3
  UC1 --- LLM
  UC2 --- LLM
  UC2 --- HT
  UC3 --- HT
```

**Hình 3.1.** Sơ đồ ca sử dụng

**Bảng 3.1.** Đặc tả các ca sử dụng

| Ca sử dụng | Tác nhân | Điều kiện trước | Luồng chính | Kết quả |
|---|---|---|---|---|
| UC1 Điều tra một sự cố | Người vận hành, mô hình ngôn ngữ lớn | Dữ liệu giám sát của hệ thống đã được thu thập và chuẩn hóa | (1) Người vận hành gửi một câu hỏi hoặc một cảnh báo. Câu hỏi có thể kèm khoảng thời gian, hoặc chỉ là một lời phàn nàn của người dùng, hay yêu cầu viết báo cáo sau sự cố. (2) Agent điều tra dùng các công cụ phân tích và đưa ra kết luận. (3) Agent phản biện kiểm lại kết luận. (4) Agent điều tra xem xét lời phản biện rồi chốt. | Nguyên nhân, cách nguyên nhân dẫn tới triệu chứng, bằng chứng và những điểm chưa chắc; hoặc kết luận là không thấy sự cố |
| UC2 Sửa trực tiếp một sự cố đang diễn ra | Người vận hành, hệ thống cần vận hành, mô hình ngôn ngữ lớn | Sự cố đang diễn ra; người vận hành cho phép agent thao tác trên hệ thống | (1) Người vận hành gửi cảnh báo về sự cố. (2) Agent kiểm tra hệ thống bằng các lệnh shell để tìm nguyên nhân. (3) Agent thay đổi hệ thống để loại bỏ nguyên nhân. (4) Agent kiểm lại xem triệu chứng đã hết chưa. | Hệ thống trở lại bình thường; agent báo cáo nguyên nhân, thao tác đã thực hiện và bằng chứng hồi phục; mọi lệnh đã chạy được ghi lại |
| UC3 Đưa một hệ thống mới vào dùng | Người vận hành, hệ thống cần vận hành | Hệ thống gửi metric, trace và log về bộ thu thập OpenTelemetry theo OTLP (OpenTelemetry Protocol), giao thức truyền dữ liệu giám sát chuẩn của OpenTelemetry | (1) Người vận hành khai báo cấu hình của hệ thống: dịch vụ nào tiếp nhận request của người dùng, và thành phần nào chạy bên cạnh nhưng không thuộc hệ thống. (2) Dữ liệu của hệ thống được chuẩn hóa về các bảng dữ liệu chung (mục 3.3). | Các công cụ phân tích chạy được trên dữ liệu của hệ thống mới mà không phải sửa, trong phạm vi dữ liệu mà hệ thống cung cấp: ví dụ, nếu hệ thống không ghi trace thì các công cụ dựa trên trace không có kết quả. Điều này đã kiểm trên Online Boutique, Sock Shop và OpenTelemetry Demo; nguồn dữ liệu không theo OTLP cần một bộ chuyển đổi riêng |

## 3.2 Kiến trúc tổng thể

Trợ lý gồm ba lớp, xếp theo đường đi của dữ liệu (Hình 3.2).

```mermaid
flowchart TB
  SYS["Hệ thống cần vận hành<br/>metric · trace · log"]
  U["Người vận hành"]
  subgraph D["Lớp dữ liệu"]
    C["Chuẩn hóa dữ liệu<br/>• đưa về các bảng dữ liệu chung<br/>• ghi bên được gọi cho thành phần không có trace"]
  end
  subgraph T["Lớp công cụ phân tích"]
    T1["Nhóm đọc dữ liệu<br/>overview · red · calls · series · logs"]
    T2["Nhóm phân tích<br/>BARO · Exclusive time · MicroRank · Onset"]
  end
  subgraph A["Lớp agent"]
    A1["Agent điều tra"]
    A2["Agent phản biện<br/>phiên riêng"]
  end
  SYS --> C
  C --> T1
  C --> T2
  T1 <--> A1
  T2 <--> A1
  T1 <--> A2
  T2 <--> A2
  A1 -->|"kết luận"| A2
  A2 -->|"giữ nguyên / bác bỏ"| A1
  U -->|"câu hỏi, cảnh báo"| A1
  A1 -->|"nguyên nhân và bằng chứng"| U
  A1 -.->|"chế độ sửa trực tiếp: lệnh shell"| SYS
```

**Hình 3.2.** Kiến trúc tổng thể

- **Lớp dữ liệu** chuẩn hóa dữ liệu giám sát của mọi hệ thống về cùng bốn bảng, với cùng tên trường (mục 3.3).
- **Lớp công cụ phân tích** gồm chín công cụ. Mỗi công cụ đọc hoặc phân tích dữ liệu trong khoảng thời gian được yêu cầu, rồi trả về một bảng kết quả ngắn dạng văn bản (mục 3.4). Lớp này chỉ dựa vào bốn bảng chung, nên dùng được cho mọi hệ thống đã được chuẩn hóa.
- **Lớp agent** gồm agent điều tra và agent phản biện (mục 3.5).

Trợ lý có hai chế độ làm việc, dùng các lớp này theo hai cách khác nhau:
- **Chế độ điều tra** (UC1) dùng cả ba lớp. Agent chỉ thấy dữ liệu qua kết quả của công cụ. Khi bước phản biện được bật, kết luận được agent phản biện kiểm lại.
- **Chế độ sửa trực tiếp** (UC2) chỉ dùng lớp agent. Agent thao tác thẳng lên hệ thống đang chạy bằng lệnh shell, như đường nét đứt ở Hình 3.2; chế độ này chưa dùng bộ công cụ phân tích và không có bước phản biện (mục 3.5.3).

Ở chế độ điều tra, một sự cố được xử lý qua năm bước; bước 2 đến bước 5 được vẽ ở Hình 3.3:

1. **Thu dữ liệu.** Dữ liệu giám sát của hệ thống được chuẩn hóa về bốn bảng chung.
2. **Nhận yêu cầu.** Người vận hành gửi một câu hỏi hoặc một cảnh báo. Agent điều tra nhận yêu cầu đó, kèm danh sách công cụ và quy trình điều tra.
3. **Điều tra.** Agent đặt giả thuyết và chọn công cụ để kiểm. Mỗi công cụ đọc hoặc phân tích dữ liệu trong khoảng thời gian agent chọn, rồi trả về một bảng ngắn. Agent đọc kết quả, giữ hoặc bỏ giả thuyết, rồi lặp lại cho tới khi tự đánh giá là đủ bằng chứng để kết luận.
4. **Phản biện** (khi được bật). Agent phản biện chạy trong một phiên riêng, kiểm lại kết luận bằng cùng bộ công cụ, rồi trả lời giữ nguyên hoặc bác bỏ.
5. **Trả lời.** Agent điều tra xem xét lời phản biện rồi gửi người vận hành nguyên nhân kèm bằng chứng. Khi phản biện tắt, agent điều tra trả lời ngay sau bước 3.

```mermaid
sequenceDiagram
  participant U as Người vận hành
  participant A as Agent điều tra
  participant T as Bộ công cụ
  participant R as Agent phản biện
  U->>A: câu hỏi hoặc cảnh báo
  loop đến khi đủ bằng chứng
    A->>T: công cụ và khoảng thời gian
    T-->>A: bảng ngắn
  end
  A->>R: phần giải thích, các lần gọi công cụ, kết luận (không kèm kết quả công cụ)
  loop tự kiểm trên dữ liệu
    R->>T: gọi lại công cụ
    T-->>R: bảng ngắn
  end
  R-->>A: UPHELD hoặc REFUTED, kèm lý do (một lần)
  opt cần kiểm thêm
    A->>T: gọi công cụ
    T-->>A: bảng ngắn
  end
  A->>U: nguyên nhân kèm bằng chứng
```

**Hình 3.3.** Luồng hoạt động của agent điều tra và agent phản biện, khi bật phản biện

Mục 3.6 minh họa luồng này trên sự cố của chương, với kết quả thật của từng công cụ.

**Lý do chọn kiến trúc này.** Mục 2.5 cho thấy phương pháp thống kê tính được trên toàn bộ dữ liệu nhưng không giải thích được kết quả, còn mô hình ngôn ngữ lớn suy luận được nhưng xử lý con số kém và dễ tin công cụ quá mức. Kiến trúc ba lớp giao mỗi phần việc cho bên làm tốt nó: phần tính toán nằm ở lớp công cụ, phần suy luận nằm ở agent điều tra, và việc kiểm lại kết luận nằm ở một agent thứ hai chạy độc lập.

## 3.3 Dữ liệu giám sát

Từ ba loại dữ liệu giám sát là metric, trace và log, lớp dữ liệu tạo ra bốn bảng chuẩn hóa (Bảng 3.2). Metric gốc tạo bảng metric của thành phần, trace và log tạo hai bảng tương ứng, còn bảng chỉ số ở cổng vào được tính từ trace hoặc log của dịch vụ tiếp nhận request. Dữ liệu của mọi hệ thống được đưa về cùng bốn bảng này, với cùng tên trường, nên các công cụ ở mục 3.4 dùng được cho mọi hệ thống.

Trong chương này, *thành phần* là đơn vị mà dữ liệu gốc đặt tên riêng: một service, hoặc một máy hay một bản sao khi dữ liệu ghi riêng từng bản sao, như apache01 và apache02 trên bộ dữ liệu Bank. Thành phần giữ đúng mức chi tiết mà dữ liệu gốc phân biệt: nếu dữ liệu đặt tên riêng từng bản sao, mỗi bản sao là một thành phần và các công cụ so được các bản sao với nhau; nếu chỉ phân biệt được service, các container của cùng một service được gộp thành một thành phần và không còn so được giữa các bản sao. Trên Online Boutique, mỗi service chạy một container.

**Bảng 3.2.** Các bảng dữ liệu chuẩn hóa và trường chính

| Bảng | Tạo từ | Mỗi bản ghi ứng với | Trường chính |
|---|---|---|---|
| Chỉ số ở cổng vào (`metric_app`) | trace hoặc log của dịch vụ tiếp nhận request của người dùng | một phút | thời điểm, tên dịch vụ, tỉ lệ thành công (%), thời gian phản hồi trung bình (ms), số request |
| Metric của thành phần (`metric_container`) | metric | một giá trị đo | thời điểm, thành phần, tên metric, giá trị |
| Trace (`trace`) | trace | một span, tức một bước xử lý của một request tại một thành phần | thời điểm, thành phần, mã span, mã request, mã span cha, thời lượng (ms), loại span (server, client, producer), trạng thái lỗi, bên được gọi |
| Log (`log`) | log | một dòng log | thời điểm, thành phần, loại log, nội dung |

Dữ liệu gốc khác nhau giữa các hệ thống, nên được biến đổi như sau:

1. **Thời gian.** Mọi thời điểm được đổi về số giây tính từ mốc Unix, mọi thời lượng về mili giây, vì dữ liệu gốc lẫn lộn nano giây, mili giây và giây. Các chỉ số theo phút được gán vào đầu phút.
2. **Tên thành phần.** Metric và log do docker thu thập chỉ ghi tên hoặc mã container, nên được đổi về tên service theo danh sách container của hệ thống. Ví dụ: `boutique-paymentservice-1` được đổi thành `paymentservice`.
3. **Giá trị cộng dồn.** Một bộ đếm cộng dồn từ lúc container khởi động được đổi thành tốc độ: (giá trị sau − giá trị trước) / khoảng thời gian giữa hai lần đo. Nếu bộ đếm giảm, tức container đã khởi động lại, điểm đó bị bỏ. Một histogram được đổi thành hai chuỗi: giá trị trung bình và số lần, giữa hai lần đo liên tiếp.
4. **Lời gọi và bên được gọi.** Span loại client hoặc producer là một lời gọi sang thành phần khác. Tên bên được gọi được xác định theo thứ tự: theo bảng ánh xạ từ hệ quản trị database ghi trên span (thuộc tính `db.system`, ví dụ `redis`) sang tên thành phần, nếu cấu hình của hệ thống có khai báo, với giả định mỗi hệ quản trị ứng với đúng một thành phần; nếu không thì theo thuộc tính `peer.service`, `server.address` hoặc `net.peer.name` của span, sau khi bỏ số cổng. Tên trùng với chính bên gọi hoặc với một thành phần không thuộc hệ thống bị bỏ qua; khi không có thuộc tính nào, trường này để trống. Nhờ trường này, một thành phần không ghi trace vẫn xuất hiện như một thành phần được gọi tới (mục 3.7.3). Ví dụ: span của `checkoutservice` ghi `net.peer.name = paymentservice`, nên `paymentservice` vẫn có mặt dù không ghi span nào.
5. **Chỉ số ở cổng vào.** Mỗi phút, số request, tỉ lệ thành công và thời gian phản hồi trung bình được tính từ các span loại server của dịch vụ tiếp nhận request. Nếu dịch vụ này không ghi span, ba chỉ số được lấy từ log truy cập của nó.
6. **Dữ liệu không thuộc hệ thống.** Dữ liệu của bộ thu thập, bộ tạo tải và hệ thống bật lỗi (nếu có) bị loại bỏ, để agent không biết lỗi nào đang được bật.

## 3.4 Bộ công cụ phân tích

Mục này mô tả mỗi công cụ trả lời câu hỏi gì, tính thế nào, trả về gì, và kết quả nên được hiểu ra sao. Cách agent phối hợp các công cụ trong một phiên điều tra được minh họa ở mục 3.6; lý do có từng công cụ được trình bày ở mục 3.7.

### 3.4.1 Nguyên tắc chung

**Khoảng tham chiếu.** Mỗi công cụ so dữ liệu trong khoảng thời gian đang xem với một khoảng tham chiếu, được coi là trạng thái bình thường của hệ thống. Khoảng tham chiếu khác nhau giữa các công cụ (Bảng 3.3). Giả định này không phải lúc nào cũng đúng: nếu khoảng tham chiếu đã chứa sự cố hoặc tải thay đổi, các chỗ lệch được tính so với một khoảng tham chiếu đã có sự cố hoặc biến động tải.

**Bảng 3.3.** Khoảng tham chiếu và cách so của các công cụ

| Công cụ | Khoảng tham chiếu | Cách so |
|---|---|---|
| `overview` (phần chỉ số ở cổng vào), `calls`, `series`, `logs` | một giờ ngay trước khoảng đang xem | so trực tiếp giá trị, số lượng hoặc trung bình |
| `exclusive`, `traces` | một giờ ngay trước khoảng đang xem | điểm lệch, chỉ xét chiều tăng (`exclusive`); phân vị 99 của request cùng dạng (`traces`) |
| `red`, `onset`, `overview` (phần tóm tắt RED) | 15 giá trị ngay trước mỗi điểm (cửa sổ trượt) | mức lệch theo z-score hoặc phân vị; xét cả chiều tăng và chiều giảm cho lưu lượng |
| `baro` | các phút trước điểm thay đổi | điểm lệch, chỉ xét chiều tăng |

*Điểm lệch* của một giá trị x là (x − trung vị) / IQR, với trung vị và IQR (khoảng tứ phân vị) tính trên khoảng tham chiếu. Điểm từ 3 trở lên được coi là đáng chú ý. Khi IQR dương nhưng rất nhỏ, như ở một chuỗi gần như không đổi, chỉ một thay đổi nhỏ cũng cho điểm rất cao (mục 3.7.1). Khi IQR bằng 0, công cụ dùng một giá trị thay thế để tránh chia cho 0: BARO dùng 1, còn `exclusive` dùng 1 ms, là độ phân giải của thời lượng.

Ngoài ra, mọi công cụ tuân theo ba nguyên tắc:
- **Không công cụ nào kết luận nguyên nhân.** Các công cụ đọc dữ liệu trả về dữ liệu đã tổng hợp để agent tự diễn giải; các công cụ phân tích đánh dấu hoặc xếp hạng chỗ lệch.
- **Mỗi lần gọi trả về một bảng kết quả ngắn, tối đa 40.000 ký tự.** Các lệnh lọc (mục 3.7.9) được áp lên kết quả trước khi cắt, nên agent dùng chúng để lấy đúng phần cần xem. Nếu kết quả vẫn dài hơn giới hạn, phần vượt quá bị cắt bỏ và agent không được báo. Các bước tính trung gian không được trả về.
- **Mô tả của mỗi công cụ, và phần đầu kết quả của nó, ghi rõ công cụ tính gì và không thấy được gì.**

Chín công cụ được chia theo câu hỏi mà chúng trả lời. Bảng 3.4 ghi bước của quy trình điều tra (mục 3.5.1) mà mỗi công cụ thường được dùng; một công cụ vẫn có thể được gọi ở bước khác.

**Bảng 3.4.** Các công cụ theo câu hỏi mà chúng trả lời

| Câu hỏi | Bước thường dùng | Công cụ |
|---|---|---|
| Hệ thống có bị ảnh hưởng không, từ lúc nào? | 1. Triage | `overview` |
| Lưu lượng, lỗi, độ trễ của từng thành phần và từng lời gọi ra sao? | 2. RED | `red`, `calls` |
| Tài nguyên và log của một thành phần ra sao? | 3. USE | `series`, `logs` |
| Trên toàn hệ thống, chỗ nào lệch nhiều nhất? | 4. Diagnose | `baro`, `exclusive`, `traces` |
| Một thành phần bị nghi có lệch trước các bên gọi nó không? | 5. Test | `onset` |

### 3.4.2 Công cụ đọc dữ liệu

**`overview`** trả lời câu hỏi đầu tiên của mọi cuộc điều tra: người dùng có bị ảnh hưởng không, và từ phút nào. Công cụ trả về ba phần:
- bảng chỉ số ở cổng vào theo từng phút: tỉ lệ thành công, thời gian phản hồi, số request;
- danh sách các thành phần có metric hoặc log mà không có span, tức những thành phần không được quan sát qua span của chính chúng; các công cụ dựa trên trace chỉ thấy chúng gián tiếp, khi bên gọi có ghi tên chúng (mục 3.7.3);
- tóm tắt các chuỗi RED bị lệch (theo cách tính của `red`), mỗi dòng gồm thành phần, chuỗi, khoảng phút lệch và mức trước → sau.

Phút đầu tiên chỉ số ở cổng vào xấu đi là mốc thô của sự cố.

**`red`** trả về các chuỗi lưu lượng (Rate), lỗi (Errors) và thời lượng (Duration) theo từng phút, theo phương pháp RED [9], cho mọi thành phần hoặc cho một thành phần được chỉ định. Các chuỗi được giữ riêng theo nguồn: số dòng log, số dòng log mang mã HTTP 5xx, số span, số span lỗi và thời lượng span trung bình. Phút nào lệch so với 15 phút ngay trước thì được đánh dấu tăng (↑) hoặc giảm (↓). Vì lấy được cả từ log, công cụ này dùng được cho thành phần không có trace. Số dòng log chỉ phản ánh lưu lượng khi mỗi request ghi một dòng, như ở log truy cập của web server. Ví dụ, một bản sao có lượng log truy cập giảm mạnh trong khi bản sao còn lại tăng tương ứng là dấu hiệu bản sao đó ngừng phục vụ.

**`calls`** liệt kê các cặp bên gọi → bên được gọi, với số lời gọi và thời lượng trung bình của lời gọi, so với giờ tham chiếu. Một lời gọi là một span ở bên gọi có span con nằm trên thành phần khác, hoặc một span ở bên gọi có ghi bên được gọi khi bên đó không ghi span (mục 3.3, biến đổi 4); mỗi lời gọi chỉ được đếm một lần. Thời lượng của lời gọi là thời lượng của chính span đó, tính từ lúc gửi lời gọi tới lúc nhận phản hồi, chứ không phải thời gian xử lý của cả bên gọi. Lời gọi nào chậm đi cho biết chặng có vấn đề nằm giữa hai thành phần nào. Lời gọi nào giảm hẳn chỉ cho biết lưu lượng giữa hai thành phần đã giảm; muốn biết request có tới được bên được gọi hay không cần thêm bằng chứng, như span lỗi.

**`series`** trả về giá trị từng phút của các metric của một thành phần, kèm trung bình và độ lệch chuẩn lúc tham chiếu. Agent dùng công cụ này để xem từng tài nguyên theo phương pháp USE [10]. Với container do docker đo, mức dùng (utilisation) là các metric như `container.cpu.usage.total.rate` hay `container.memory.usage.total`; mức bão hòa (saturation) là thời gian bị giới hạn CPU, `container.cpu.throttling_data.throttled_time.rate`; lỗi (errors) là số gói tin mạng bị bỏ, `container.network.io.usage.rx_dropped{interface=eth0}.rate`.

**`logs`** trả về số dòng log mỗi phút và vài dòng mẫu của một thành phần. Agent cũng có thể chỉ ra một con số trong dòng log bằng một biểu thức chính quy; khi đó công cụ trả về trung vị và p95 (phân vị 95) của con số đó theo từng phút. Ví dụ, dòng log truy cập `GET /login 200 22.695 ms` của Sock Shop chứa thời gian xử lý của request; biểu thức `([0-9.]+) ms` lấy ra con số này, để agent xem thời gian xử lý ở phía thành phần đó có tăng hay không.

### 3.4.3 Công cụ phân tích

**`baro`** (BARO [11]) tìm thời điểm hệ thống đổi trạng thái, rồi xếp hạng mọi chuỗi metric theo mức lệch sau thời điểm đó. Công cụ làm ba bước:
1. Chạy BOCPD [12] trên các chuỗi thời gian phản hồi và tỉ lệ lỗi của dịch vụ để tìm điểm thay đổi.
2. Chấm mỗi chuỗi bằng điểm lệch lớn nhất sau điểm thay đổi, so với các phút trước đó.
3. Trả về điểm thay đổi và 20 chuỗi có điểm cao nhất. Mỗi dòng gồm điểm, phút đầu tiên sau điểm thay đổi mà chuỗi đạt điểm 3, trung vị lúc trước và giá trị cao nhất.

Bảng xếp hạng của BARO là một gợi ý về những chỗ lệch nhiều nhất trên toàn hệ thống. Agent phải tự kiểm lại các chỗ đó, vì dữ liệu có nhiều nhiễu (mục 3.7.1).

**`exclusive`** (exclusive time, theo CRISP [15]) tách thời gian của mỗi thành phần làm hai phần:
- *processing* = thời lượng span của thành phần − tổng thời lượng các span con của nó (các lời gọi nó gửi đi), tức phần thời gian thành phần tự xử lý;
- *network in* = thời lượng lời gọi của bên gọi − thời lượng span phục vụ của thành phần, tức phần thời lượng của lời gọi không nằm trong span phục vụ: thời gian truyền trên mạng ở cả hai chiều, và thời gian chờ trước khi thành phần bắt đầu xử lý.

Ví dụ, một request đi qua chuỗi A → B → C. Nếu C tự chậm thêm 500 ms, thời lượng span của cả A, B, C đều tăng 500 ms, nhưng chỉ processing của C thay đổi. Nếu mạng vào B chậm thêm 300 ms, chỉ network in của B thay đổi. Công cụ trả về các chuỗi theo phút có điểm lệch từ 3 trở lên, mỗi dòng gồm thành phần, loại (processing hay network in), mức tham chiếu → mức cao nhất, điểm và khoảng phút lệch. Processing tăng nghĩa là thành phần tự chậm; network in tăng nghĩa là phần thời gian ngoài xử lý của thành phần tăng, thường do mạng hoặc hàng đợi giữa bên gọi và nó. Một bên gọi mà thời gian tăng chỉ do chờ lời gọi tới thành phần phía sau thì không có chuỗi nào lệch.

Phép trừ có hai điều kiện:
- **Các lời gọi con chạy lần lượt.** Khi chúng chạy song song, tổng thời lượng của chúng lớn hơn thời gian chờ thật, nên processing bị tính thấp đi; kết quả âm được tính là 0.
- **Bên được gọi có ghi span.** Nếu không, toàn bộ thời lượng của lời gọi được tính là network in của nó. Khi đó, network in gồm cả thời gian thành phần đó tự xử lý, và công cụ không tách được mạng chậm với thành phần tự chậm.

**`traces`** (MicroRank [14]) xếp hạng các thành phần theo mức có mặt trong các request bất thường. Công cụ làm bốn bước:
1. Chia request thành hai nhóm. Hai request cùng dạng khi chúng có cùng cây thao tác: cùng các thao tác, mỗi thao tác là một thành phần ở vai trò phục vụ hay gọi ra, với cùng quan hệ cha–con. Một request là bất thường nếu nó chậm hơn phân vị 99 của các request cùng dạng trong giờ tham chiếu, hoặc nếu một lời gọi của nó thiếu span kỳ vọng ở bên được gọi, với điều kiện trong giờ tham chiếu lời gọi đó hầu như luôn có span ở bên được gọi (từ 99% trở lên). Tiêu chí thứ hai giả định trace được thu đầy đủ, nên span bị mất trong lúc thu thập cũng bị tính là lời gọi thất bại. Các request còn lại là bình thường.
2. Dựng đồ thị nối mỗi request với các thao tác mà nó đi qua.
3. Chạy PageRank cá nhân hóa trên đồ thị đó, một lần cho mỗi nhóm, để mỗi thao tác có một điểm trong nhóm bất thường và một điểm trong nhóm bình thường.
4. Gộp hai điểm bằng công thức Ochiai có trọng số (công thức 8 của bài báo). Với mỗi thao tác o, gọi F và P là điểm PageRank của o trong nhóm bất thường và nhóm bình thường; N_ef và N_ep là số request bất thường và bình thường có o; N_f là tổng số request bất thường. Khi đó:

   O_ef = F · N_ef,  O_nf = F · (N_f − N_ef),  O_ep = P · N_ep

   Ochiai(o) = O_ef / √[(O_ef + O_ep) × (O_ef + O_nf)]

   Điểm của một thành phần là điểm cao nhất trong các thao tác của nó.

Thành phần có điểm cao là thành phần có mặt nhiều trong request bất thường so với trong request bình thường, sau khi đã tính theo trọng số PageRank. Công thức đối chiếu mức có mặt giữa hai nhóm; một thành phần có mặt trong mọi request vẫn có điểm khác 0 và vẫn có thể đứng cao trong bảng, nên agent cần kiểm thêm trước khi coi nó là nguyên nhân. Công cụ chỉ xếp hạng khi có cả request bất thường lẫn request bình thường; nếu thiếu một trong hai nhóm, hoặc thiếu dữ liệu trong giờ tham chiếu, công cụ báo không có kết quả.

**`onset`** kiểm thứ tự thời gian của một thành phần đang bị nghi. Lỗi lan từ bên được gọi sang bên gọi, nên nếu X là nguyên nhân thì thông thường các chuỗi của X bắt đầu lệch không muộn hơn các bên gọi nó. Công cụ đo thời điểm phát hiện được chỗ lệch trên từng chuỗi, không phải thời điểm lỗi phát sinh, nên kết quả là một phép kiểm tính tương thích về thời gian chứ không phải bằng chứng nhân quả. Công cụ làm bốn bước:
1. Lấy mọi chuỗi theo phút của thành phần: metric, exclusive time, thời lượng span, và lưu lượng RED.
2. So mỗi giá trị với 15 giá trị ngay trước nó, rồi xếp vào một trong bốn mức: bình thường, moderate (hơi lệch), warning (lệch), critical (lệch mạnh). Mức được tính bằng z-score, với ngưỡng 1,5, 2 và 3 độ lệch chuẩn; khi 15 giá trị trước gần như chỉ có một giá trị, mức được tính bằng phân vị thay cho z-score.
3. Coi một đợt lệch là ít nhất 2 giá trị liên tiếp từ mức warning trở lên, và lùi điểm bắt đầu về các giá trị moderate nằm ngay trước đợt, vì điểm phát hiện được thường nằm giữa sự cố chứ không ở đầu.
4. Làm như vậy với thời lượng span của các bên gọi thành phần đó, rồi đánh dấu bên gọi nào bắt đầu lệch sớm hơn X quá 60 giây.

Kết quả gồm các chuỗi lệch của thành phần, xếp theo thời điểm bắt đầu lệch, và các bên gọi kèm thời điểm chúng bắt đầu lệch. Đây là phép kiểm tính tương thích về thời gian ở độ phân giải một phút: không bên gọi nào bị đánh dấu thì thứ tự phù hợp với giả thuyết X là nguyên nhân; một bên gọi bị đánh dấu là dấu hiệu cần kiểm thêm, chứ không tự động bác bỏ giả thuyết, vì chuỗi của X có thể được phát hiện muộn hơn do khác đại lượng đo hoặc độ nhạy. Hai thành phần lệch trong cùng một phút được coi là không phân định được thứ tự.

## 3.5 Agent điều tra và agent phản biện

### 3.5.1 Agent điều tra

Agent điều tra nhận ba thứ: yêu cầu của người vận hành, danh sách công cụ kèm mô tả, và một quy trình điều tra. Quy trình do nhóm xây dựng dựa trên vòng Triage – Examine – Diagnose – Test – Treat của sách Google SRE [8] (mục 2.2): bước Examine được tách thành hai bước RED và USE, và có thêm bước Conclude để viết kết luận. Quy trình gồm sáu bước:
1. *Triage:* triệu chứng là gì, nặng tới đâu, bắt đầu từ lúc nào.
2. *RED, từ trên xuống* [9]: với từng thành phần trên đường đi của request, xem lượng request, lỗi và thời lượng.
3. *USE, từ dưới lên* [10]: với từng tài nguyên (CPU, bộ nhớ, đĩa, mạng) của mọi thành phần, xem mức dùng, mức bão hòa và lỗi.
4. *Diagnose:* ghi ra các nguyên nhân có thể giải thích những gì đã thấy.
5. *Test:* chọn công cụ để phân biệt các nguyên nhân đó với nhau.
6. *Conclude:* nêu nguyên nhân, cách nó dẫn tới triệu chứng, bằng chứng, và những gì chưa chắc.

Bước Treat chỉ dùng ở chế độ sửa trực tiếp (mục 3.5.3). Quy trình là một phương pháp, không phải thứ tự bắt buộc: agent có thể lặp lại, bỏ qua hoặc quay lại một bước. Lời nhắc (prompt) của agent chỉ gồm yêu cầu, một câu giới thiệu công cụ, và sáu bước trên.

Mỗi lần gọi công cụ, agent có thể chỉ định khoảng thời gian muốn xem. Một yêu cầu không kèm khoảng thời gian thường vẫn nêu mốc thời gian ở dạng tự nhiên, ví dụ "sáng ngày 26/11, người dùng phàn nàn trang giỏ hàng chậm" hay "cảnh báo lúc 06:28"; agent dựa vào mốc đó để chọn khoảng, rồi mở rộng hoặc thu hẹp để tìm lúc có triệu chứng. Nếu agent không chỉ định khoảng, công cụ dùng một khoảng mặc định đi kèm yêu cầu; trong các thử nghiệm của nhóm, đó là khoảng 30 phút của ca mà câu hỏi được tạo ra, và câu hỏi không nêu khoảng này. Agent tự quyết định khi nào đủ bằng chứng để kết luận. Phiên kết thúc khi agent viết kết luận; nếu chạm giới hạn số lượt gọi mô hình đặt trong cấu hình trước khi có kết luận, phiên dừng với thông báo hết lượt và không có kết luận. Nếu đã kiểm mà không thấy dấu hiệu sự cố, agent kết luận là không quan sát thấy sự cố trong dữ liệu đã xem, kèm những gì đã kiểm; điều này khác với việc xác nhận hệ thống không có sự cố.

### 3.5.2 Agent phản biện

Sau khi agent điều tra kết luận, agent phản biện kiểm lại kết luận đó trên dữ liệu:
- **Chạy trong một phiên riêng.** Agent phản biện không dùng chung ngữ cảnh với agent điều tra, nhưng được đọc lập luận của agent điều tra để kiểm từng bước. Nó độc lập về phiên làm việc, không độc lập với lập luận đã có.
- **Đầu vào:** yêu cầu ban đầu; phần giải thích agent điều tra đã viết ra; các lần gọi công cụ của nó theo đúng thứ tự, gồm tên công cụ, tham số và lý do gọi; và kết luận. Agent phản biện không nhận kết quả công cụ mà agent điều tra đã đọc; cần dữ liệu thì nó tự gọi lại bằng cùng bộ công cụ.
- **Nó kiểm ba điều:** mỗi bước suy luận có đúng với dữ liệu, theo đúng thứ tự đã nêu không; có bằng chứng nào chống lại kết luận không; có cách giải thích nào khớp với triệu chứng hơn không.
- **Đầu ra:** mở đầu bằng UPHELD (giữ nguyên) hoặc REFUTED (bác bỏ), kèm lý do. Nếu bác bỏ, nó nêu cách giải thích mà nó cho là khớp dữ liệu hơn.
- **Chỉ một vòng:** lời phản biện được gửi lại agent điều tra đúng một lần. Agent điều tra xem xét, kiểm thêm bằng công cụ nếu cần, rồi chốt; quyết định cuối cùng thuộc agent điều tra.

Phản biện là một bước có thể bật hoặc tắt; lý do được trình bày ở mục 3.7.6.

### 3.5.3 Chế độ sửa trực tiếp

Ở chế độ này, sự cố đang diễn ra trên hệ thống thật. Agent nhận cảnh báo của người vận hành, ví dụ "người dùng báo hệ thống có vấn đề", cùng một công cụ chạy lệnh shell trên máy chạy hệ thống: agent gửi một lệnh, nhận lại những gì lệnh in ra, và có thể chạy nhiều lệnh nối tiếp nhau. Nó kiểm tra và thay đổi hệ thống trực tiếp như một kỹ sư trực, ví dụ xem trạng thái container hay gửi thử request. Không có công cụ nào được viết riêng cho chế độ này. Quy trình ở mục 3.5.1 có thêm bước *Treat* trước bước kết luận: thay đổi để loại bỏ nguyên nhân, rồi kiểm lại xem triệu chứng đã hết chưa. Báo cáo cuối gồm nguyên nhân được xác định, các thao tác đã thực hiện, bằng chứng kiểm tra và trạng thái hồi phục quan sát được. Mọi lệnh agent đã chạy được ghi lại để người vận hành xem lại.

**Giới hạn.** Chế độ này chưa dùng bộ công cụ phân tích và chưa có bước phản biện. Lý do là dữ liệu giám sát hiện chỉ được chuẩn hóa theo lô, sau khi một phiên thu thập kết thúc; chưa có đường chuẩn hóa liên tục cho hệ thống đang chạy.

## 3.6 Một phiên điều tra mẫu

Mục này minh họa phần điều tra của luồng ở Hình 3.3 (bước 2 và 3) trên sự cố của chương; một lần phản biện thật được trình bày ở mục 3.7.6. Người vận hành hỏi: "Từ 04:00 đến 04:30 ngày 27/11, hệ thống có sự cố gì?". Trong Bảng 3.5, cột "Công cụ trả về" là kết quả thật khi chạy công cụ trên dữ liệu của sự cố. Các cột còn lại là phần minh họa do nhóm viết, cho thấy agent dùng mỗi kết quả để làm gì; đây không phải bản ghi của một phiên chạy thật.

**Bảng 3.5.** Một phiên điều tra mẫu trên sự cố `paymentservice` mất gói tin

| Bước | Agent gọi gì, để làm gì | Công cụ trả về | Agent hiểu ra điều gì |
|---|---|---|---|
| 1. Triage | `overview`: xem người dùng có bị ảnh hưởng không | Thời gian phản hồi trung bình theo phút ở cổng vào tăng từ khoảng 12 ms lên tới 29,6 ms trong 04:16–04:23; tỉ lệ thành công ở cổng vào vẫn 100%. Thời lượng span trung bình theo phút của `checkoutservice` tăng từ 1,6 ms lên tới 78 ms. `paymentservice` nằm trong danh sách thành phần không có span | Request chậm đi từ 04:16, và không ghi nhận request thất bại ở cổng vào. Trong các thành phần có span, `checkoutservice` chậm rõ nhất. `paymentservice` không có span, nên phải xét nó qua bên gọi |
| 2. RED | `calls`: xem phần chậm của `checkoutservice` nằm ở lời gọi nào | Thời lượng trung bình trên cả 30 phút của lời gọi `checkoutservice → paymentservice` tăng từ 1,5 ms lên 43,6 ms; các lời gọi khác của `checkoutservice` không đổi | Phần chậm nằm ở lời gọi tới `paymentservice`, không nằm ở các lời gọi khác |
| | `red` cho `paymentservice`: xem lượng log của `paymentservice` có thay đổi không | Số dòng log mỗi phút đều khoảng 100–120, không phút nào bị đánh dấu | Lượng log không giảm, nên không có dấu hiệu `paymentservice` ngừng ghi log; từ đây chưa suy ra được nó xử lý request nhanh hay chậm |
| 3. USE | `series` cho các metric mạng của `paymentservice`: xem tài nguyên mạng của nó có dấu hiệu lỗi không | Lượng byte nhận và gửi mỗi giây vẫn trong mức tham chiếu; số gói tin bị bỏ ở cả hai chiều vẫn bằng 0 | Metric mạng do docker đo không ghi nhận lỗi, nên chưa phân biệt được mạng chậm với `paymentservice` tự chậm |
| 4. Diagnose | `baro`: xem trên toàn hệ thống còn chỗ nào lệch mạnh, để lập danh sách nguyên nhân có thể | Điểm thay đổi là 04:21. Đứng đầu là các chuỗi đọc ghi đĩa của `adservice`, `productcatalogservice` và `redis-cart`. `paymentservice` không có trong 20 chuỗi đầu | Điểm thay đổi muộn hơn lúc triệu chứng bắt đầu (04:16), nên agent không dùng nó làm thời điểm sự cố. Lời gọi tới `adservice`, `productcatalogservice` và `cartservice` (thành phần dùng `redis-cart`) không chậm đi (bước 2), nên các chuỗi đĩa không giải thích được độ chậm của lời gọi tới `paymentservice`. Còn lại hai nguyên nhân có thể: (a) `checkoutservice` tự xử lý chậm; (b) lời gọi vào `paymentservice` chậm, do mạng hoặc do chính `paymentservice` |
| 5. Test | `exclusive`: phân biệt (a) với (b) | Chỉ có một chuỗi lệch: network in của `paymentservice`, trung bình theo phút tăng từ 1,4 ms lên tới 489 ms trong 04:16–04:23. Processing của `checkoutservice` không lệch | `checkoutservice` không tự chậm, thời gian tăng của nó là do chờ lời gọi: bác (a). Thời gian tăng nằm ở lời gọi vào `paymentservice`: ủng hộ (b). Vì `paymentservice` không ghi span, đại lượng này gồm cả thời gian trên mạng lẫn thời gian `paymentservice` tự xử lý |
| | `onset` cho `paymentservice`: kiểm thứ tự thời gian | Network in của `paymentservice` lệch từ 04:16, cùng phút với `checkoutservice`. Bộ nhớ của `paymentservice` tăng dần từ 04:01 | Thứ tự không mâu thuẫn với (b). Bộ nhớ tăng từ 15 phút trước triệu chứng và không có bước nhảy lúc 04:16; agent ghi nhận đây là một thay đổi có từ trước, chưa có bằng chứng liên hệ với triệu chứng |
| 6. Conclude | Viết kết luận | | Nguyên nhân nằm ở lời gọi từ `checkoutservice` vào `paymentservice`, bắt đầu lúc 04:16: mạng tới `paymentservice` hoặc chính `paymentservice` chậm đi, làm `checkoutservice` và `frontend` chậm theo. Bằng chứng: `calls`, `exclusive`, `onset`. Điểm chưa chắc: `paymentservice` không ghi span và metric mạng không ghi nhận lỗi, nên dữ liệu chưa tách được hai khả năng mạng hay xử lý; dữ liệu theo phút cũng không cho biết thành phần nào lệch trước trong phút 04:16 |

Phiên mẫu kết thúc ở mức khoanh vùng: agent xác định được lời gọi có vấn đề và thời điểm bắt đầu, nhưng dữ liệu hiện có không đủ để tách mạng chậm với `paymentservice` tự chậm. Qua phiên mẫu, mỗi công cụ đóng một vai riêng:
- `overview` cho mốc thời gian và độ phủ của trace;
- `calls` khoanh lời gọi có vấn đề;
- `red` cho biết lượng log hay lưu lượng của một thành phần không có trace có thay đổi không;
- `series` cho xem tài nguyên của một thành phần;
- `baro` chỉ ra những chỗ lệch khác trên toàn hệ thống để agent xét và loại trừ;
- `exclusive` tách thành phần tự chậm khỏi thành phần chỉ đang chờ;
- `onset` kiểm thứ tự thời gian và chỉ ra thay đổi có từ trước.

Không công cụ nào tự đưa ra đáp án; đáp án đến từ việc agent đối chiếu các kết quả với nhau. Phiên mẫu dùng các công cụ ở trạng thái hiện tại. Trước khi có trường bên được gọi (mục 3.7.3), lời gọi `checkoutservice → paymentservice` không xuất hiện trong `calls` và `exclusive`. Trong một phiên chạy thật với bộ công cụ ở thời điểm đó, agent điều tra kết luận nguyên nhân nằm ở `checkoutservice`; agent phản biện bác bỏ kết luận này, và sau phản biện, câu trả lời được sửa thành `paymentservice` (mục 3.7.6).

## 3.7 Các vấn đề khiến agent chọn nhầm tín hiệu và cách khắc phục

Các lựa chọn ở mục 3.3–3.5 xuất phát từ những lần agent chọn nhầm tín hiệu. Mục này trình bày năm vấn đề nằm ở dữ liệu và công cụ (mục 3.7.1–3.7.5), và bốn vấn đề nằm ở cách agent làm việc (mục 3.7.6–3.7.9). Mỗi mục nêu vấn đề, cách khắc phục đã chọn, hiệu quả đo được và giới hạn còn lại.

Các số liệu trên bộ dữ liệu Bank dùng các tập sau:
- **toàn bộ** 136 câu hỏi, với 154 lỗi, vì một câu có thể có nhiều lỗi;
- **tập phát triển** gồm 40 câu (44 lỗi), mà nhóm đã xem trong lúc xây dựng công cụ;
- **tập kiểm tra** gồm 96 câu còn lại (110 lỗi);
- **một số tập con nhỏ hơn**, được nêu rõ ở chỗ dùng.

Tập kiểm tra không được dùng để chỉnh công cụ hay lời nhắc theo từng câu, nhưng một số kết quả trên tập này đã được dùng để so sánh các phương án ở mục 3.7.1 và 3.7.2. Vì vậy, đánh giá độc lập ở chương 4 cần dùng những câu chưa được dùng vào quyết định nào ở chương này. Các thử nghiệm ở mục này nhằm chọn thiết kế, nên chỉ giữ những kết quả cần cho từng quyết định.

### 3.7.1 Nhiễu trong dữ liệu và cách dùng BARO

**Vấn đề.** Lúc hệ thống bình thường, dữ liệu vẫn có nhiều chỗ lệch. Trên các khoảng thời gian không có lỗi của bộ dữ liệu Bank, mỗi khoảng vẫn có 130–330 chuỗi metric đạt điểm BARO từ 3 trở lên. Nhiễu có ba dạng:
- **Chuỗi gần như không đổi.** IQR gần bằng 0, nên chỉ một thay đổi nhỏ cũng cho điểm rất cao. Ví dụ: một chuỗi đổi từ 58,09 lên 58,13 triệu byte được 33.760 điểm.
- **Đột biến ngắn.** Chỉ một phút một nhân CPU của apache01 lên 100% là đủ để chuỗi đó đứng đầu bảng xếp hạng. Ở câu bank-001, mọi lần chạy, agent đều kết luận theo một đợt tăng ngắn của một nhân CPU trên IG01.
- **Tăng dần bình thường.** Bộ nhớ của IG02 tăng 0,02–0,09 MB mỗi phút lúc bình thường. Xét theo mức, chuỗi này giống một lỗi rò bộ nhớ thật, như MG02 tăng 18–30 MB mỗi phút.

BARO bị ảnh hưởng nặng nhất bởi nhiễu, vì bốn lý do:
1. **Điểm thay đổi thường sai.** BOCPD chỉ nhìn các chuỗi thời gian phản hồi và tỉ lệ lỗi, rồi lấy điểm thay đổi đầu tiên. Nhiều lỗi không làm các chuỗi này thay đổi, và nếu trong khoảng thời gian có một sự cố khác xảy ra trước thì BOCPD chọn sự cố đó. Trên toàn bộ 136 câu của bộ dữ liệu Bank, điểm thay đổi chỉ đúng trong 60 giây ở 24% số câu, và 47% số câu có điểm thay đổi rơi đúng vào đầu khoảng thời gian. Trong thí nghiệm của bài báo BARO, dữ liệu được cắt sẵn quanh đúng thời điểm bơm lỗi; trong RCAEval [16], thời điểm này được truyền từ bên ngoài; còn trong vận hành thật, nó đến từ hệ thống cảnh báo. Ở bài toán của nhóm, thời điểm lỗi lại là một phần của câu hỏi.
2. **Chấm điểm theo một điểm lẻ.** Điểm của một chuỗi là giá trị lệch lớn nhất, nên một đột biến một phút được điểm bằng một lỗi kéo dài nhiều phút. Ở câu bank-114, một đợt đọc ghi đĩa ngắn của Tomcat02 được 284 điểm, cao hơn CPU của chính máy đó tăng từ 26% lên 76% trong 5 phút (245 điểm).
3. **So mức, không so tốc độ.** BARO không phân biệt được chuỗi tăng dần do lỗi với chuỗi tăng dần bình thường, vì hai chuỗi chỉ khác nhau ở tốc độ tăng.
4. **Gói phần mềm của tác giả lệch với bài báo.** Gói chỉ chấm chiều tăng, trong khi bài báo lấy trị tuyệt đối. Gói cũng bỏ các chuỗi không đổi trước điểm thay đổi, nên một chuỗi như số kết nối FIN-WAIT đi từ 0 lên 59 không bao giờ được chấm.

**Các hướng đã thử.** Nhóm thử bốn hướng để BARO tự tách được lỗi khỏi nhiễu:
- **Đổi công thức điểm,** ví dụ đặt một giá trị tối thiểu cho IQR, hoặc thay IQR bằng độ lệch tuyệt đối trung vị (MAD), để giảm điểm của các chuỗi gần như không đổi. Không công thức nào tách được lỗi khỏi nhiễu.
- **Thêm vào BARO các chuỗi lượng log, số span và độ trễ span,** để BARO thấy cả những lỗi không làm metric lệch rõ. Các chuỗi mới bị chìm: một đợt lượng log giảm từ vài trăm xuống 0 chỉ được vài điểm, trong khi các metric gần như không đổi được hàng nghìn điểm.
- **Dùng TORAI [25],** một phương pháp nhiều nguồn dành cho điểm mù trong đồ thị gọi. TORAI phân cụm các thành phần theo vectơ mức lệch bằng mô hình hỗn hợp Gauss, rồi tìm nguyên nhân trong từng cụm. Trên bộ dữ liệu Bank, phép phân cụm chỉ có 14 điểm dữ liệu, ứng với 14 máy, quá ít để ước lượng các cụm một cách ổn định.
- **Lấy điểm thay đổi từ một quy tắc cảnh báo theo ngưỡng của chỉ số dịch vụ** (kiểu SLO, mục tiêu mức dịch vụ), như cách làm trong vận hành thật. Quy tắc này hiếm khi trúng thời điểm lỗi, và còn báo cả ở các khoảng bình thường, vì độ trễ tăng theo tải.

Điều còn thiếu là ngữ cảnh để biết chỗ lệch nào là lỗi, chứ không phải một công thức khác.

**Khắc phục.** Phương pháp không cố làm cho BARO tự tách được lỗi khỏi nhiễu, mà đổi vai trò của nó:
- **Giữ đúng gói phần mềm mà nhóm tác giả BARO công bố,** chấm một chiều như mặc định của gói, để kết quả khớp với mã nguồn của tác giả; cách chấm hai chiều mô tả trong bài báo là một tùy chọn. Những chuỗi mà gói bỏ qua, như chuỗi FIN-WAIT ở trên, được agent kiểm bằng `onset` hoặc `series` trên thành phần bị nghi.
- **Ghi rõ khi không tìm thấy điểm thay đổi,** thay vì mặc nhiên lấy đầu khoảng thời gian làm mốc.
- **Coi bảng xếp hạng là một gợi ý để agent kiểm, không phải đáp án,** như ở bước 4 của phiên mẫu (mục 3.6).
- **Tìm thời điểm lỗi trên chuỗi của từng thành phần bị nghi bằng `onset`,** thay cho một điểm thay đổi chung cho cả hệ thống. Cách này khớp với cách OpenRCA [1] chọn nhãn: nhãn là thời điểm bơm lỗi, và bộ dữ liệu chỉ giữ những câu mà thời điểm này trùng với điểm đầu tiên của một đoạn bất thường trên metric của thành phần gây lỗi. Nghĩa là đáp án thời gian tìm được trên chính chuỗi của thành phần đó.

**Vì sao `onset` chỉ dùng để kiểm, không dùng để tìm.** Nhóm đã thử áp cách tính của `onset` lên toàn bộ dữ liệu, trên tập phát triển và tập kiểm tra. Các tỉ lệ dưới đây tính theo từng lỗi:
- **Tìm thời điểm,** khi đã biết đúng thành phần lỗi nhưng xét mọi chuỗi của thành phần đó: thời điểm đúng trong 60 giây ở 20% số lỗi của tập phát triển và 25% của tập kiểm tra. Phép đo này khác điều kiện với phép đo BOCPD ở trên, vì đã biết đúng thành phần và tính theo lỗi chứ không theo câu, nên hai tỉ lệ không so trực tiếp được. Điều nó cho thấy là ngay cả khi biết đúng thành phần, việc xét mọi chuỗi của thành phần vẫn cho thời điểm sai ở phần lớn số lỗi.
- **Tìm thành phần lỗi:** một lỗi được tính là tìm đúng nếu thành phần gây lỗi nằm trong n vị trí đầu của bảng xếp hạng, với n là số lỗi của câu. Theo tiêu chí này, cách tính của `onset` đúng 11% (tập phát triển) và 7% (tập kiểm tra), so với 48% và 36% của `exclusive` trong cùng lần đo. Nguyên nhân vẫn là các chuỗi gần như không đổi hoặc tăng dần, luôn chiếm đầu bảng.
- **Khi chỉ xét đúng chuỗi ứng với loại lỗi trên đúng thành phần,** thời điểm tìm được lệch 0–2 phút so với nhãn. Ở câu bank-114, processing của Tomcat02 lệch 2 phút, vượt dung sai 60 giây; thời gian xử lý và số thread bận lệch 0 phút. Ở câu bank-018, network in của Tomcat01 lệch 0 phút.

Vì vậy, `onset` được dùng để kiểm một thành phần mà agent đã nghi, không dùng để quét toàn hệ thống.

### 3.7.2 Triệu chứng lan lên bên gọi

**Vấn đề.** Span của bên gọi gồm cả thời gian chờ bên được gọi. Vì vậy, khi một thành phần chậm thì mọi thành phần phía trên nó cũng chậm theo, và nhìn thời lượng span không biết thành phần nào gây ra. Khi xếp hạng theo các request chậm (MicroRank theo bài báo), thành phần lỗi chỉ đứng hạng 1 ở 12 trong 110 lỗi của tập kiểm tra.

**Khắc phục: `exclusive`** (mục 3.4.3). Công cụ trừ thời gian chờ ra khỏi thời lượng của mỗi thành phần, nên bên gọi chỉ đang chờ không còn bị coi là chậm. CRISP [15] dựng đường găng (critical path) của mỗi request; trên bộ dữ liệu Bank, chỉ khoảng 4% span có các span con chạy chồng lên nhau, nên nhóm dùng phép trừ đơn giản như một phép gần đúng thay cho việc dựng đường găng; ảnh hưởng của các span chồng nhau tới thứ hạng chưa được đo riêng. Mỗi thời lượng là hiệu hai thời điểm đo trên cùng một máy, nên phép trừ các thời lượng không bị ảnh hưởng bởi độ lệch giữa đồng hồ của các máy. Trước đó, nhóm thử đưa thời gian tự xử lý vào MicroRank làm trọng số; trên cùng 110 lỗi, số lỗi được xếp hạng 1 tăng từ 12 lên 23, nhưng cách này lệch khỏi bài báo MicroRank, nên thời gian tự xử lý được tách thành một công cụ riêng, chấm điểm theo từng phút.

**Hiệu quả.** Lần kiểm tra khả thi khi đề xuất công cụ, bằng một script riêng trên tập kiểm tra của bộ dữ liệu Bank và chưa dùng LLM, cho kết quả dưới đây. Lần kiểm tra này dùng một cách tính sớm hơn công cụ hoàn thiện, nên số liệu không so trực tiếp được với lần đo ở mục 3.7.1:
- Với lỗi mạng ở thành phần có trace, thành phần lỗi đứng hạng 1 ở 32/35 lỗi, và thời điểm bắt đầu tăng đúng trong 60 giây ở 29/35 lỗi.
- Trên toàn bộ 110 lỗi, thành phần lỗi đứng hạng 1 ở 44 lỗi, so với 12 khi dùng MicroRank theo bài báo.
- Ở sự cố của chương, `exclusive` chỉ báo một chuỗi lệch là network in của `paymentservice` (bước 5 của phiên mẫu), dù thời lượng span của `checkoutservice` cũng tăng.

**Giới hạn.** `exclusive` không thay được BARO cho lỗi tài nguyên: chỉ 5/15 lỗi CPU và 6/26 lỗi đĩa hay bộ nhớ có thành phần lỗi đứng hạng 1, vì những lỗi này thường không làm request chậm đi. Phép trừ cũng có hai điều kiện đã nêu ở mục 3.4.3.

### 3.7.3 Thành phần không có trace

**Định nghĩa.** Thành phần không có trace là thành phần không tự ghi span (uninstrumented). Trong trace, nó chỉ xuất hiện gián tiếp, qua span client của bên gọi có ghi tên nó trong thuộc tính `peer.service` hoặc `server.address` [31]; các hệ thống APM gọi những thành phần được nhận ra theo cách này là dịch vụ suy ra (inferred service) [32].

**Vì sao có những thành phần như vậy.** Hệ thống thật hiếm khi được gắn thư viện đo đầy đủ:
- Phần mềm hạ tầng như web server, bộ cân bằng tải, database hay cache thường không ghi span. Trên bộ dữ liệu Bank, apache, Mysql và Redis không có span nào.
- Một số dịch vụ không gắn được thư viện đo. Trên Online Boutique phiên bản 0.10.3, `currencyservice` và `paymentservice` bị lỗi khi bật tracing, nên phải chạy không có trace. Tính chung, 6 trong 11 thành phần của Online Boutique không ghi span.

**Trace ghi lại gì khi lỗi nằm ở một thành phần như vậy.** Hình 3.4 là đường đi của một request đặt hàng trên Online Boutique; các thành phần viền nét đứt không ghi span.

```mermaid
flowchart LR
  U["Người dùng"] --> F["frontend"]
  F --> C["checkoutservice"]
  C -->|"lời gọi, chỉ có span của checkoutservice"| P["paymentservice"]
  C -->|"lời gọi, chỉ có span của checkoutservice"| S["shippingservice"]
  classDef nospan stroke-dasharray: 5 5
  class P,S nospan
```

**Hình 3.4.** Đường đi của một request đặt hàng trên Online Boutique; viền nét đứt là thành phần không ghi span

Giả sử mạng tới `paymentservice` gặp lỗi. Bảng 3.6 minh họa những gì trace ghi lại.

**Bảng 3.6.** Thời lượng mà trace ghi lại cho một request đặt hàng (số liệu minh họa)

| Span | Lúc bình thường | Khi mạng tới `paymentservice` gặp lỗi |
|---|---|---|
| `frontend` xử lý request | 12 ms | 210 ms |
| `checkoutservice` xử lý request | 10 ms | 208 ms |
| `checkoutservice` gọi `paymentservice` | 2 ms | 200 ms |
| `paymentservice` xử lý lời gọi | không có span | không có span |

Phần thời gian tăng thêm nằm ở `paymentservice`, nhưng trong trace nó chỉ hiện ra ở các span của `checkoutservice` và `frontend`. Trong các thành phần có span, `checkoutservice` là thành phần gần `paymentservice` nhất trên đường gọi, nên agent dễ xác định nhầm nguyên nhân là `checkoutservice`. Đây đúng là điều đã xảy ra với sự cố của chương trước khi có các cải tiến dưới đây (mục 3.6).

**Ảnh hưởng tới phán đoán, theo vị trí của thành phần trên đường đi của request.**
- **Ở cuối đường đi** (database, cache, `paymentservice`): thời gian của thành phần bị tính vào span client của bên gọi, như dòng thứ ba của Bảng 3.6, nên bên gọi trông như nguyên nhân.
- **Ở giữa đường đi:** nếu thành phần không chuyển tiếp ngữ cảnh trace, trace bị tách thành hai trace rời nhau, và quan hệ gọi giữa phần trước và phần sau bị mất.
- **Ở đầu đường đi** (apache trên bộ dữ liệu Bank): không span nào chứa thời gian của thành phần, kể cả độ trễ mạng giữa nó và thành phần kế tiếp; chỉ còn metric và log của chính nó.

Khi không có tên của thành phần trên span của bên gọi, các công cụ dựa trên trace không thể đưa thành phần đó vào danh sách nghi vấn. Khi chạy cùng 12 câu hỏi của bộ dữ liệu Bank trên bốn mô hình ngôn ngữ, có 5 câu mà mọi mô hình đều sai. Nhóm kiểm lại dữ liệu của 5 câu này: 4 câu có lỗi mạng ở apache, một thành phần ở đầu đường đi, không có span nào và chỉ có 3 metric liên quan tới mạng (số kết nối FIN-WAIT, CLOSE-WAIT và tổng số kết nối TCP). Ở cả 4 câu, các mô hình đều xác định nhầm nguyên nhân là các thành phần phía sau như IG, MG hay dockerB1.

**Khắc phục.** Phương pháp xử lý hai trong ba vị trí:
- **Ở cuối đường đi:** trường bên được gọi (mục 3.3, biến đổi 4). Nhờ trường này, `calls` và `exclusive` thấy được lời gọi tới thành phần; `traces` thì vẫn không xếp hạng được nó, vì nó không có thao tác nào trong trace.
- **Ở đầu đường đi:** công cụ `red` lấy lưu lượng và lỗi từ log của chính thành phần (mục 3.4.2), cùng danh sách thành phần không có span trong `overview` để agent biết phải xét chúng bằng log và metric.
- **Ở giữa đường đi:** phương pháp chưa xử lý trường hợp trace bị tách đôi. Trong dữ liệu của nhóm chưa gặp trường hợp này, vì các thành phần không có trace đều nằm ở đầu hoặc ở cuối đường đi.

**Hiệu quả.**
- Ở sự cố của chương, lời gọi `checkoutservice → paymentservice` xuất hiện trong `calls` (từ 1,5 ms lên 43,6 ms), và network in của `paymentservice` xuất hiện trong `exclusive` (từ 1,4 ms lên 489 ms).
- Ở câu bank-025 của bộ dữ liệu Bank, `red` cho thấy lượng access log của apache01 giảm từ 370 xuống 4 dòng mỗi phút, trong khi apache02 tăng từ 397 lên 720: apache01 gần như ngừng phục vụ và apache02 nhận phần tải đó.

**Giới hạn.** `red` không thấy lỗi tài nguyên khi request vẫn chạy bình thường, ví dụ đĩa đầy hay CPU cao. Ở sự cố của chương, lượng log của `paymentservice` không đổi; lỗi chỉ hiện ra qua lời gọi từ `checkoutservice`.

### 3.7.4 Log hiếm khi có dòng báo lỗi riêng

**Vấn đề.** Trên bộ dữ liệu Bank, chỉ 5 trong 154 lỗi làm xuất hiện thêm một loại dòng log mới, hoặc làm một loại dòng log tăng lên, ở thành phần lỗi. Ở đây, loại dòng log là nhóm các dòng giống nhau sau khi bỏ các con số. Như vậy, việc tìm một dòng log báo lỗi riêng hiếm khi dẫn tới nguyên nhân.

**Khắc phục.** Phương pháp dùng log theo hai cách khác: `red` đếm lượng dòng log mỗi phút như một chuỗi lưu lượng, nên lượng log giảm hẳn cũng là một tín hiệu; còn `logs` cho agent trích một con số trong dòng log, ví dụ thời gian xử lý, để tính trung vị và p95 theo phút.

### 3.7.5 Request bất thường của MicroRank bị định nghĩa sai

**Vấn đề.** Định nghĩa request bất thường gốc của MicroRank [14] cộng dồn thời gian của các span lồng nhau, nên ngưỡng cao hơn độ trễ thật hàng trăm lần. Ở 70 trong 136 câu của bộ dữ liệu Bank, không request nào trong khoảng thời gian của câu bị coi là bất thường, và bảng xếp hạng không còn ý nghĩa. Code của tác giả cũng lệch khỏi bài báo ở ngưỡng (công thức 1) và trọng số (công thức 7, 8).

**Khắc phục.** Nhóm viết lại MicroRank theo đúng bài báo, kèm một kiểm thử tái hiện ví dụ trong bài, và chỉ thay định nghĩa request bất thường bằng định nghĩa ở mục 3.4.3: so với phân vị 99 của các request cùng dạng cây gọi, hoặc có một lời gọi bình thường luôn tới được bên được gọi mà lần này không tới.

**Giới hạn.** MicroRank chỉ xếp hạng thành phần có trace. Vì ngưỡng là phân vị 99 của giờ tham chiếu, ngay cả lúc hệ thống bình thường vẫn có khoảng 1% request bị coi là bất thường, nên công cụ hầu như luôn đưa ra một thứ hạng, kể cả khi không có lỗi. Ở sự cố của chương, `emailservice` đứng đầu dù không phải thành phần gây lỗi, còn `paymentservice` không có trong bảng.

### 3.7.6 Agent đi theo tín hiệu nổi bật nhất

**Vấn đề.** Nhóm phân tích 57 phiên điều tra trên bộ dữ liệu Bank, chạy cùng một mô hình. Phân tích này hỏi agent có tìm ra đúng sự cố hay không, nên 9 phiên chỉ sai vì nhãn lý do phân biệt hai loại lỗi mạng rất gần nhau được loại ra; một phiên được tính là giải đúng khi đúng mọi trường được hỏi. Trong 48 phiên còn lại, ở 23 phiên mà nguyên nhân là tín hiệu nổi bật nhất, tức đứng đầu một bảng xếp hạng của BARO, exclusive time hoặc MicroRank, agent giải đúng 21 phiên (91%); ở 25 phiên còn lại, agent chỉ giải đúng 7 phiên (28%). Trong 18 trên 20 phiên điều tra sai, nguyên nhân không phải tín hiệu nổi bật nhất. Agent không thiếu dữ kiện: có 6 phiên agent đã truy vấn đúng thành phần gây lỗi nhưng vẫn kết luận sang thành phần khác. Vấn đề nằm ở chỗ agent lấy luôn tín hiệu nổi bật nhất làm kết luận, thay vì kiểm xem đó có phải sự cố được hỏi hay không.

Thay đổi câu chữ đã thử không khắc phục được kiểu sai này. Khi cho `baro` ghi rõ "không tìm thấy điểm thay đổi" thay vì mặc nhiên lấy đầu khoảng thời gian làm mốc, kết quả chỉ thay đổi ở 2 trong 14 câu. Các nghiên cứu [20, 21] cũng cho thấy thêm lời dặn trong prompt chỉ giảm được một phần việc agent tin công cụ quá mức, còn kiểm chứng độc lập trong một lượt riêng cho hiệu quả rõ hơn.

**Khắc phục: agent phản biện** (mục 3.5.2). Nghiên cứu về khả năng tự sửa của LLM chỉ ra điều kiện để việc kiểm lại có ích: khi mô hình tự xem lại câu trả lời mà không có phản hồi từ bên ngoài, kết quả không tốt lên, có khi còn kém đi [29]; khi việc kiểm lại dựa trên công cụ bên ngoài, mô hình sửa được lỗi của mình [30]. Vì vậy, agent phản biện kiểm lại bằng chính dữ liệu, qua cùng bộ công cụ, chứ không chỉ đọc lại lập luận.

**Hiệu quả.** Các lần chạy thử dùng một mô hình GPT cho agent phản biện và Claude cho agent điều tra, và đều chạy với bộ công cụ trước khi có trường bên được gọi. Vì vậy, các kết quả này là động cơ để thiết kế bước phản biện, chưa phải bằng chứng về hiệu quả của phản biện với bộ công cụ hiện tại:
- **Trên 10 câu của bộ dữ liệu Bank đã xem trước:** phản biện làm 3 câu sai thành đúng, không câu đúng nào thành sai, và 7 câu không đổi kết quả. Agent phản biện bác bỏ 7/10 kết luận, trong đó có 2 kết luận vốn đúng; agent điều tra đã giữ lại hai kết luận này.
- **Trên 11 phiên của Online Boutique:** sau phản biện, 4 phiên sai thành đúng, 5 phiên đúng giữ nguyên, 1 phiên sai giữ nguyên, và 1 phiên đúng thành sai. Phiên đúng thành sai là câu đối chứng, khi hệ thống không có lỗi: trước phản biện, agent kết luận đúng là không có sự cố; sau phản biện, agent thêm vào hai sự cố ở các thời điểm lân cận, một trong hai sai thành phần. Cả 4 phiên được sửa đều có lỗi ở dịch vụ không có trace, trong đó có sự cố của chương. Ở một phiên khác, agent phản biện bác bỏ một kết luận đúng, nhưng agent điều tra giữ được kết luận đó.

Một ví dụ là phiên có lỗi trễ mạng ở `shippingservice`, cũng là một dịch vụ không có trace. Agent điều tra khoanh đúng triệu chứng qua log truy cập của `frontend`, đọc bằng `logs`: trung vị thời gian xử lý của `GET /cart` tăng khoảng 300 ms, của `/cart/checkout` tăng khoảng 630 ms, còn các trang sản phẩm không đổi. Nhưng nó kết luận là chưa xác định được thành phần gây ra. Agent phản biện tự kiểm lại bằng `logs` và tìm thêm ba bằng chứng:
- `POST /cart`, tức thao tác ghi vào giỏ hàng, vẫn chỉ mất 1–2 ms: không quan sát thấy độ chậm trên đường ghi giỏ hàng;
- log của `shippingservice` ghi thời điểm nhận và hoàn tất từng request: trong sự cố, trung vị thời gian xử lý là 34 micro giây, so với 42 micro giây lúc bình thường, nên chính `shippingservice` không chậm;
- log của `checkoutservice` cho thấy mỗi lần thanh toán có hai lần gọi `shippingservice`, để lấy báo giá và để tạo đơn gửi hàng, và sau mỗi lần có khoảng 300 ms chờ, so với 3–15 ms lúc bình thường.

Từ đó, agent phản biện bác bỏ kết luận và đề xuất: mỗi lời gọi tới `shippingservice` bị trễ thêm khoảng 300 ms, nằm ngoài phần xử lý của dịch vụ đó. Agent điều tra kiểm lại các bằng chứng này rồi sửa kết luận: bước thanh toán gọi `shippingservice` hai lần nên chậm thêm khoảng 650 ms. Việc `GET /cart` gọi `shippingservice` một lần, nên chậm thêm khoảng 300 ms, là một giả thuyết khớp với mức tăng đo được, chưa được kiểm độc lập.

**Vì sao phản biện là tùy chọn.** Từ các kết quả trên có ba lý do:
- **Lợi ích tập trung ở những chỗ agent điều tra không nhìn thấy,** chủ yếu là thành phần không có trace, chứ chưa rõ trên mọi loại lỗi.
- **Agent phản biện cũng sai.** Nó bác bỏ cả kết luận đúng, và ở câu đối chứng nó làm câu trả lời kém đi. Chất lượng cuối cùng phụ thuộc vào việc agent điều tra giữ được kết luận đúng.
- **Phản biện tốn thêm một phiên.** Chi phí mỗi câu ước tính tăng 1,5–2 lần. Theo [29], muốn đánh giá đúng một bước kiểm lại thì phải so với cách làm không có bước đó ở cùng mức chi phí.

Hiệu quả của phản biện vì vậy được đánh giá ở chương 4, trên những câu chưa được dùng vào việc chọn thiết kế, so có và không có phản biện với cùng một mô hình, và đếm đủ bốn trường hợp: sai thành đúng, đúng thành sai, đúng giữ nguyên, sai giữ nguyên.

### 3.7.7 Luồng cố định và nhận định viết sẵn

**Vấn đề.** Ban đầu, code điều khiển việc điều tra theo một chuỗi bước cố định: tóm tắt triệu chứng, chạy BARO và MicroRank, lập danh sách ứng viên, thu thập bằng chứng; LLM chỉ chọn đáp án trong danh sách đó. Đếm lại các câu sai thì thấy khoảng 44% số lỗi đã thiếu thành phần đúng, thiếu bằng chứng khớp hoặc lệch thời gian ngay trong dữ liệu đưa cho LLM. Các nhận định viết sẵn đưa vào prompt cũng gây ra thiên lệch neo (anchoring), tức agent ưu tiên một cách giải thích có sẵn dù dữ liệu hiện tại chưa xác nhận:
- Câu dặn "tìm thành phần thay đổi đầu tiên" khiến agent chọn bất thường sớm nhất, kể cả bất thường có từ trước sự cố.
- Hồ sơ hệ thống viết sẵn chứa những nhận định như "Tomcat02 lúc nào cũng thu gom bộ nhớ nặng", và agent áp chúng như luật, kể cả khi đó là một sự cố đang diễn ra.

**Khắc phục.** Agent tự chọn công cụ, thứ tự gọi và khoảng thời gian; quy trình SRE chỉ là hướng dẫn (mục 3.5.1). Lời nhắc chỉ chứa quy trình điều tra chung, không chứa quy tắc kết luận hay nhận định viết sẵn về một hệ thống hoặc một thành phần cụ thể. Nghiên cứu [22] cũng cho thấy agent bị ép theo chuỗi bước cố định đạt kết quả thấp hơn agent được tự do điều tra.

### 3.7.8 Chất lượng suy luận phụ thuộc vào mô hình

**Vấn đề.** Với cùng bộ công cụ, các mô hình 4–7 tỉ tham số chạy cục bộ (qwen2.5-7B, qwen3-4B) kém ở nhiều mặt cùng lúc:
- thiếu kiến thức về JVM, TCP và Linux;
- đọc bảng số kém, chỉ lấy con số lớn nhất;
- quên thông tin trong ngữ cảnh dài, ví dụ đề bài ghi năm 2021 nhưng mô hình nộp năm 2024 hoặc 2025;
- lặp lại cùng một chuỗi lời gọi công cụ ở mọi câu đã thử;
- sai định dạng câu trả lời.

Chuyển những phần việc này sang code, như luồng cố định ở mục 3.7.7, lại làm mất bằng chứng.

**Khắc phục.** Phương pháp dùng mô hình lớn cho phần suy luận: các thử nghiệm của nhóm dùng Claude Sonnet 5 và Sonnet 5.5 cho agent điều tra, và cấu hình cụ thể được nêu ở chương 4. Phần tính toán được giao cho công cụ. Để biết nên sửa công cụ hay không, nhóm tách lỗi do mô hình khỏi lỗi do công cụ: cùng 12 câu của bộ dữ liệu Bank được chạy trên bốn mô hình (Claude Sonnet 5, Sonnet 5.5, gpt-6.1-terra và gpt-5.6-terra), mỗi mô hình một lần.
- **Ở những câu mà mọi mô hình đều sai,** nhóm kiểm lại dữ liệu để tìm bằng chứng còn thiếu. Kết quả là điểm mù của thành phần không có trace (mục 3.7.3), và đây là căn cứ để bổ sung `red` và trường bên được gọi.
- **Ở những câu mà các mô hình cho kết quả khác nhau,** có ít nhất một mô hình trả lời đúng với cùng dữ liệu và công cụ; nhóm chưa kiểm chuỗi bằng chứng trong các lời giải đúng đó, nên đây là những câu cần phân tích tiếp. Sonnet 5.5 giải đúng cả bốn câu bank-059, bank-078, bank-129 và bank-130; gpt-6.1-terra giải đúng ba câu sau; Sonnet 5 sai cả bốn. Trên những câu đã thử, kiểu đi theo tín hiệu nổi bật nhất (mục 3.7.6) xuất hiện ở Sonnet 5 nhiều hơn ở các mô hình mới hơn.

Vì mỗi mô hình mới chạy một lần, kết quả này chỉ dùng để chọn ra những câu cần kiểm tra, không đủ để kết luận chung về các mô hình. Phương pháp chỉ sửa công cụ khi đã chỉ ra được bằng chứng mà công cụ không thấy, và không thêm mẹo vào lời nhắc để bù cho một mô hình cụ thể. Hệ quả là mọi phép so sánh giữa các cách làm phải dùng cùng một mô hình; nếu không, chênh lệch đo được là chênh lệch giữa các mô hình chứ không phải giữa các cách làm.

### 3.7.9 Chi phí token tăng nhanh theo số lần gọi công cụ

**Vấn đề.** Sau mỗi lần gọi công cụ, mô hình phải đọc lại toàn bộ ngữ cảnh: lời nhắc và mọi kết quả công cụ trước đó. Vì vậy, chi phí tăng nhanh hơn số lần gọi. Với cùng câu bank-001 và cùng một mô hình, một phiên 55 lần gọi phải đọc lại 1,95 triệu token ngữ cảnh và tốn 1,34 USD, trong khi một phiên 22 lần gọi chỉ đọc lại 0,58 triệu token và tốn 0,34 USD.

**Khắc phục.** Phương pháp bổ sung bốn lệnh bao ngoài bộ công cụ. Các lệnh này không phải công cụ phân tích và không nằm trong chín công cụ ở mục 3.4:
- **`batch`** chạy nhiều công cụ, tối đa 20, trong một lượt gọi, và trả về kết quả của từng công cụ nối tiếp nhau.
- **`filter`, `head`, `tail`** cắt kết quả của một công cụ theo dòng: giữ các dòng chứa một chuỗi, hoặc giữ một số dòng đầu hay cuối.

**Hiệu quả.** Ở câu bank-001, với cùng mô hình, phiên có `batch` được so với phiên ngay trước đó không có `batch`:
- số lượt mô hình trả lời giảm từ khoảng 25 xuống 13, với 39 lần chạy công cụ;
- không còn lần gọi lỗi nào;
- chi phí giảm từ 0,66 USD xuống 0,51 USD, tức 23%.

Chi phí không giảm theo đúng tỉ lệ số lượt, vì kết quả gộp của nhiều công cụ khá dài. Đây là chênh lệch quan sát được giữa hai phiên; kết luận của cả hai phiên đều sai như nhau.

## 3.8 Đối chiếu yêu cầu với thiết kế

<!-- TODO: viết sau. -->

---

# CHƯƠNG 4: KIỂM NGHIỆM THỰC TẾ

<!-- TODO: hoàn thiện ở bước sau. -->

---

# TÀI LIỆU THAM KHẢO

[1] J. Xu, Q. Zhang, Z. Zhong, S. He, C. Zhang, Q. Lin, D. Pei, P. He, D. Zhang, and Q. Zhang, "OpenRCA: Can large language models locate the root cause of software failures?," in *Proc. Int. Conf. Learning Representations (ICLR)*, 2025.

[2] Y. Chen, H. Xie, M. Ma, Y. Kang, X. Gao, L. Shi, Y. Cao, X. Gao, H. Fan, M. Wen, J. Zeng, S. Ghosh, X. Zhang, C. Zhang, Q. Lin, S. Rajmohan, D. Zhang, and T. Xu, "Automatic root cause analysis via large language models for cloud incidents," in *Proc. 19th European Conf. Computer Systems (EuroSys)*, 2024, pp. 674–688.

[3] Meta Engineering, "Leveraging AI for efficient incident response," *Engineering at Meta*, Jun. 2024. [Online]. Available: https://engineering.fb.com/2024/06/24/data-infrastructure/leveraging-ai-for-efficient-incident-response/

[4] Prometheus Authors, "Prometheus: Monitoring system and time series database." [Online]. Available: https://prometheus.io

[5] Grafana Labs, "Grafana: The open observability platform." [Online]. Available: https://grafana.com

[6] Elastic, "The Elastic Stack (Elasticsearch, Logstash, Kibana)." [Online]. Available: https://www.elastic.co/elastic-stack

[7] Grafana Labs, "Grafana Loki: Log aggregation system." [Online]. Available: https://grafana.com/oss/loki/

[8] B. Beyer, C. Jones, J. Petoff, and N. R. Murphy, Eds., *Site Reliability Engineering: How Google Runs Production Systems*. O'Reilly Media, 2016, ch. "Effective Troubleshooting."

[9] T. Wilkie, "The RED method: How to instrument your services," Grafana Labs, 2018. [Online]. Available: https://grafana.com/blog/2018/08/02/the-red-method-how-to-instrument-your-services/

[10] B. Gregg, "The USE method." [Online]. Available: https://www.brendangregg.com/usemethod.html

[11] L. Pham, H. Ha, and H. Zhang, "BARO: Robust root cause analysis for microservices via multivariate Bayesian online change point detection," in *Proc. ACM Int. Conf. Foundations of Software Engineering (FSE)*, 2024.

[12] R. P. Adams and D. J. C. MacKay, "Bayesian online changepoint detection," arXiv:0710.3742, 2007.

[13] Z. Li et al., "Practical root cause localization for microservice systems via trace analysis," in *Proc. IEEE/ACM Int. Symp. Quality of Service (IWQoS)*, 2021.

[14] G. Yu et al., "MicroRank: End-to-end latency issue localization with extended spectrum analysis in microservice environments," in *Proc. The Web Conference (WWW)*, 2021.

[15] Z. Zhang et al., "CRISP: Critical path analysis of large-scale microservice architectures," in *Proc. USENIX Annual Technical Conference (ATC)*, 2022.

[16] L. Pham et al., "RCAEval: A benchmark for root cause analysis of microservice systems with telemetry data," arXiv:2412.17015, 2024.

[17] S. Yao et al., "ReAct: Synergizing reasoning and acting in language models," in *Proc. Int. Conf. Learning Representations (ICLR)*, 2023.

[18] Y. Chen et al., "AIOpsLab: A holistic framework to evaluate AI agents for enabling autonomous clouds," arXiv:2501.06706, 2025.

[19] "SREGym," arXiv:2605.07161.

[20] "Agents' overreliance on unreliable tools," arXiv:2609.05587.

[21] "Trusting the tool," arXiv:2610.32876.

[22] "Free to look, free to reason," arXiv:2610.35767.

[23] Google Cloud Platform, "Online Boutique (microservices-demo)." [Online]. Available: https://github.com/GoogleCloudPlatform/microservices-demo

[24] OpenTelemetry, "OpenTelemetry Demo." [Online]. Available: https://opentelemetry.io/docs/demo/

[25] L. Pham, H. Ha, X. Zhang, and H. Zhang, "TORAI: Multi-source root cause analysis for blind spots in microservice service call graph," *Proc. ACM on Software Engineering*, vol. 3, no. FSE, 2026. arXiv:2604.13522.

[26] H. Wang, Z. Wu, H. Jiang, Y. Huang, J. Wang, S. Kopru, and T. Xie, "Groot: An event-graph-based approach for root cause analysis in industrial settings," in *Proc. 36th IEEE/ACM Int. Conf. Automated Software Engineering (ASE)*, 2021, pp. 419–429.

[27] OpenTelemetry, "OpenTelemetry Collector." [Online]. Available: https://opentelemetry.io/docs/collector/

[28] Anthropic, "Model Context Protocol." [Online]. Available: https://modelcontextprotocol.io

[29] J. Huang, X. Chen, S. Mishra, H. S. Zheng, A. W. Yu, X. Song, and D. Zhou, "Large language models cannot self-correct reasoning yet," in *Proc. Int. Conf. Learning Representations (ICLR)*, 2024.

[30] Z. Gou, Z. Shao, Y. Gong, Y. Shen, Y. Yang, N. Duan, and W. Chen, "CRITIC: Large language models can self-correct with tool-interactive critiquing," in *Proc. Int. Conf. Learning Representations (ICLR)*, 2024.

[31] OpenTelemetry, "Semantic conventions: Peer attributes." [Online]. Available: https://opentelemetry.io/docs/specs/semconv/registry/attributes/peer/

[32] Splunk, "Inferred services in Splunk APM." [Online]. Available: https://docs.splunk.com/Observability/apm/apm-spans-traces/inferred-services.html

[33] T. Kim, W. Park, H. Yun, and K. Lee, "Why do AI agents systematically fail at cloud root cause analysis?," arXiv:2602.09937, 2026.

[34] A. Fang et al., "OpenRCA 2.0: From outcome labels to causal process supervision," arXiv:2606.27154, 2026.

[35] Weaveworks, "Sock Shop: A microservice demo application." [Online]. Available: https://github.com/microservices-demo/microservices-demo
