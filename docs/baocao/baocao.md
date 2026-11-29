# RCA Agent: Xác định nguyên nhân gốc sự cố trong hệ thống microservice từ dữ liệu giám sát

Nguyễn Ngọc Phát, Trần Văn Minh, Dương Đình Minh
Khoa Công nghệ Thông tin, Trường Đại học Công nghệ, ĐHQGHN
Hà Nội, Việt Nam

## TÓM TẮT

Khi một hệ thống microservice gặp sự cố, người vận hành cần xác định thành phần gây lỗi, thời điểm lỗi bắt đầu và nguyên nhân từ một khối lượng lớn metric, trace và log. Việc này khó vì dữ liệu chứa nhiều nhiễu, triệu chứng lan truyền ra xa thành phần gây lỗi, và chính thành phần đó có thể không ghi trace.

Nhóm xây dựng một trợ lý điều tra sự cố gồm hai phần. Bộ công cụ phân tích tính toán và tóm tắt dữ liệu, so sánh với trạng thái bình thường của hệ thống nhưng không kết luận nguyên nhân. Agent dùng mô hình ngôn ngữ lớn tự điều tra theo phương pháp chẩn đoán sự cố của kỹ sư SRE; khi được bật, một agent phản biện kiểm tra lại kết luận dựa trên dữ liệu. Kết quả điều tra được dùng làm đầu vào cho chế độ khắc phục trên hệ thống đang chạy.

Trợ lý xử lý được khối lượng dữ liệu vượt xa ngữ cảnh của mô hình, truy được nguyên nhân qua triệu chứng lan truyền và giảm phụ thuộc vào tín hiệu nổi bật nhất. Các loại lỗi có triệu chứng gần nhau và các thành phần không có trace ở đầu hoặc ở giữa đường đi của yêu cầu vẫn khó nhận diện.

**Từ khóa:** RCA, microservice, LLM, agent, AIOps

---

# CHƯƠNG 1: GIỚI THIỆU ĐỀ TÀI

## 1.1 Bối cảnh và vấn đề

Các hệ thống phần mềm hiện nay thường được xây dựng từ nhiều dịch vụ gọi lẫn nhau. Khi xảy ra sự cố, người vận hành thường ưu tiên khôi phục dịch vụ, nhưng vẫn cần xác định nguyên nhân gốc từ dữ liệu giám sát để xử lý triệt để và ngăn sự cố lặp lại. Dữ liệu giám sát gồm ba loại chính: *metric* (các chuỗi số đo theo thời gian, như mức sử dụng CPU, bộ nhớ, đĩa, mạng), *trace* (đường đi của từng yêu cầu qua các dịch vụ, gồm nhiều *span*, mỗi span ghi lại một bước xử lý tại một dịch vụ) và *log* (các dòng nhật ký do dịch vụ ghi ra). Từ những dữ liệu này, người vận hành cần trả lời ba câu hỏi:

- **Thành phần nào** gây ra lỗi?
- Lỗi **bắt đầu từ thời điểm nào**?
- **Vì sao** lỗi xảy ra?

Bài toán này khó vì ba lý do:

- **Khối lượng dữ liệu rất lớn.** Mỗi khi người dùng đặt hàng trên một trang thương mại điện tử, yêu cầu có thể đi qua hàng chục dịch vụ. Mỗi dịch vụ ghi lại một span và một số dòng log, trong khi metric của từng dịch vụ được đo liên tục, cách nhau vài giây. Với hàng nghìn người dùng mỗi phút, chỉ sau một ngày đã có hàng triệu span, dòng log và giá trị metric.
- **Triệu chứng lan truyền ra xa thành phần gây lỗi.** Dịch vụ gọi tới một dịch vụ đang gặp lỗi cũng phản hồi chậm vì phải chờ. Trong khi đó, chính thành phần gặp lỗi có thể không ghi trace, ví dụ một máy chủ web, một cơ sở dữ liệu hoặc một bộ nhớ đệm.
- **Dữ liệu chứa nhiễu ngay cả khi hệ thống hoạt động bình thường.** Mức sử dụng CPU đôi khi tăng đột ngột, đĩa có những đợt đọc ghi ngắn, còn một số chỉ số gần như không đổi, nên chỉ một thay đổi rất nhỏ cũng có thể bị coi là bất thường. Không phải mọi biến động bất thường đều là lỗi.

Do đó, khi sự cố xảy ra, nhiều thành phần đồng thời có dấu hiệu bất thường: một số là hệ quả lan truyền từ nguyên nhân gốc, một số là nhiễu đã tồn tại từ trước và không liên quan. Bài toán đặt ra là phân biệt nguyên nhân gốc với các hệ quả và nhiễu đó, đồng thời đưa ra bằng chứng cụ thể để người vận hành có đủ cơ sở quyết định cách xử lý.

## 1.2 Dữ liệu sử dụng

Đề tài sử dụng hai nguồn dữ liệu:

- **Bộ dữ liệu OpenRCA**, công bố tại hội nghị ICLR 2025, gồm các câu hỏi về những sự cố đã được ghi lại trên ba hệ thống Telecom, Bank và Market. Mỗi câu hỏi đi kèm metric, trace và log của khoảng thời gian xảy ra sự cố, cùng một đáp án. Nhóm sử dụng chủ yếu dữ liệu của hệ thống Bank.
- **Ba hệ thống mã nguồn mở theo kiến trúc microservice do nhóm tự vận hành:** Online Boutique, Sock Shop và OpenTelemetry Demo. Nhóm chủ động tạo lỗi trên các hệ thống này trong khi chúng đang hoạt động.

Dữ liệu của OpenRCA đã được ghi lại từ trước, nên agent chỉ đọc được dữ liệu, không thể kiểm tra giả thuyết trên hệ thống thật và không thể thao tác để khắc phục lỗi. Các hệ thống tự vận hành là môi trường thật để agent làm việc: agent điều tra sự cố trên hệ thống đang chạy hoặc khắc phục lỗi, còn nhóm biết chính xác lỗi nào đã được tạo, tại thành phần nào và vào thời điểm nào.

## 1.3 Khó khăn hiện tại

Các LLM hiện nay có đủ kiến thức để suy luận về một sự cố, nhưng việc xác định nguyên nhân gốc vẫn gặp ba trở ngại.

### 1.3.1 Dữ liệu có khối lượng lớn và chứa nhiều nhiễu

Khối lượng dữ liệu giám sát vượt xa giới hạn ngữ cảnh của mô hình, và ngay cả khi hệ thống hoạt động bình thường, dữ liệu vẫn chứa nhiều biến động bất thường. Riêng phần trace của một câu hỏi trên Bank, ứng với khoảng 14:30–15:00 ngày 4/3/2021, đã có 589.067 span. Khi biểu diễn dưới dạng văn bản, lượng dữ liệu này ước tính tương đương 26,7 triệu token, gấp khoảng 27 lần cửa sổ ngữ cảnh 1 triệu token của Claude Sonnet 5 và Sonnet 5.5, hai mô hình mà nhóm dùng cho agent điều tra. Việc lọc dữ liệu theo mức độ bất thường cũng không giải quyết được vấn đề. Khi chấm điểm bằng BARO, một phương pháp thống kê được giới thiệu ở chương 2, mỗi khoảng thời gian không có lỗi của Bank vẫn có từ 130 đến 330 chuỗi metric đạt điểm từ 3 trở lên, tức đạt ngưỡng được coi là đáng chú ý (mục 3.3.2). Vì vậy, dữ liệu cần được tóm tắt bằng công cụ, và việc lựa chọn phần dữ liệu cần phân tích phải được thực hiện trong quá trình điều tra, dựa trên những gì đã quan sát được.

### 1.3.2 Triệu chứng lan truyền và thành phần không có trace

Khi thời gian phản hồi của một thành phần tăng, các thành phần gọi tới nó cũng phản hồi chậm vì phải chờ, nên triệu chứng xuất hiện tại nhiều vị trí trong hệ thống. Nếu thành phần gây lỗi không tự ghi span, thành phần đó không có thao tác nào trong trace, và thành phần gọi tới nó dễ bị xác định nhầm là nguyên nhân. Trong thực tế, các hệ thống hiếm khi được gắn đầy đủ thư viện ghi trace: trên Online Boutique, 6 trong 11 thành phần không ghi span; trên Bank, các máy chủ web Apache, cơ sở dữ liệu MySQL và bộ nhớ đệm Redis cũng không ghi span. Một sự cố trên Online Boutique minh họa rõ vấn đề này. Khi mạng tới `paymentservice` bị mất gói tin, yêu cầu đặt hàng bị chậm, nhưng trong trace chỉ có span của `checkoutservice` và `frontend` tăng thời lượng, vì `paymentservice` không ghi span. Vì vậy, agent dễ kết luận nhầm nguyên nhân nằm ở `checkoutservice` (mục 3.3.4).

### 1.3.3 Sai sót trong việc lựa chọn và diễn giải bằng chứng

Do không thể đọc toàn bộ dữ liệu, agent phải tự lựa chọn phần dữ liệu cần phân tích, và đây là bước dễ dẫn đến kết luận sai nhất. Khi được cung cấp công cụ phân tích, agent có xu hướng chọn ngay tín hiệu nổi bật nhất, tức tín hiệu đứng đầu bảng xếp hạng của một công cụ, làm kết luận, mà không kiểm chứng tín hiệu đó có thực sự là nguyên nhân của sự cố đang điều tra hay không. Trong 48 phiên điều tra trên Bank dùng cùng một mô hình, agent trả lời đúng 21 trên 23 phiên có nguyên nhân là tín hiệu nổi bật nhất, nhưng chỉ đúng 7 trên 25 phiên còn lại (mục 3.4.2).

## 1.4 Mục tiêu

Tóm lại, việc xác định nguyên nhân gốc vẫn khó vì dữ liệu có khối lượng lớn và chứa nhiều nhiễu, vì triệu chứng lan truyền ra xa thành phần gây lỗi trong khi thành phần đó có thể không ghi span, và vì agent dễ lựa chọn hoặc diễn giải sai bằng chứng. Do đó, vấn đề cốt lõi không chỉ nằm ở việc thiếu một mô hình mạnh hơn, mà ở việc *giúp agent tập trung vào đúng phần dữ liệu cần phân tích và kiểm tra lại kết luận của mình*.

Đề tài đặt ra các mục tiêu sau:

- Xây dựng một bộ công cụ phân tích để tính toán và tóm tắt dữ liệu thay cho LLM, có khả năng quan sát cả các thành phần không ghi span. Các công cụ so sánh dữ liệu với trạng thái bình thường của hệ thống nhưng không kết luận nguyên nhân, và áp dụng được cho mọi hệ thống có dữ liệu cùng định dạng.
- Dùng phương pháp chẩn đoán sự cố của kỹ sư SRE làm hướng dẫn để agent tự điều tra, không dùng chương trình để ràng buộc thứ tự gọi công cụ.
- Bổ sung một bước phản biện tùy chọn trong chế độ điều tra: một agent thứ hai, chạy trong phiên riêng, kiểm tra lại kết luận dựa trên chính dữ liệu trước khi agent điều tra đưa ra câu trả lời cuối cùng.
- Cho agent làm việc trực tiếp trên các hệ thống thử nghiệm đang chạy: điều tra các lỗi do nhóm tạo ra, rồi dựa trên kết quả điều tra để thao tác loại bỏ nguyên nhân. Độ chính xác của agent được đánh giá chủ yếu trên bộ dữ liệu OpenRCA.

---

# CHƯƠNG 2: CÁC PHƯƠNG PHÁP HIỆN CÓ

## 2.1 Quy trình xử lý sự cố

Trong thực tế, quá trình xử lý sự cố thường gồm năm bước: (1) phát hiện sự cố, thường thông qua cảnh báo; (2) khoanh vùng phần hệ thống bị ảnh hưởng; (3) xác định nguyên nhân gốc; (4) khắc phục; và (5) rút kinh nghiệm sau sự cố. Các cách tiếp cận hiện nay khác nhau chủ yếu ở bước thứ ba. Các mục 2.2 đến 2.4 trình bày ba cách tiếp cận chính cho bước này: điều tra thủ công, các phương pháp thống kê trên dữ liệu giám sát và các phương pháp dùng LLM. Mục 2.5 nêu những khoảng trống mà các cách tiếp cận này còn để lại, cũng là những vấn đề mà thiết kế của nhóm hướng tới.

## 2.2 Điều tra thủ công

Khi một chỉ số vượt ngưỡng, hệ thống giám sát gửi cảnh báo; Prometheus và Grafana thường được dùng để giám sát metric, còn ELK hoặc Loki được dùng cho log. Sau đó, kỹ sư trực theo dõi các biểu đồ giám sát, đọc log và trace để tìm ra nguyên nhân. Sách Site Reliability Engineering của Google mô tả quá trình này như một vòng lặp gồm các bước *Triage* (đánh giá mức độ nghiêm trọng của sự cố), *Examine* (xem xét dữ liệu), *Diagnose* (đưa ra giả thuyết), *Test* (kiểm tra giả thuyết) và *Treat* (khắc phục). Hai phương pháp thường dùng ở bước Examine là:

- **RED**: với mỗi dịch vụ trên đường đi của yêu cầu, xem xét lưu lượng yêu cầu (Rate), số lỗi (Errors) và thời gian xử lý (Duration).
- **USE**: với mỗi tài nguyên (CPU, bộ nhớ, đĩa, mạng) của mỗi thành phần, xem xét mức sử dụng (Utilisation), mức bão hòa (Saturation) và lỗi (Errors).

Cách làm này kiểm tra giả thuyết trước khi kết luận, nhưng phụ thuộc nhiều vào kinh nghiệm của kỹ sư trực, và kỹ sư không thể tự xem xét toàn bộ khối lượng dữ liệu rất lớn.

## 2.3 Các phương pháp thống kê trên dữ liệu giám sát

Nhóm phương pháp này tự động xếp hạng các thành phần hoặc các chỉ số theo khả năng là nguyên nhân, không dùng LLM, và thường được phân loại theo nguồn dữ liệu.

**Trên metric.** Cách đơn giản nhất là z-score: đo độ lệch của mỗi giá trị so với trung bình của một giai đoạn tham chiếu, tính theo số lần độ lệch chuẩn. BARO dùng BOCPD, một thuật toán phát hiện điểm thay đổi trực tuyến theo phương pháp Bayes, để tìm thời điểm hệ thống chuyển trạng thái trên các chuỗi thời gian phản hồi và tỉ lệ lỗi. Sau đó, BARO chấm điểm mỗi giá trị $x$ của một chuỗi metric bằng $|x - \tilde{x}| / \mathrm{IQR}$, trong đó $\tilde{x}$ là trung vị và IQR là khoảng tứ phân vị (hiệu giữa phân vị 75 và phân vị 25) của giai đoạn trước thời điểm đó, rồi xếp hạng các chuỗi theo điểm cao nhất.

**Trên trace.** TraceRCA đánh dấu các trace bất thường, rồi tìm thành phần xuất hiện nhiều trong trace bất thường nhưng ít trong trace bình thường. MicroRank chạy thuật toán PageRank cá nhân hóa trên đồ thị nối các thao tác với nhau theo quan hệ gọi và với các trace chứa chúng, riêng cho nhóm trace bất thường và nhóm trace bình thường, rồi kết hợp hai kết quả bằng một công thức phân tích phổ để xếp hạng. Các phương pháp phân tích đường găng như CRISP tính phần thời gian mà mỗi span thực sự dùng để tự xử lý, gọi là exclusive time, để một dịch vụ chỉ đang chờ dịch vụ phía sau không bị tính là chậm.

**Kết hợp nhiều nguồn.** TORAI dùng dữ liệu giám sát từ nhiều nguồn và không cần đồ thị gọi, nên có thể tìm nguyên nhân ở cả những dịch vụ không có trace, vốn không xuất hiện trong đồ thị gọi được dựng từ trace.

Các phương pháp này thường được đánh giá trên các bộ dữ liệu đánh giá như RCAEval, trong đó thời điểm tạo lỗi được cung cấp sẵn. Chúng chạy nhanh trên toàn bộ dữ liệu và cho kết quả có thể tái lập.

## 2.4 Các phương pháp dùng mô hình ngôn ngữ lớn

Gần đây, nhiều tổ chức bắt đầu dùng LLM để hỗ trợ xác định nguyên nhân gốc. Một số công ty lớn đã công bố hệ thống nội bộ theo hướng này, ví dụ RCACopilot của Microsoft và hệ thống hỗ trợ điều tra sự cố của Meta. Về phía nghiên cứu, OpenRCA thử nghiệm cả cách cung cấp trực tiếp dữ liệu đã lọc cho LLM lẫn cách để một agent dùng LLM tự viết chương trình truy vấn dữ liệu. Cách tổ chức agent phổ biến là vòng lặp ReAct, trong đó mô hình luân phiên giữa suy luận và gọi công cụ. Các nền tảng đánh giá mới hơn như AIOpsLab và SREGym chạy agent trên hệ thống thật, cho phép agent chạy lệnh để kiểm tra và khắc phục lỗi, rồi đánh giá việc khắc phục dựa trên việc hệ thống có hồi phục hay không. Các nghiên cứu năm 2026 xem xét cả quá trình điều tra chứ không chỉ đáp án cuối cùng: Kim và cộng sự phân loại các kiểu sai trong 1.675 lần chạy agent của năm mô hình trên OpenRCA, còn OpenRCA 2.0 bổ sung cho mỗi câu hỏi thông tin về đường lan truyền từ nguyên nhân tới triệu chứng, để chấm điểm cả chuỗi lập luận của agent.

LLM có khả năng suy luận và giải thích bằng ngôn ngữ tự nhiên, đồng thời có sẵn kiến thức chung về hệ thống phần mềm. Tuy nhiên, LLM không thể nạp toàn bộ dữ liệu giám sát vào ngữ cảnh, và khó tự so sánh hoặc thống kê chính xác trên dữ liệu chủ yếu gồm số liệu và mã định danh.

## 2.5 Các khoảng trống và hướng xử lý của nhóm

Các cách tiếp cận trên còn để lại bốn khoảng trống. Bảng 2.1 tóm tắt hướng xử lý của nhóm cho từng khoảng trống.

**Giả định đã biết thời điểm lỗi.** Nhiều phương pháp thống kê được đánh giá khi thời điểm tạo lỗi đã được cung cấp sẵn: trong thí nghiệm của bài báo BARO, dữ liệu được cắt sẵn quanh thời điểm tạo lỗi, còn trong RCAEval, thời điểm này được truyền vào từ bên ngoài. Trong thực tế, cũng như trong OpenRCA, thời điểm lỗi là một trong các thông tin cần xác định. Khi chưa biết trước thời điểm lỗi, điểm thay đổi mà BOCPD tìm được trên các chuỗi thời gian phản hồi và tỉ lệ lỗi thường không trùng với thời điểm lỗi (mục 3.3.2).

**Phụ thuộc vào dữ liệu trace.** Các phương pháp xếp hạng theo thao tác trong trace, như TraceRCA và MicroRank, chỉ xếp hạng được các thành phần có span; thành phần không tự ghi span chỉ xuất hiện gián tiếp, trong span của thành phần gọi tới nó. Thời lượng span của thành phần gọi lại bao gồm cả thời gian chờ thành phần được gọi, nên triệu chứng lan ngược theo đường gọi tới mọi thành phần phía trước. Các phương pháp phân tích đường găng như CRISP tách được phần thời gian tự xử lý, nhưng cũng cần thành phần được gọi có ghi span. TORAI không cần đồ thị gọi nhưng phải phân cụm các thành phần; trên Bank, 14 máy là quá ít để phân cụm ổn định.

**Bảng xếp hạng chưa phải là kết luận.** Kết quả của các phương pháp thống kê là một bảng xếp hạng các biến động bất thường; bảng này thường không cho biết vì sao lỗi xảy ra và diễn biến nào dẫn tới triệu chứng. Trong khi đó, khi được cung cấp công cụ, agent dùng LLM thường chọn ngay kết quả đứng đầu bảng xếp hạng làm kết luận, kể cả khi kết quả đó sai (mục 1.3.3). Việc ràng buộc agent theo một chuỗi bước cố định cũng không giải quyết được vấn đề, vì các bước cố định thường bỏ sót bằng chứng có tính quyết định (mục 3.4.1).

**Thiếu bước kiểm chứng kết luận.** Kỹ sư kiểm tra lại giả thuyết trước khi kết luận, nhưng agent hiếm khi làm như vậy. Chỉnh cách diễn đạt kết quả của công cụ không khắc phục được điều này (mục 3.4.2), còn nếu chỉ đọc lại lập luận mà không đối chiếu với dữ liệu, agent khó phát hiện những bước suy luận không khớp với dữ liệu. Ngoài ra, một đáp án đúng chưa chắc đi kèm một chuỗi lập luận đúng, nên kết luận cần kèm bằng chứng để người vận hành tự kiểm chứng.

**Bảng 2.1.** Các khoảng trống và hướng xử lý của nhóm

| Khoảng trống | Hướng xử lý của nhóm | Mục |
|---|---|---|
| Giả định đã biết thời điểm lỗi | Chỉ dùng BARO để đề xuất; thời điểm được kiểm tra trên các chuỗi của thành phần bị nghi ngờ bằng `onset` | 3.3.2 |
| Phụ thuộc vào dữ liệu trace | `exclusive` phân biệt thành phần tự xử lý chậm với thành phần chỉ chậm do chờ; trường `call_target` cùng hai công cụ `red` và `logs` giúp quan sát thành phần không ghi span | 3.3.3, 3.3.4 |
| Bảng xếp hạng chưa phải là kết luận | Công cụ không đưa ra kết luận; agent tự điều tra theo quy trình SRE, không theo chuỗi bước cố định | 3.3.1, 3.4.1 |
| Thiếu bước kiểm chứng kết luận | Agent phản biện kiểm tra lại kết luận bằng cùng bộ công cụ, trong một phiên riêng | 3.4.2 |

---

# CHƯƠNG 3: PHƯƠNG PHÁP CỦA NHÓM

Chương này trình bày trợ lý điều tra sự cố mà nhóm xây dựng để giải quyết các khoảng trống nêu ở mục 2.5. Mục 3.1 nêu đầu vào, đầu ra của trợ lý và cách các lớp của trợ lý phối hợp với nhau. Mục 3.2 mô tả dữ liệu mà các công cụ sử dụng. Mục 3.3 trình bày bộ công cụ; mỗi công cụ được mô tả theo mục đích, cách hoạt động, ưu điểm, ví dụ và nhược điểm. Mục 3.4 trình bày agent điều tra, agent phản biện, việc khắc phục sự cố dựa trên kết quả điều tra, cách lựa chọn mô hình và cách giảm chi phí token. Mục 3.5 minh họa cách các công cụ phối hợp trong một phiên điều tra.

Các ví dụ trong chương được lấy từ cùng một sự cố do nhóm tạo ra trên hệ thống Online Boutique đang chạy, sau đây gọi là sự cố minh họa: từ 04:16 đến 04:24 ngày 27/11/2026, mạng tới `paymentservice` bị mất gói tin. Vì `paymentservice` không ghi span, sự cố này cho thấy cả những gì các công cụ quan sát được lẫn những gì chúng không quan sát được ở một thành phần không có trace.

Các số liệu trên hệ thống Bank dùng các tập câu hỏi sau: toàn bộ 136 câu hỏi (154 lỗi, vì một câu hỏi có thể có nhiều lỗi); tập phát triển gồm 40 câu hỏi (44 lỗi), được nhóm sử dụng trong quá trình xây dựng công cụ; và tập kiểm tra gồm 96 câu hỏi còn lại (110 lỗi). Tập kiểm tra không được dùng để điều chỉnh công cụ hoặc lời nhắc theo từng câu hỏi, nhưng một số kết quả trên tập này đã được dùng để so sánh các phương án ở mục 3.3. Vì vậy, đánh giá độc lập ở chương 4 cần dùng các câu hỏi chưa được dùng làm căn cứ cho bất kỳ quyết định thiết kế nào trong chương này. Các thử nghiệm trong chương nhằm lựa chọn thiết kế, nên chương chỉ trình bày những kết quả cần cho từng quyết định.

## 3.1 Yêu cầu và kiến trúc tổng thể

### 3.1.1 Đầu vào, đầu ra và phạm vi

Người sử dụng trợ lý là người vận hành (kỹ sư trực). Trợ lý đọc dữ liệu giám sát mà hệ thống cần vận hành gửi về bộ thu thập OpenTelemetry, và dùng một LLM bên ngoài để suy luận. Trợ lý có hai chế độ làm việc, ứng với hai ca sử dụng UC1 và UC2 trong Hình 3.1; ca sử dụng UC3 là việc đưa một hệ thống mới vào sử dụng.

```mermaid
flowchart LR
  NV["Người vận hành"]
  subgraph TL["Trợ lý điều tra sự cố"]
    UC1(["UC1 Điều tra một sự cố"])
    UC2(["UC2 Khắc phục một sự cố đang diễn ra"])
    UC3(["UC3 Đưa một hệ thống mới vào sử dụng"])
  end
  HT["Hệ thống cần vận hành"]
  LLM["Mô hình ngôn ngữ lớn"]
  NV --- UC1
  NV --- UC2
  NV --- UC3
  UC1 --- LLM
  UC2 --- LLM
  UC2 --- HT
  UC2 -.->|"«include»"| UC1
  UC3 --- HT
```

**Hình 3.1.** Sơ đồ ca sử dụng

**Bảng 3.1.** Đầu vào và đầu ra của hai chế độ

| | Chế độ điều tra (UC1) | Chế độ khắc phục (UC2) |
|---|---|---|
| Đầu vào | Một câu hỏi, cảnh báo, phản ánh của người dùng hoặc yêu cầu viết báo cáo sau sự cố; có thể kèm hoặc không kèm khoảng thời gian | Kết quả của chế độ điều tra về một sự cố đang diễn ra, gồm các nguyên nhân có thể kèm mức độ tin cậy, cùng sự cho phép của người vận hành để agent thao tác trên hệ thống |
| Đối tượng làm việc của agent | Dữ liệu giám sát đã chuẩn hóa (mục 3.2), thông qua bộ công cụ (mục 3.3) | Hệ thống đang chạy, thông qua các lệnh Bash |
| Phạm vi thao tác | Chỉ đọc dữ liệu, không thay đổi hệ thống | Kiểm tra và thay đổi hệ thống, ví dụ khởi động lại một container |
| Đầu ra | Nguyên nhân, cơ chế dẫn từ nguyên nhân tới triệu chứng, bằng chứng và những điểm chưa chắc chắn; hoặc kết luận không quan sát thấy sự cố trong dữ liệu đã xem xét | Các thao tác đã thực hiện và bằng chứng hồi phục; khi nguyên nhân không được xác nhận, bằng chứng mới được gửi lại chế độ điều tra; mọi lệnh đã chạy đều được ghi lại |

**Phạm vi.** Trợ lý chỉ quan sát được những gì hệ thống ghi lại: một thành phần không có metric, trace và log nào sẽ nằm ngoài phạm vi quan sát. Để đưa một hệ thống mới vào sử dụng (UC3), người vận hành khai báo hai thông tin trong cấu hình: dịch vụ tiếp nhận yêu cầu của người dùng và các thành phần chạy kèm nhưng không thuộc hệ thống. Khi cần, cấu hình còn khai báo thêm ba thông tin: cách đọc chỉ số ở cổng vào từ log truy cập, nếu dịch vụ tiếp nhận yêu cầu không ghi span; thành phần mà mỗi nhóm metric thuộc về; và thành phần ứng với mỗi hệ quản trị cơ sở dữ liệu. Nếu hệ thống gửi dữ liệu theo OTLP, giao thức truyền dữ liệu giám sát chuẩn của OpenTelemetry, dữ liệu được chuẩn hóa về các bảng chung (mục 3.2) và các công cụ chạy được mà không cần sửa đổi; nếu hệ thống không ghi trace, các công cụ dựa trên trace sẽ không có kết quả. Cách chuẩn hóa này đã được kiểm tra trên Online Boutique, Sock Shop và OpenTelemetry Demo; nguồn dữ liệu không theo OTLP cần một bộ chuyển đổi riêng.

### 3.1.2 Kiến trúc và luồng xử lý

Trợ lý gồm ba lớp, sắp xếp theo đường đi của dữ liệu (Hình 3.2).

```mermaid
flowchart LR
  SYS["Hệ thống cần vận hành"] -->|"metric, trace, log"| D["Lớp dữ liệu"]
  D --> T["Lớp công cụ phân tích"]
  T <--> A["Lớp agent<br/>điều tra và phản biện"]
  A <-->|"câu hỏi, kết luận"| U["Người vận hành"]
  A -.->|"chế độ khắc phục"| SYS
```

**Hình 3.2.** Kiến trúc tổng thể

- **Lớp dữ liệu** chuẩn hóa dữ liệu giám sát của mọi hệ thống về cùng bốn bảng, với cùng tên trường (mục 3.2).
- **Lớp công cụ phân tích** gồm chín công cụ. Mỗi công cụ đọc hoặc phân tích dữ liệu trong khoảng thời gian được yêu cầu, rồi trả về một bảng kết quả ngắn gọn dưới dạng văn bản (mục 3.3). Lớp này chỉ dựa vào bốn bảng chung, nên áp dụng được cho mọi hệ thống đã được chuẩn hóa dữ liệu.
- **Lớp agent** gồm agent điều tra và agent phản biện (mục 3.4).

Hai chế độ sử dụng các lớp này theo hai cách khác nhau:
- **Chế độ điều tra** dùng cả ba lớp. Agent chỉ tiếp cận dữ liệu thông qua kết quả của công cụ. Khi bước phản biện được bật, kết luận được agent phản biện kiểm tra lại.
- **Chế độ khắc phục** dùng kết quả của chế độ điều tra làm đầu vào. Agent thao tác trực tiếp trên hệ thống đang chạy bằng các lệnh Bash, như đường nét đứt trong Hình 3.2 (mục 3.4.3).

Trong chế độ điều tra, một sự cố được xử lý qua năm bước; các bước 2 đến 5 được thể hiện trong Hình 3.3:

1. **Thu thập dữ liệu.** Dữ liệu giám sát của hệ thống được chuẩn hóa về bốn bảng chung.
2. **Tiếp nhận câu hỏi.** Người vận hành gửi một câu hỏi hoặc một cảnh báo. Agent điều tra nhận câu hỏi đó, kèm danh sách công cụ và quy trình điều tra.
3. **Điều tra.** Agent đặt giả thuyết và chọn công cụ để kiểm tra. Mỗi công cụ đọc hoặc phân tích dữ liệu trong khoảng thời gian do agent chọn, rồi trả về một bảng kết quả ngắn gọn. Agent đọc kết quả, giữ hoặc loại bỏ giả thuyết, rồi lặp lại cho tới khi đánh giá là đã đủ bằng chứng để kết luận.
4. **Phản biện** (khi được bật). Agent phản biện chạy trong một phiên riêng, kiểm tra lại kết luận bằng cùng bộ công cụ, rồi trả lời giữ nguyên hoặc bác bỏ.
5. **Trả lời.** Agent điều tra xem xét ý kiến phản biện, rồi gửi cho người vận hành nguyên nhân kèm bằng chứng. Khi không bật phản biện, agent điều tra trả lời ngay sau bước 3.

```mermaid
sequenceDiagram
  participant U as Người vận hành
  participant A as Agent điều tra
  participant T as Bộ công cụ
  participant R as Agent phản biện
  U->>A: câu hỏi hoặc cảnh báo
  loop đến khi đủ bằng chứng
    A->>T: công cụ và khoảng thời gian
    T-->>A: bảng kết quả
  end
  A->>R: phần giải thích, các lần gọi công cụ, kết luận (không kèm kết quả công cụ)
  loop tự kiểm tra trên dữ liệu
    R->>T: gọi lại công cụ
    T-->>R: bảng kết quả
  end
  R-->>A: UPHELD hoặc REFUTED, kèm lý do (một lần)
  opt cần kiểm tra thêm
    A->>T: gọi công cụ
    T-->>A: bảng kết quả
  end
  A->>U: nguyên nhân kèm bằng chứng
```

**Hình 3.3.** Luồng hoạt động của agent điều tra và agent phản biện, khi bật phản biện

Mục 3.5 trình bày luồng này trên sự cố minh họa, với kết quả thực tế của từng công cụ.

**Lý do lựa chọn kiến trúc.** Mục 2.5 cho thấy bảng xếp hạng của các phương pháp thống kê chưa phải là kết luận, còn agent dùng LLM dễ tin tưởng công cụ quá mức và hiếm khi tự kiểm tra lại. Vì vậy, kiến trúc ba lớp phân công công việc theo chức năng: lớp công cụ đảm nhận việc tính toán, agent điều tra đảm nhận việc suy luận, còn việc kiểm tra lại kết luận do một agent thứ hai chạy trong phiên riêng đảm nhận.

## 3.2 Dữ liệu phục vụ điều tra

Từ ba loại dữ liệu giám sát là metric, trace và log, lớp dữ liệu tạo ra bốn bảng chuẩn hóa (Bảng 3.2). Metric gốc tạo thành bảng metric của thành phần; trace và log tạo thành hai bảng tương ứng. Bảng chỉ số ở cổng vào được lấy trực tiếp từ các chỉ số nghiệp vụ có sẵn khi dữ liệu gốc cung cấp, như ở OpenRCA; với các hệ thống tự vận hành, bảng này được tính từ trace hoặc log của dịch vụ tiếp nhận yêu cầu. Dữ liệu của mọi hệ thống được đưa về cùng bốn bảng với cùng tên trường, nên các công cụ ở mục 3.3 áp dụng được cho mọi hệ thống.

Trong chương này, *thành phần* là đơn vị được dữ liệu gốc đặt tên riêng: một dịch vụ, một máy hoặc một bản sao khi dữ liệu ghi riêng từng bản sao, như `apache01` và `apache02` trên Bank. Thành phần giữ đúng mức chi tiết mà dữ liệu gốc phân biệt: nếu dữ liệu đặt tên riêng cho từng bản sao, mỗi bản sao là một thành phần và các công cụ so sánh được các bản sao với nhau; nếu dữ liệu chỉ phân biệt theo dịch vụ, các container của cùng một dịch vụ được gộp thành một thành phần và không còn so sánh được giữa các bản sao. Trên Online Boutique, mỗi dịch vụ chạy trong một container.

**Bảng 3.2.** Các bảng dữ liệu chuẩn hóa và trường chính

| Bảng | Nguồn tạo | Mỗi bản ghi ứng với | Trường chính |
|---|---|---|---|
| Chỉ số ở cổng vào (`metric_app`) | chỉ số nghiệp vụ có sẵn (OpenRCA); trace hoặc log của dịch vụ tiếp nhận yêu cầu (hệ thống tự vận hành) | một phút | thời điểm, tên dịch vụ, tỉ lệ thành công (%), thời gian phản hồi trung bình (ms), số yêu cầu |
| Metric của thành phần (`metric_container`) | metric | một giá trị đo | thời điểm, thành phần, tên metric, giá trị |
| Trace (`trace`) | trace | một span, tức một bước xử lý của một yêu cầu tại một thành phần | thời điểm, thành phần, mã span, mã yêu cầu, mã span cha, thời lượng (ms), loại span (`server`, `client`, `producer`), trạng thái lỗi, thành phần được gọi (`call_target`) |
| Log (`log`) | log | một dòng log | thời điểm, thành phần, loại log, nội dung |

Do dữ liệu gốc khác nhau giữa các hệ thống, dữ liệu được biến đổi như sau:

1. **Thời gian.** Mọi thời điểm được quy đổi về số giây tính từ mốc thời gian Unix, mọi thời lượng về mili giây, vì dữ liệu gốc dùng nhiều đơn vị khác nhau: nano giây, mili giây và giây. Các chỉ số theo phút được gán cho thời điểm đầu phút.
2. **Tên thành phần.** Metric và log do Docker thu thập chỉ ghi tên hoặc mã container, nên được quy đổi về tên dịch vụ theo danh sách container của hệ thống. Ví dụ: `boutique-paymentservice-1` được quy đổi thành `paymentservice`.
3. **Giá trị cộng dồn.** Một bộ đếm cộng dồn từ lúc container khởi động được chuyển thành tốc độ thay đổi, tức hiệu giữa hai lần đo liên tiếp chia cho khoảng thời gian giữa hai lần đo đó. Nếu bộ đếm giảm, thường do container khởi động lại khiến bộ đếm bị đặt lại, điểm đo đó bị loại bỏ. Một metric dạng phân phối, tức metric ghi số lượng giá trị đo rơi vào từng khoảng, được chuyển thành hai chuỗi: giá trị trung bình và số lượng giá trị đo được giữa hai lần ghi liên tiếp.
4. **Lời gọi và thành phần được gọi.** Span loại `client` hoặc `producer` là một lời gọi sang thành phần khác. Với span `client`, tên thành phần được gọi được xác định như sau. Nếu cấu hình của hệ thống khai báo một thành phần cho hệ quản trị cơ sở dữ liệu ghi trên span (thuộc tính `db.system.name` hoặc `db.system`, ví dụ `redis`), tên được lấy theo khai báo đó; cách này giả định mỗi hệ quản trị ứng với đúng một thành phần. Nếu không có khai báo như vậy, tên được lấy từ thuộc tính `peer.service`, `server.address` hoặc `net.peer.name` của span, sau khi bỏ số cổng. Ở cách thứ hai, tên trùng với chính thành phần gọi hoặc với một thành phần được khai báo là không thuộc hệ thống bị bỏ qua; khi không có thuộc tính nào, trường `call_target` được để trống. Span `producer` hiện chưa được điền tên thành phần được gọi theo cách này. Nhờ trường này, một thành phần không ghi trace vẫn xuất hiện như một thành phần được gọi tới (mục 3.3.4). Ví dụ: span của `checkoutservice` ghi `net.peer.name = paymentservice`, nên `paymentservice` vẫn xuất hiện trong dữ liệu dù không ghi span nào.
5. **Chỉ số ở cổng vào.** Với OpenRCA, bảng này được lấy trực tiếp từ các chỉ số nghiệp vụ có sẵn trong dữ liệu. Với các hệ thống tự vận hành, số yêu cầu, tỉ lệ thành công và thời gian phản hồi trung bình của mỗi phút được tính từ các span loại `server` của dịch vụ tiếp nhận yêu cầu. Nếu dịch vụ này không ghi span, ba chỉ số được tính từ log truy cập của nó.
6. **Dữ liệu không thuộc hệ thống.** Dữ liệu của bộ thu thập, bộ tạo tải và thành phần dùng để tạo lỗi (nếu có) bị loại bỏ, để agent không biết lỗi nào đang được tạo.

## 3.3 Bộ công cụ và các quyết định xử lý dữ liệu

Mục 3.3.1 giới thiệu chín công cụ và các nguyên tắc chung. Các mục tiếp theo trình bày các công cụ còn lại theo vấn đề mà chúng xử lý: nhiễu và thời điểm lỗi (mục 3.3.2), triệu chứng lan sang các thành phần gọi (mục 3.3.3), thành phần không có trace (mục 3.3.4), và xếp hạng theo các yêu cầu bất thường (mục 3.3.5).

### 3.3.1 Tổng quan bộ công cụ

Quy trình điều tra của agent (mục 3.4.1) gồm sáu bước dựa trên sách SRE của Google: Triage, RED, USE, Diagnose, Test và Conclude. Bảng 3.3 giới thiệu chín công cụ theo câu hỏi mà mỗi công cụ trả lời, bước của quy trình mà công cụ thường được dùng, và khoảng tham chiếu mà công cụ dùng để so sánh. Một công cụ vẫn có thể được dùng ở bước khác.

**Bảng 3.3.** Các công cụ phân tích

| Công cụ | Câu hỏi mà công cụ trả lời | Bước thường dùng | Khoảng tham chiếu |
|---|---|---|---|
| `overview` | Người dùng có bị ảnh hưởng không, từ phút nào; thành phần nào không có span | Triage | một giờ ngay trước khoảng đang xét (chỉ số ở cổng vào); 15 giá trị ngay trước mỗi điểm (tóm tắt RED) |
| `red` | Lưu lượng, lỗi và thời lượng của từng thành phần, tính từ span và log, có thay đổi không | RED | 15 giá trị ngay trước mỗi điểm |
| `calls` | Lời gọi nào giữa hai thành phần có thời lượng tăng hoặc số lượng giảm | RED | một giờ ngay trước khoảng đang xét |
| `series` | Các metric của một thành phần thay đổi thế nào theo thời gian | USE | một giờ ngay trước khoảng đang xét |
| `logs` | Một thành phần ghi bao nhiêu dòng log, nội dung ra sao, và một giá trị số trong log thay đổi thế nào | USE | một giờ ngay trước khoảng đang xét, chỉ khi trích giá trị số; khi đếm dòng, công cụ không so sánh với khoảng tham chiếu |
| `baro` | Trên toàn hệ thống, chuỗi metric nào bất thường nhất | Diagnose | các phút trước điểm thay đổi |
| `exclusive` | Thành phần nào tự xử lý chậm, thành phần nào chỉ chậm do chờ | Diagnose | một giờ ngay trước khoảng đang xét |
| `traces` | Thành phần nào xuất hiện nhiều trong các yêu cầu bất thường | Diagnose | một giờ ngay trước khoảng đang xét |
| `onset` | Thành phần bị nghi ngờ bắt đầu biến động từ lúc nào | Test | 15 giá trị ngay trước mỗi điểm |

**Khoảng tham chiếu.** Trừ chế độ đếm dòng của `logs`, mỗi công cụ so sánh dữ liệu trong khoảng thời gian đang xét với một khoảng tham chiếu, được coi là trạng thái bình thường của hệ thống. Các công cụ đọc dữ liệu so sánh trực tiếp giá trị, số lượng hoặc giá trị trung bình; các công cụ phân tích dùng điểm lệch, phân vị hoặc mức lệch, như được nêu ở từng công cụ. Giả định này không phải lúc nào cũng đúng: nếu khoảng tham chiếu đã chứa sự cố hoặc tải thay đổi, các biến động được tính so với một trạng thái tham chiếu không còn bình thường.

*Điểm lệch* của một giá trị $x$ là $(x - \tilde{x}) / \mathrm{IQR}$, trong đó $\tilde{x}$ là trung vị và IQR là khoảng tứ phân vị của khoảng tham chiếu. Điểm từ 3 trở lên được coi là đáng chú ý. Khi IQR dương nhưng rất nhỏ, như ở một chuỗi gần như không đổi, chỉ một thay đổi nhỏ cũng cho điểm rất cao (mục 3.3.2). Để tránh chia cho 0, BARO thay IQR bằng 1 khi IQR bằng 0; còn `exclusive` đặt giá trị tối thiểu của IQR là 1 ms, bằng độ phân giải của thời lượng, nên mọi IQR nhỏ hơn 1 ms được tính là 1 ms.

Ngoài ra, mọi công cụ tuân theo ba nguyên tắc:
- **Không công cụ nào kết luận nguyên nhân.** Các công cụ đọc dữ liệu trả về dữ liệu đã tổng hợp để agent tự diễn giải; các công cụ phân tích đánh dấu hoặc xếp hạng các biến động bất thường.
- **Mỗi lần gọi trả về một bảng kết quả ngắn gọn, tối đa 40.000 ký tự.** Các tham số lọc (mục 3.4.5) được áp dụng trước khi cắt kết quả, nên agent có thể dùng chúng để lấy đúng phần cần xem xét. Nếu kết quả vẫn dài hơn giới hạn, phần vượt quá bị cắt bỏ mà agent không được thông báo. Các bước tính trung gian không được trả về.
- **Mô tả của mỗi công cụ, cùng phần đầu kết quả của công cụ, nêu rõ công cụ tính gì và không quan sát được gì.**

Hai công cụ đọc dữ liệu không gắn với một quyết định riêng:
- **`overview`** trả lời câu hỏi đầu tiên của mọi cuộc điều tra: người dùng có bị ảnh hưởng không, và từ phút nào. Công cụ trả về ba phần: bảng chỉ số ở cổng vào theo từng phút (tỉ lệ thành công, thời gian phản hồi, số yêu cầu); danh sách các thành phần có metric hoặc log nhưng không có span (mục 3.3.4); và tóm tắt các chuỗi RED bất thường, gồm thành phần, chuỗi, khoảng phút bất thường và giá trị trước → sau. Phút đầu tiên mà chỉ số ở cổng vào cho thấy chất lượng phục vụ suy giảm, tức tỉ lệ thành công giảm hoặc thời gian phản hồi tăng, được dùng làm mốc thời gian sơ bộ của sự cố.
- **`series`** trả về các giá trị đo theo thời gian của các metric của một thành phần, kèm giá trị trung bình và độ lệch chuẩn trong khoảng tham chiếu. Agent dùng công cụ này để xem xét từng tài nguyên theo phương pháp USE. Với các metric container do Docker thu thập, mức sử dụng gồm các metric như `container.cpu.usage.total.rate` hoặc `container.memory.usage.total`; mức bão hòa là thời gian bị giới hạn CPU, `container.cpu.throttling_data.throttled_time.rate`; lỗi là số gói tin mạng bị loại bỏ, `container.network.io.usage.rx_dropped{interface=eth0}.rate`.

Các công cụ còn lại được trình bày cùng với quyết định mà chúng phục vụ, ở các mục 3.3.2 đến 3.3.5.

### 3.3.2 Đề xuất chuỗi metric cần kiểm tra và xác định thời điểm bất thường

BARO được dùng để đề xuất các chuỗi cần kiểm tra, không dùng trực tiếp để kết luận nguyên nhân. Trong các khoảng thời gian bình thường của Bank, nhiều chuỗi vẫn đạt điểm lệch cao, nhất là các chuỗi gần như không đổi hoặc có đột biến ngắn. Vì vậy, agent phải đối chiếu các chuỗi được đề xuất với triệu chứng và với đường đi của yêu cầu. Khi đã nghi ngờ một thành phần, `onset` hỗ trợ kiểm tra thời điểm biến động trên các chuỗi liên quan; kết quả này cung cấp bằng chứng về thời gian, không tự chứng minh quan hệ nhân quả.

**Công cụ `baro`.** Mục đích của `baro` là đề xuất các chuỗi metric cần kiểm tra trên toàn hệ thống. Công cụ triển khai BARO bằng gói phần mềm do nhóm tác giả công bố, theo hai bước. Bước thứ nhất, BOCPD tìm điểm thay đổi $t_c$ trên các chuỗi thời gian phản hồi và tỉ lệ lỗi của dịch vụ. Bước thứ hai, mỗi chuỗi metric được chấm điểm bằng điểm lệch lớn nhất sau điểm thay đổi:

$$s = \max_{t \ge t_c} \frac{x_t - \tilde{x}}{\mathrm{IQR}}$$

trong đó $x_t$ là giá trị của chuỗi tại phút $t$, còn $\tilde{x}$ và IQR là trung vị và khoảng tứ phân vị của các giá trị trước $t_c$. Công cụ trả về điểm thay đổi và 20 chuỗi có điểm cao nhất, kèm phút đầu tiên mà mỗi chuỗi đạt điểm 3; khi không tìm thấy điểm thay đổi, công cụ ghi rõ điều đó và chấm điểm từ đầu khoảng thời gian. Agent dùng bảng xếp hạng này ở bước Diagnose như một danh sách cần kiểm tra: chỉ giữ những chuỗi phù hợp với triệu chứng và đường đi của yêu cầu, và kiểm tra thời điểm bằng `onset` thay vì lấy điểm thay đổi.

**Ưu điểm.** Công cụ quét được mọi chuỗi metric của toàn hệ thống trong một lần gọi, không cần biết trước thành phần nghi ngờ. Trung vị và IQR ít bị ảnh hưởng bởi vài giá trị đột biến trong giai đoạn trước điểm thay đổi. Các thay đổi đột ngột của tài nguyên, như CPU, bộ nhớ hoặc đĩa tăng vọt, thường được xếp ở đầu bảng.

**Ví dụ.** Trong sự cố minh họa, đứng đầu bảng là các chuỗi đọc ghi đĩa của `adservice`, `productcatalogservice` và `redis-cart`, nhưng lời gọi tới các thành phần này không chậm đi, nên agent loại các chuỗi đó (bước Diagnose của Bảng 3.5).

**Nhược điểm.**
- **Nhiều nhiễu.** Ngay cả khi hệ thống hoạt động bình thường, mỗi khoảng thời gian của Bank vẫn có từ 130 đến 330 chuỗi metric đạt điểm từ 3 trở lên. Chuỗi gần như không đổi có IQR rất nhỏ, nên một thay đổi rất nhỏ cũng cho điểm rất cao: bộ nhớ JVM dùng ngoài heap của `IG02` chỉ tăng từ 58,09 MB lên 58,13 MB, chưa tới 0,1%, nhưng đạt 33.760 điểm.
- **Chấm điểm theo một giá trị lớn nhất.** Một đột biến kéo dài một phút nhận điểm ngang một lỗi kéo dài nhiều phút; một nhân CPU đạt 100% trong một phút cũng đủ để chuỗi đó đứng đầu bảng.
- **So mức giá trị, không so tốc độ thay đổi.** Công cụ không phân biệt được chuỗi tăng dần bình thường với một lỗi rò rỉ bộ nhớ.
- **Mốc chung có thể sai.** Thành phần đã gặp lỗi nhưng chỉ số nghiệp vụ chưa thay đổi; trong khoảng thời gian có nhiều sự kiện và BOCPD chọn nhầm sự kiện khác; hoặc không tìm thấy điểm thay đổi nên mốc bị đặt ở đầu khoảng.
- **Bỏ sót một số chuỗi.** Gói phần mềm chỉ chấm điểm theo chiều tăng và bỏ qua các chuỗi không đổi trước điểm thay đổi, nên một chuỗi như số kết nối FIN-WAIT tăng từ 0 lên 59 không được chấm điểm.

**Công cụ `onset`.** Vì mốc chung của BARO có thể sai, khi đã nghi ngờ một thành phần, agent dùng `onset` để biết nhanh thành phần đó bắt đầu biến động từ lúc nào, dựa trên chính các chuỗi của nó. Agent đưa vào tên một thành phần. Với mỗi chuỗi theo phút của thành phần đó, gồm metric, exclusive time, thời lượng span và lưu lượng RED, công cụ tìm đợt lệch kéo dài ít nhất 2 phút so với 15 phút ngay trước, rồi lùi về lúc đợt lệch bắt đầu. Kết quả là các chuỗi bị lệch, sắp theo thời điểm bắt đầu, kèm thời điểm bắt đầu lệch của các thành phần gọi tới thành phần đó để agent đối chiếu.

**Ưu điểm.** Công cụ chạy nhanh vì chỉ xét một thành phần, và khi xét đúng thành phần, thời điểm tìm được sát với thời điểm lỗi.

**Ví dụ.** Trong sự cố minh họa, điểm thay đổi của BARO là 04:21, muộn hơn lúc triệu chứng bắt đầu. Khi đã nghi ngờ `paymentservice`, `onset` cho thấy chuỗi `network in` của thành phần này bất thường từ 04:16, cùng phút với `checkoutservice` (bước Test của Bảng 3.5).

**Nhược điểm.** `onset` chỉ dùng được khi đã có thành phần nghi ngờ, không dùng để tìm thành phần gây lỗi. Độ chính xác chỉ tới phút. Mức nền là 15 phút ngay trước, nên nếu khoảng đó đã có biến động, thời điểm tìm được có thể sai.

### 3.3.3 Phân biệt thời gian tự xử lý với thời gian chờ

**Công cụ `exclusive`.** Mục đích của `exclusive` là cho biết thành phần nào tự xử lý chậm và thành phần nào chỉ chậm do chờ. Thời lượng span của một thành phần gọi bao gồm cả thời gian chờ thành phần được gọi, nên khi một thành phần chậm đi, thời lượng span của mọi thành phần gọi tới nó cũng tăng theo. Công cụ tính exclusive time theo CRISP, tách thời gian của mỗi thành phần thành hai đại lượng:
- `processing` là thời lượng span của thành phần trừ đi tổng thời lượng các span con của nó, tức phần thời gian thành phần tự xử lý;
- `network in` là thời lượng lời gọi của thành phần gọi trừ đi thời lượng span phục vụ của thành phần, tức thời gian truyền trên mạng theo cả hai chiều và thời gian chờ trước khi thành phần bắt đầu xử lý.

Ví dụ, với một yêu cầu đi qua A → B → C, nếu C tự xử lý chậm thêm 500 ms thì thời lượng span của cả A, B và C đều tăng 500 ms, nhưng chỉ `processing` của C thay đổi; nếu đường mạng tới B chậm thêm 300 ms thì chỉ `network in` của B thay đổi. Công cụ trả về các chuỗi theo phút có điểm lệch từ 3 trở lên so với giờ tham chiếu, chỉ xét chiều tăng; mỗi dòng kết quả gồm thành phần, đại lượng, giá trị tham chiếu → giá trị cao nhất, điểm và khoảng phút bất thường.

**Ưu điểm.** Một thành phần gọi chỉ chậm do chờ không có chuỗi nào bất thường, nên agent không bị dẫn tới thành phần gọi. Trên tập kiểm tra của Bank, với lỗi mạng ở thành phần có trace, `exclusive` gần như luôn xếp thành phần gây lỗi lên đầu; tính trên mọi loại lỗi, thành phần gây lỗi được xếp đầu nhiều hơn gần bốn lần so với MicroRank theo bài báo gốc. Mỗi thời lượng là hiệu của hai thời điểm đo trên cùng một máy, nên kết quả không bị ảnh hưởng bởi độ lệch đồng hồ giữa các máy.

**Ví dụ.** Trong sự cố minh họa, `exclusive` chỉ ghi nhận một chuỗi bất thường là `network in` của `paymentservice`, dù thời lượng span của `checkoutservice` cũng tăng: `checkoutservice` chỉ chậm do chờ lời gọi tới `paymentservice` (bước Test của Bảng 3.5).

**Nhược điểm.**
- **Lời gọi con chạy song song.** Tổng thời lượng của các lời gọi con lớn hơn thời gian chờ thực tế, nên `processing` bị tính thấp hơn thực tế; kết quả âm được tính là 0. CRISP xử lý trường hợp này bằng cách dựng đường găng của mỗi yêu cầu, còn công cụ dùng phép trừ đơn giản làm phép gần đúng, vì trên Bank chỉ khoảng 4% span có các span con chạy chồng lên nhau.
- **Thành phần được gọi không ghi span.** Toàn bộ thời lượng lời gọi được tính là `network in` của thành phần được gọi, nên công cụ không phân biệt được mạng chậm với thành phần tự xử lý chậm. Trong sự cố minh họa, `network in` của `paymentservice` gồm cả thời gian truyền trên mạng lẫn thời gian `paymentservice` tự xử lý.
- **Lỗi tài nguyên.** Chỉ 5/15 lỗi CPU và 6/26 lỗi đĩa hoặc bộ nhớ có thành phần gây lỗi đứng đầu, vì các lỗi này thường không làm yêu cầu chậm đi.

### 3.3.4 Quan sát các thành phần không ghi span

Thành phần không có trace là thành phần không tự ghi span, như máy chủ web, cơ sở dữ liệu, bộ nhớ đệm, hoặc một dịch vụ không gắn được thư viện ghi trace. Trên Bank, các máy chủ web Apache, cơ sở dữ liệu MySQL và bộ nhớ đệm Redis không có span nào; trên Online Boutique, 6 trong 11 thành phần không ghi span. Hình 3.4 thể hiện đường đi của một yêu cầu đặt hàng trên Online Boutique; các thành phần có viền nét đứt không ghi span.

```mermaid
flowchart LR
  U["Người dùng"] --> F["frontend"]
  F --> C["checkoutservice"]
  C -->|"lời gọi, chỉ có span của checkoutservice"| P["paymentservice"]
  C -->|"lời gọi, chỉ có span của checkoutservice"| S["shippingservice"]
  classDef nospan stroke-dasharray: 5 5
  class P,S nospan
```

**Hình 3.4.** Đường đi của một yêu cầu đặt hàng trên Online Boutique; các thành phần có viền nét đứt không ghi span

Giả sử mạng tới `paymentservice` gặp lỗi. Bảng 3.4 minh họa những gì trace ghi lại.

**Bảng 3.4.** Thời lượng được trace ghi lại cho một yêu cầu đặt hàng (số liệu minh họa)

| Span | Khi hệ thống bình thường | Khi mạng tới `paymentservice` gặp lỗi |
|---|---|---|
| `frontend` xử lý yêu cầu | 12 ms | 210 ms |
| `checkoutservice` xử lý yêu cầu | 10 ms | 208 ms |
| `checkoutservice` gọi `paymentservice` | 2 ms | 200 ms |
| `paymentservice` xử lý lời gọi | không có span | không có span |

Phần thời gian tăng thêm nằm ở lời gọi tới `paymentservice`, nhưng trong trace chỉ thể hiện ở các span của `checkoutservice` và `frontend`, nên agent dễ xác định nhầm nguyên nhân là `checkoutservice`. Mức độ khó quan sát phụ thuộc vào vị trí của thành phần trên đường đi của yêu cầu. Ở cuối đường đi, như `paymentservice`, cơ sở dữ liệu hoặc bộ nhớ đệm, thời gian của thành phần nằm trong span của thành phần gọi. Ở đầu đường đi, như máy chủ web Apache trên Bank, không span nào chứa thời gian của thành phần, chỉ còn metric và log của chính nó. Ở giữa đường đi, trace có thể bị tách thành hai phần rời nhau. `calls` và `exclusive` quan sát được trường hợp thứ nhất, `red` và `logs` quan sát được trường hợp thứ hai; trường hợp thứ ba chưa được xử lý.

**Công cụ `calls`.** Mục đích của `calls` là cho biết lời gọi giữa hai thành phần nào chậm đi hoặc giảm về số lượng. Công cụ liệt kê các cặp thành phần gọi → thành phần được gọi, với số lời gọi và thời lượng trung bình của lời gọi, so với giờ tham chiếu. Một lời gọi là một span của thành phần gọi có span con nằm trên thành phần khác; khi thành phần được gọi không ghi span, lời gọi được nhận ra qua tên của thành phần được gọi ghi trên span của thành phần gọi (trường `call_target`, mục 3.2). Thời lượng của lời gọi là thời lượng của chính span đó, tính từ lúc gửi lời gọi tới lúc nhận phản hồi.

**Ưu điểm.** Công cụ chỉ ra phần chậm nằm giữa hai thành phần nào, và thấy được cả thành phần không ghi span nằm ở cuối đường đi.

**Ví dụ.** Trong sự cố minh họa, thời lượng trung bình của lời gọi `checkoutservice → paymentservice` tăng từ 1,5 ms lên 43,6 ms, dù `paymentservice` không ghi span (bước RED của Bảng 3.5).

**Nhược điểm.** Công cụ chỉ báo thời lượng trung bình, nên không phân biệt được trễ mạng với mất gói tin. Số lời gọi giảm chỉ cho biết lưu lượng giữa hai thành phần đã giảm, chưa cho biết yêu cầu có tới được thành phần được gọi hay không. Thành phần không được thành phần nào gọi tới, như máy chủ web Apache trên Bank, hoặc không được ghi tên trên span của thành phần gọi, không xuất hiện trong kết quả.

**Công cụ `red`.** Mục đích của `red` là cho biết lưu lượng, lỗi và thời lượng của từng thành phần thay đổi thế nào theo từng phút, kể cả thành phần không có trace. Theo phương pháp RED, công cụ trả về các chuỗi theo phút cho mọi thành phần hoặc cho một thành phần được chỉ định, giữ riêng theo nguồn: số dòng log, số dòng log mang mã HTTP 5xx, số span, số span lỗi và thời lượng span trung bình. Những phút thuộc một đợt tăng hoặc giảm, xác định theo cùng cách tìm đợt lệch của `onset` (mục 3.3.2), được đánh dấu tăng (↑) hoặc giảm (↓).

**Ưu điểm.** Lượng log giúp quan sát thành phần không có trace nằm ở đầu đường đi, và việc xét cả chiều giảm cho thấy một thành phần ngừng phục vụ.

**Ví dụ.** Ở câu hỏi bank-025, `red` cho thấy số dòng log truy cập của `apache01` giảm từ 370 xuống 4 dòng mỗi phút, trong khi số dòng log truy cập của `apache02` tăng từ 397 lên 720 dòng mỗi phút: `apache01` gần như ngừng phục vụ và `apache02` tiếp nhận phần tải đó.

**Nhược điểm.** Số dòng log chỉ phản ánh lưu lượng khi mỗi yêu cầu ghi đúng một dòng, như trong log truy cập của máy chủ web. Công cụ không phát hiện được lỗi tài nguyên khi yêu cầu vẫn được xử lý bình thường, ví dụ đĩa đầy hoặc mức sử dụng CPU cao; trong sự cố minh họa, lượng log của `paymentservice` cũng không thay đổi.

**Công cụ `logs`.** Mục đích của `logs` là cho agent đọc log của một thành phần. Công cụ trả về số dòng log mỗi phút và một số dòng mẫu. Agent cũng có thể chỉ định một giá trị số trong dòng log bằng một biểu thức chính quy; khi đó, công cụ trả về trung vị và phân vị 95 của giá trị đó theo từng phút, kèm mức của một giờ trước khoảng đang xét.

**Ưu điểm.** Agent đọc được thời gian xử lý ghi trong log, nên kiểm tra được một thành phần không có trace có tự xử lý chậm hay không (mục 3.4.2 có ví dụ với `shippingservice`).

**Ví dụ.** Dòng log truy cập `GET /login 200 22.695 ms` của Sock Shop chứa thời gian xử lý của yêu cầu; biểu thức `([0-9.]+) ms` trích ra giá trị này, để agent xác định thời gian xử lý tại thành phần đó có tăng hay không.

**Nhược điểm.** Dòng log báo lỗi hiếm khi xuất hiện: trên Bank, chỉ 5 trong 154 lỗi làm xuất hiện thêm một loại dòng log mới, hoặc làm tăng số lượng một loại dòng log, tại thành phần gây lỗi. Agent phải tự viết biểu thức chính quy cho từng định dạng log, và ở chế độ đếm dòng, công cụ không so với mức nền.

### 3.3.5 Xếp hạng thành phần theo các yêu cầu bất thường

**Công cụ `traces`.** Mục đích của `traces` là xếp hạng các thành phần theo mức độ xuất hiện trong các yêu cầu bất thường, theo phương pháp MicroRank. Công cụ thực hiện bốn bước:
1. Chia các yêu cầu thành hai nhóm. Hai yêu cầu được coi là cùng dạng khi có cùng cây thao tác, mỗi thao tác là một thành phần ở vai trò phục vụ hoặc gọi ra. Thời lượng của một yêu cầu là thời lượng của span dài nhất trong trace. Một yêu cầu là bất thường nếu thời lượng của nó vượt phân vị 99 của các yêu cầu cùng dạng trong giờ tham chiếu, hoặc nếu nó có một span gọi không có span con, trong khi loại lời gọi đó thường có span con ở thành phần được gọi; các yêu cầu còn lại là bình thường. Định nghĩa này khác với bài báo: ngưỡng gốc cộng dồn giá trị $\mu + 1{,}5\sigma$ của mọi span trong yêu cầu, kể cả các span lồng nhau, nên cao hơn thời gian phản hồi thực tế hàng trăm lần, và ở 70 trong 136 câu hỏi của Bank không yêu cầu nào bị coi là bất thường.
2. Dựng đồ thị gồm hai loại cạnh: cạnh nối mỗi yêu cầu với các thao tác mà yêu cầu đó đi qua, và cạnh nối mỗi thao tác với các thao tác mà nó gọi.
3. Chạy PageRank cá nhân hóa trên đồ thị, một lần cho mỗi nhóm, để mỗi thao tác có một điểm trong nhóm bất thường và một điểm trong nhóm bình thường.
4. Kết hợp hai điểm bằng công thức Ochiai có trọng số. Với mỗi thao tác $o$, gọi $F$ và $P$ là điểm PageRank của $o$ trong nhóm bất thường và nhóm bình thường; $N_{ef}$ và $N_{ep}$ là số yêu cầu bất thường và bình thường có chứa $o$; $N_f$ là tổng số yêu cầu bất thường. Khi đó:

   $$O_{ef} = F \cdot N_{ef}, \quad O_{nf} = F \cdot (N_f - N_{ef}), \quad O_{ep} = P \cdot N_{ep}$$

   $$\mathrm{Ochiai}(o) = \frac{O_{ef}}{\sqrt{(O_{ef} + O_{ep})(O_{ef} + O_{nf})}}$$

   Điểm của một thành phần là điểm cao nhất trong các thao tác của thành phần đó.

Công cụ chỉ xếp hạng khi có cả yêu cầu bất thường lẫn yêu cầu bình thường; nếu thiếu một trong hai nhóm, hoặc thiếu dữ liệu trong giờ tham chiếu, công cụ báo không có kết quả.

**Ưu điểm.** Công cụ dùng toàn bộ trace trong khoảng đang xét và không cần biết trước thành phần nghi ngờ. Vì điểm được tính bằng cách đối chiếu hai nhóm yêu cầu, một thao tác xuất hiện nhiều trong cả các yêu cầu bình thường bị hạ thứ hạng.

**Ví dụ.** Trong sự cố minh họa, `emailservice` đứng đầu bảng xếp hạng dù không phải thành phần gây lỗi, còn `paymentservice` không có trong bảng vì không ghi span.

**Nhược điểm.** Công cụ chỉ xếp hạng các thành phần có trace. Vì ngưỡng là phân vị 99 của giờ tham chiếu, ngay cả khi hệ thống hoạt động bình thường, một số yêu cầu vẫn có thể vượt ngưỡng; khi đó, công cụ vẫn trả về một bảng xếp hạng dù không có lỗi. Một thành phần xuất hiện trong mọi yêu cầu vẫn có điểm khác 0 và có thể đứng cao, nên agent cần kiểm tra thêm trước khi coi thành phần đó là nguyên nhân. Span bị mất trong quá trình thu thập cũng bị tính là lời gọi thất bại.

## 3.4 Thiết kế agent

### 3.4.1 Agent điều tra

Agent điều tra nhận ba đầu vào: câu hỏi hoặc cảnh báo của người vận hành, danh sách công cụ kèm mô tả, và một quy trình điều tra. Quy trình do nhóm xây dựng dựa trên vòng lặp Triage – Examine – Diagnose – Test – Treat trong sách SRE của Google (mục 2.2): bước Examine được tách thành hai bước RED và USE, và có thêm bước Conclude để viết kết luận. Quy trình gồm sáu bước:
1. *Triage:* xác định triệu chứng, mức độ nghiêm trọng và thời điểm bắt đầu.
2. *RED, từ trên xuống*: với từng thành phần trên đường đi của yêu cầu, xem xét lưu lượng, lỗi và thời lượng.
3. *USE, từ dưới lên*: với từng tài nguyên (CPU, bộ nhớ, đĩa, mạng) của mọi thành phần, xem xét mức sử dụng, mức bão hòa và lỗi.
4. *Diagnose:* liệt kê các nguyên nhân có thể giải thích những gì đã quan sát.
5. *Test:* chọn công cụ để phân biệt các nguyên nhân đó với nhau.
6. *Conclude:* nêu nguyên nhân, cơ chế dẫn tới triệu chứng, bằng chứng và những điểm chưa chắc chắn.

Bước Treat chỉ được dùng trong chế độ khắc phục (mục 3.4.3). Quy trình là một phương pháp, không phải thứ tự bắt buộc: agent có thể lặp lại, bỏ qua hoặc quay lại một bước. Lời nhắc của agent chỉ gồm câu hỏi, một câu giới thiệu công cụ và sáu bước trên.

Agent tự chọn công cụ, thứ tự gọi và khoảng thời gian cần xem xét. Nếu câu hỏi chỉ nêu một mốc thời gian, ví dụ "cảnh báo lúc 06:28", agent bắt đầu từ mốc đó rồi mở rộng hoặc thu hẹp khoảng thời gian để tìm lúc triệu chứng xuất hiện. Agent tự quyết định khi nào đã đủ bằng chứng để kết luận; nếu không phát hiện dấu hiệu sự cố, agent kết luận không quan sát thấy sự cố trong dữ liệu đã xem xét, chứ không khẳng định hệ thống không có sự cố. Khi bước phản biện được bật, kết luận được chuyển cho agent phản biện (mục 3.4.2).

**Lý do để agent tự điều tra.** Một quy trình cố định quyết định trước dữ liệu nào được đọc và đọc vào lúc nào. Khi quy trình không khớp với sự cố, phần bằng chứng nằm ngoài các bước đã định sẽ không bao giờ được xem tới: quy trình không có bước đọc log thì không thấy lỗi chỉ hiện trong log, còn quy trình đi theo chuỗi lời gọi thì không thấy một thành phần đã ngừng nhận lời gọi; mô hình không có cách nào bù lại phần thiếu này. Vì vậy, quy trình SRE chỉ được dùng làm hướng dẫn: agent tự chọn công cụ, thứ tự gọi và khoảng thời gian, và có thể lặp lại, bỏ qua hoặc quay lại một bước khi sự cố đòi hỏi.

### 3.4.2 Agent phản biện

Trong quá trình xem lại các phiên điều tra trên Bank, nhóm nhận thấy một số kết luận dựa chủ yếu vào tín hiệu nổi bật nhất trong kết quả công cụ (mục 1.3.3). Có phiên agent đã truy vấn thành phần gây lỗi, nhưng chưa sử dụng thông tin thu được để kiểm tra lại cách giải thích đang theo đuổi. Những trường hợp này gợi ý rằng việc cung cấp dữ liệu và công cụ chưa đủ để agent xem xét kỹ các khả năng trước khi kết luận.

Từ quan sát đó, nhóm bổ sung một agent phản biện để kiểm tra lại mối liên hệ giữa bằng chứng và kết luận. Nhiệm vụ của agent này là tìm những bước suy luận chưa được dữ liệu hỗ trợ, bằng chứng mâu thuẫn hoặc cách giải thích khác phù hợp với triệu chứng. Agent phản biện được sử dụng cùng bộ công cụ để tự đối chiếu với dữ liệu khi cần.

Khi được bật, bước phản biện diễn ra sau kết luận ban đầu của agent điều tra:

1. **Tiếp nhận nội dung điều tra.** Agent phản biện chạy trong một phiên riêng, nhận câu hỏi ban đầu, phần giải thích, lịch sử gọi công cụ theo đúng thứ tự, gồm tham số và lý do gọi, cùng kết luận của agent điều tra. Kết quả công cụ không được chuyển nguyên văn; agent phản biện có thể tự truy vấn lại dữ liệu.
2. **Đưa ra ý kiến kiểm tra.** Agent được yêu cầu mở đầu bằng `UPHELD` (giữ nguyên) hoặc `REFUTED` (bác bỏ), kèm lý do. Nếu bác bỏ, agent nêu cách giải thích mà nó cho là phù hợp với dữ liệu hơn.
3. **Xem xét lại kết luận.** Ý kiến phản biện được gửi lại agent điều tra một lần. Agent điều tra cân nhắc ý kiến này, kiểm tra thêm bằng công cụ nếu cần, rồi đưa ra câu trả lời cuối cùng.

Ví dụ, trong một phiên trên Online Boutique, agent điều tra nhận thấy thời gian phản hồi tại `frontend` tăng nhưng chưa xác định được thành phần gây ra sự cố. Agent phản biện đọc thêm log của `shippingservice` và `checkoutservice`: thời gian từ lúc `shippingservice` nhận đến lúc hoàn tất yêu cầu không tăng, trong khi thời gian chờ sau mỗi lời gọi tới dịch vụ này tăng khoảng 300 ms. Agent điều tra xem xét các bằng chứng đó rồi sửa kết luận theo hướng độ trễ nằm ở lời gọi tới `shippingservice`, ngoài phần xử lý được log của dịch vụ ghi lại. Ví dụ này minh họa cách phản biện bổ sung bằng chứng cho kết luận.

Trong các phiên thử, nhóm cũng gặp trường hợp ý kiến phản biện không phù hợp với dữ liệu hoặc khiến kết luận trở nên kém chính xác hơn. Vì vậy, ý kiến phản biện được chuyển lại để agent điều tra xem xét, thay vì tự động thay thế kết luận ban đầu. Việc chạy trong phiên riêng cũng không loại bỏ hoàn toàn ảnh hưởng của nhận định trước, vì agent phản biện vẫn được đọc lập luận đã có.

Phản biện được thiết kế là bước tùy chọn vì cung cấp thêm một lượt kiểm tra đồng thời làm tăng thời gian xử lý và chi phí sử dụng mô hình. Người vận hành có thể bật bước này theo yêu cầu kiểm chứng của cuộc điều tra.

### 3.4.3 Khắc phục sự cố dựa trên kết quả điều tra

Chế độ khắc phục không điều tra lại sự cố từ đầu. Đầu vào của chế độ này là kết quả của chế độ điều tra: các nguyên nhân có thể, mỗi nguyên nhân kèm mức độ tin cậy, cơ chế dẫn tới triệu chứng và bằng chứng, cùng những điểm chưa chắc chắn. Kết quả này cho agent biết cần kiểm tra những thành phần nào và theo thứ tự nào. Agent được cấp một công cụ chạy lệnh Bash trên máy chủ đang chạy hệ thống: agent gửi một lệnh, nhận lại kết quả mà lệnh in ra, và có thể chạy nhiều lệnh liên tiếp. Không có công cụ nào được viết riêng cho chế độ này. Agent thực hiện ba bước:

1. Kiểm tra lại các nguyên nhân trên hệ thống đang chạy, bắt đầu từ nguyên nhân có mức độ tin cậy cao nhất, ví dụ kiểm tra trạng thái container hoặc gửi thử yêu cầu.
2. Khi một nguyên nhân đã được xác nhận, thay đổi hệ thống để loại bỏ nguyên nhân đó, tương ứng với bước *Treat* của quy trình ở mục 3.4.1.
3. Kiểm tra lại để xác nhận triệu chứng đã hết.

**Vòng phản hồi.** Khi kiểm tra trên hệ thống đang chạy, agent có thể không xác nhận được nguyên nhân nào, hoặc phát hiện một nguyên nhân khác với kết quả điều tra. Khi đó, agent không thay đổi hệ thống theo kết quả cũ mà gửi bằng chứng mới, gồm các lệnh đã chạy và kết quả của chúng, về cho agent điều tra. Agent điều tra xem xét lại kết luận cùng với bằng chứng này và trả về kết quả mới, rồi agent khắc phục bắt đầu lại từ bước 1.

### 3.4.4 Lựa chọn mô hình cho phần suy luận

**Vấn đề.** Phần suy luận đòi hỏi mô hình có đồng thời nhiều năng lực:
- có kiến thức về hệ thống, như JVM, TCP và Linux;
- đọc đúng bảng số liệu, không chỉ chú ý tới giá trị lớn nhất;
- giữ được thông tin trong ngữ cảnh dài;
- chọn lời gọi công cụ theo từng câu hỏi;
- trả lời đúng định dạng.

Với cùng bộ công cụ, các mô hình mã nguồn mở nhóm đã thử chạy cục bộ chưa đáp ứng đủ các năng lực này và kém hơn rõ rệt so với các mô hình thương mại như Claude, GPT và Gemini.

**Quyết định.** Nhóm dùng mô hình thương mại cho phần suy luận và giao phần tính toán cho công cụ; agent điều tra dùng Claude Sonnet 5 và Sonnet 5.5.

### 3.4.5 Giảm chi phí token khi gọi nhiều công cụ

**Vấn đề.** Sau mỗi lần gọi công cụ, mô hình phải đọc lại toàn bộ ngữ cảnh, gồm lời nhắc và mọi kết quả công cụ trước đó. Vì vậy, chi phí tăng nhanh hơn số lần gọi: ví dụ, một phiên có 55 lần gọi phải đọc lại khoảng 1,95 triệu token ngữ cảnh, gấp hơn ba lần một phiên có 22 lần gọi.

**Quyết định.** Nhóm bổ sung một công cụ gộp và ba tham số lọc; công cụ gộp và các tham số này không phân tích dữ liệu, nên không thuộc chín công cụ ở mục 3.3:
- **`batch`** chạy tối đa 20 lời gọi công cụ trong một lượt và trả về lần lượt kết quả của từng lời gọi.
- **`filter`, `head`, `tail`** là các tham số của từng lời gọi công cụ điều tra, kể cả từng lời gọi con trong `batch`, dùng để cắt kết quả theo dòng: giữ các dòng chứa một chuỗi ký tự, hoặc giữ một số dòng đầu hoặc cuối.

Việc gộp nhiều lời gọi công cụ vào một lượt làm giảm số lần mô hình phải đọc lại ngữ cảnh, còn các tham số lọc giúp agent chỉ đưa vào ngữ cảnh phần kết quả cần thiết.

## 3.5 Minh họa cách phối hợp công cụ

Mục này trình bày phần điều tra trong luồng ở Hình 3.3 (bước 2 và 3) trên sự cố minh họa; một lần phản biện thực tế được trình bày ở mục 3.4.2. Người vận hành hỏi: "Từ 04:00 đến 04:30 ngày 27/11, hệ thống có sự cố gì?". Trong Bảng 3.5, cột "Kết quả của công cụ" là kết quả thực tế khi chạy công cụ trên dữ liệu của sự cố. Các cột còn lại do nhóm viết để minh họa cách agent sử dụng mỗi kết quả; đây không phải bản ghi của một phiên chạy thực tế.

**Bảng 3.5.** Một phiên điều tra mẫu cho sự cố mất gói tin trên mạng tới `paymentservice`

| Bước | Công cụ được gọi và mục đích | Kết quả của công cụ | Nhận định của agent |
|---|---|---|---|
| Triage | `overview`: xác định người dùng có bị ảnh hưởng không | Thời gian phản hồi trung bình theo phút ở cổng vào tăng từ khoảng 12 ms lên tới 29,6 ms trong khoảng 04:16–04:23; tỉ lệ thành công ở cổng vào vẫn là 100%. Thời lượng span trung bình theo phút của `checkoutservice` tăng từ 1,6 ms lên tới 78 ms. `paymentservice` nằm trong danh sách thành phần không có span | Yêu cầu bị chậm từ 04:16, và không ghi nhận yêu cầu thất bại ở cổng vào. Trong các thành phần có span, `checkoutservice` chậm rõ rệt nhất. `paymentservice` không có span, nên cần được xem xét qua thành phần gọi tới nó |
| RED | `calls`: xác định phần chậm của `checkoutservice` nằm ở lời gọi nào | Thời lượng trung bình trên toàn bộ 30 phút của lời gọi `checkoutservice → paymentservice` tăng từ 1,5 ms lên 43,6 ms; các lời gọi khác của `checkoutservice` không đổi | Phần chậm nằm ở lời gọi tới `paymentservice`, không nằm ở các lời gọi khác |
| | `red` cho `paymentservice`: xác định lượng log của `paymentservice` có thay đổi không | Số dòng log mỗi phút ổn định ở khoảng 100–120, không phút nào bị đánh dấu | Lượng log không giảm, nên không có dấu hiệu `paymentservice` ngừng ghi log; tuy nhiên, kết quả này chưa cho biết thành phần đó xử lý yêu cầu nhanh hay chậm |
| USE | `series` cho các metric mạng của `paymentservice`: xác định tài nguyên mạng có dấu hiệu lỗi không | Lượng byte nhận và gửi mỗi giây vẫn trong mức tham chiếu; số gói tin bị loại bỏ ở cả hai chiều vẫn bằng 0 | Metric mạng do Docker thu thập không ghi nhận lỗi, nên chưa phân biệt được mạng chậm với `paymentservice` tự xử lý chậm |
| Diagnose | `baro`: tìm các biến động mạnh khác trên toàn hệ thống, để lập danh sách các nguyên nhân khả dĩ | Điểm thay đổi là 04:21. Đứng đầu bảng là các chuỗi đọc ghi đĩa của `adservice`, `productcatalogservice` và `redis-cart`. `paymentservice` không có trong 20 chuỗi đầu | Điểm thay đổi muộn hơn thời điểm triệu chứng bắt đầu (04:16), nên agent không dùng điểm này làm thời điểm sự cố. Lời gọi tới `adservice`, `productcatalogservice` và `cartservice` (thành phần dùng `redis-cart`) không chậm đi (bước RED), nên các chuỗi đĩa không giải thích được độ chậm của lời gọi tới `paymentservice`. Còn lại hai giả thuyết: (a) `checkoutservice` tự xử lý chậm; (b) lời gọi tới `paymentservice` chậm, do mạng hoặc do chính `paymentservice` |
| Test | `exclusive`: phân biệt (a) với (b) | Chỉ có một chuỗi bất thường: `network in` của `paymentservice`, trung bình theo phút tăng từ 1,4 ms lên tới 489 ms trong khoảng 04:16–04:23. `processing` của `checkoutservice` không bất thường | `checkoutservice` không tự xử lý chậm; thời lượng tăng của thành phần này là do chờ lời gọi: bác bỏ (a). Thời gian tăng nằm ở lời gọi tới `paymentservice`: ủng hộ (b). Vì `paymentservice` không ghi span, đại lượng này bao gồm cả thời gian truyền trên mạng lẫn thời gian `paymentservice` tự xử lý |
| | `onset` cho `paymentservice`: kiểm tra thứ tự thời gian | `network in` của `paymentservice` bất thường từ 04:16, cùng phút với `checkoutservice`. Bộ nhớ của `paymentservice` tăng dần từ 04:01 | Thứ tự thời gian không mâu thuẫn với (b). Bộ nhớ tăng từ 15 phút trước khi có triệu chứng và không có bước nhảy lúc 04:16; agent ghi nhận đây là một thay đổi đã có từ trước, chưa có bằng chứng liên quan tới triệu chứng |
| Conclude | Viết kết luận | | Nguyên nhân nằm ở lời gọi từ `checkoutservice` tới `paymentservice`, bắt đầu lúc 04:16: mạng tới `paymentservice` hoặc chính `paymentservice` bị chậm, khiến `checkoutservice` và `frontend` cũng bị chậm. Bằng chứng: kết quả của `calls`, `exclusive` và `onset`. Điểm chưa chắc chắn: `paymentservice` không ghi span và metric mạng không ghi nhận lỗi, nên dữ liệu chưa phân biệt được nguyên nhân do mạng với nguyên nhân do xử lý; dữ liệu theo phút cũng không cho biết thành phần nào bất thường trước trong phút 04:16 |

---

# CHƯƠNG 4: KẾT QUẢ VÀ HẠN CHẾ

## 4.1 Môi trường thử nghiệm

Nhóm thử nghiệm agent trong hai loại môi trường. Loại thứ nhất là dữ liệu đã được ghi lại của bộ dữ liệu OpenRCA, gồm ba hệ thống Telecom, Bank và Market. Loại thứ hai là ba hệ thống mã nguồn mở do nhóm tự vận hành: Online Boutique, Sock Shop và OpenTelemetry Demo. Trên các hệ thống này, nhóm chủ động tạo lỗi khi hệ thống đang chạy, nên biết chính xác thành phần, loại lỗi và thời điểm của từng lỗi; agent điều tra sự cố, rồi dựa trên kết quả điều tra để khắc phục lỗi trên hệ thống.

## 4.2 Những điểm đã khắc phục

**Xử lý được khối lượng dữ liệu lớn và nhiễu.** Agent không đọc dữ liệu thô mà đọc các bảng kết quả ngắn do công cụ tính sẵn, nên điều tra được những khoảng thời gian có khối lượng dữ liệu vượt xa cửa sổ ngữ cảnh của mô hình. Nhiễu không bị loại bằng một ngưỡng cố định: các công cụ chỉ đề xuất và kiểm tra, còn việc xác định biến động nào là lỗi do agent thực hiện bằng cách đối chiếu với triệu chứng (mục 3.3.2). Công cụ gộp và các tham số lọc giữ chi phí token ở mức hợp lý khi agent cần gọi nhiều công cụ (mục 3.4.5).

**Truy được nguyên nhân qua triệu chứng lan truyền.** Thời gian tự xử lý được tách khỏi thời gian chờ, nên một thành phần chỉ chậm do chờ thành phần phía sau không còn bị coi là nguyên nhân (mục 3.3.3). Một thành phần không ghi span nhưng nằm ở cuối đường đi của yêu cầu, như cơ sở dữ liệu, bộ nhớ đệm hoặc dịch vụ không có trace, vẫn được quan sát qua tên của nó trên span của thành phần gọi (mục 3.3.4). Trong sự cố minh họa, các công cụ chỉ ra đúng phần thời gian tăng thêm ở lời gọi tới `paymentservice`, thay vì quy cho `checkoutservice` (mục 3.5).

**Agent giảm phụ thuộc vào tín hiệu nổi bật nhất.** Trên Bank, agent phần lớn đối chiếu tín hiệu với triệu chứng trước khi kết luận, thay vì chọn ngay tín hiệu đứng đầu bảng xếp hạng (mục 1.3.3). Điều này có được nhờ ba yếu tố của thiết kế: agent tự điều tra theo quy trình SRE, không có nhận định viết sẵn hay luồng cố định; các thành phần không có trace, vốn là nơi lỗi thường bị bỏ qua, đã có tín hiệu riêng; và bước phản biện kiểm tra lại kết luận trên dữ liệu, chỉ ra được nhiều kết luận sai và hiếm khi làm hỏng kết luận đúng (mục 3.4.2).

**Áp dụng được cho nhiều hệ thống.** Bộ công cụ không phụ thuộc vào một hệ thống cụ thể: dữ liệu của mỗi hệ thống được chuẩn hóa về cùng các bảng chung, nên các công cụ chạy được mà không cần sửa đổi; một hệ thống mới chỉ cần một bộ chuyển đổi dữ liệu hoặc một cấu hình nguồn dữ liệu (mục 3.1.1).

## 4.3 Những điểm chưa tốt

**Một số loại lỗi vẫn khó nhận diện từ dữ liệu.** Các loại lỗi có triệu chứng gần nhau, như mất gói tin với trễ mạng, hoặc đầy dung lượng đĩa với ghi đĩa nhiều, làm yêu cầu chậm đi theo cùng một cách trên dữ liệu theo phút, và bộ công cụ chưa có cách tách chúng. Những lỗi không làm thay đổi tỉ lệ thành công hay thời gian phản hồi ở cổng vào, như một số lỗi dừng tiến trình hoặc lỗi tài nguyên, không để lại triệu chứng để agent bắt đầu điều tra, trong khi `baro` đề xuất quá nhiều biến động khác (mục 3.3.2, 3.3.4). Thời điểm lỗi cũng khó xác định chính xác: điểm thay đổi mà BOCPD tìm được thường lệch so với thời điểm lỗi, còn `onset` chỉ kiểm tra được thời điểm trên một thành phần đã bị nghi ngờ.

**Thành phần không có trace ở đầu và ở giữa đường đi vẫn khó quan sát.** Với thành phần nằm ở đầu đường đi của yêu cầu, như máy chủ web, lưu lượng tính từ log truy cập đã cho tín hiệu khi thành phần ngừng phục vụ, nhưng tín hiệu này mới được kiểm tra trên ít trường hợp. Thành phần nằm ở giữa đường đi, khiến trace bị tách thành hai phần rời nhau, chưa được xử lý (mục 3.3.4).

**Phạm vi sử dụng và cách đánh giá còn hạn chế.** Chế độ khắc phục phụ thuộc vào kết quả điều tra: khi nguyên nhân không được xác nhận trên hệ thống, sự cố chỉ được khắc phục sau khi agent điều tra lại với bằng chứng mới, nên thời gian khắc phục kéo dài thêm. Về đánh giá, các câu hỏi của Bank đều đã được dùng trong quá trình thiết kế, còn số câu hỏi đã chạy trên hệ thống mới còn ít. Cách chấm của OpenRCA chỉ xét đáp án cuối cùng, nên một câu trả lời có thể đúng nhãn nhưng sai lập luận, và ngược lại.
