# RCA Agent: Xác định nguyên nhân gốc sự cố trong hệ thống microservice từ dữ liệu giám sát

Nguyễn Ngọc Phát, Trần Văn Minh, Dương Đình Minh
Khoa Công nghệ Thông tin, Trường Đại học Công nghệ, ĐHQGHN
Hà Nội, Việt Nam

## TÓM TẮT

Khi một hệ thống gồm nhiều dịch vụ gặp sự cố, người vận hành cần xác định thành phần gây lỗi, thời điểm lỗi bắt đầu và lý do lỗi từ một khối lượng rất lớn dữ liệu giám sát gồm metric, trace và log. Trong một sự cố, nhiều thành phần đồng thời có biểu hiện bất thường, nhưng chỉ một hoặc một vài thành phần là nguyên nhân gốc; các biểu hiện còn lại là hệ quả lan truyền hoặc nhiễu đã tồn tại từ trước. Ngoài ra, thành phần gây lỗi có thể không tự ghi trace. Các mô hình ngôn ngữ lớn (LLM) hiện nay có đủ kiến thức để suy luận về sự cố, nhưng không thể đọc toàn bộ dữ liệu và dễ chọn biểu hiện bất thường nổi bật nhất làm kết luận.

Nhóm xây dựng một trợ lý điều tra sự cố, trong đó một agent dùng LLM tự điều tra theo phương pháp chẩn đoán sự cố của kỹ sư SRE, dựa trên kết quả của một bộ công cụ phân tích thống kê. Trợ lý còn có chế độ sửa trực tiếp, trong đó agent thao tác để khắc phục lỗi trên hệ thống đang chạy. Thiết kế dựa trên ba quyết định chính. Thứ nhất, các công cụ chỉ tính toán, đề xuất và kiểm tra, không đưa ra kết luận: BARO đề xuất các chuỗi metric cần kiểm tra, `onset` kiểm tra thời điểm bắt đầu bất thường, còn exclusive time phân biệt thành phần tự xử lý chậm với thành phần chỉ chậm do chờ phản hồi. Thứ hai, với thành phần không ghi span, trợ lý quan sát thành phần đó qua tên của nó được ghi trên span của thành phần gọi tới nó, và qua lưu lượng tính từ log của chính thành phần đó. Thứ ba, agent không bị ràng buộc vào một chuỗi bước cố định; khi được bật, một agent thứ hai chạy trong phiên riêng sẽ kiểm tra lại kết luận dựa trên chính dữ liệu.

Trên 96 câu hỏi thuộc hệ thống Bank của bộ dữ liệu OpenRCA, một phiên bản trước của agent, dùng Claude Sonnet 5.5, trả lời đúng 64 câu; phần lớn câu trả lời sai thuộc ba trường hợp: lỗi ở thành phần không có trace, nhầm lẫn giữa hai loại lỗi có triệu chứng gần nhau, và sai thời điểm. Trong một phép đo riêng không dùng LLM, với cách tính thử nghiệm ban đầu, exclusive time đưa thành phần gây lỗi lên vị trí đầu tiên ở 44 trong số 110 lỗi của cùng 96 câu hỏi, so với 12 lỗi khi xếp hạng bằng MicroRank theo bài báo gốc. Trong một thử nghiệm nhỏ trên Online Boutique, với bộ công cụ trước khi bổ sung tên thành phần được gọi, agent phản biện sửa đúng 4 trong 5 phiên trả lời sai, cả bốn đều có lỗi ở dịch vụ không có trace, nhưng làm câu trả lời cho một câu hỏi đối chứng chuyển từ đúng thành sai. Ba giới hạn còn lại là: thành phần không có trace nằm ở đầu đường đi của yêu cầu vẫn khó quan sát; agent vẫn khó phân biệt trễ mạng với mất gói tin; và thiết kế hiện tại chưa được đánh giá trên các câu hỏi không dùng trong quá trình lựa chọn thiết kế.

**Từ khóa:** phân tích nguyên nhân gốc, microservice, AIOps, mô hình ngôn ngữ lớn, OpenRCA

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

- **Bộ dữ liệu OpenRCA** [1], công bố tại hội nghị ICLR 2025, gồm các câu hỏi về những sự cố đã được ghi lại trên ba hệ thống Telecom, Bank và Market. Mỗi câu hỏi đi kèm metric, trace và log của khoảng thời gian xảy ra sự cố, cùng một đáp án. Nhóm sử dụng chủ yếu dữ liệu của hệ thống Bank.
- **Ba hệ thống mã nguồn mở theo kiến trúc microservice do nhóm tự vận hành:** Online Boutique [23], Sock Shop [35] và OpenTelemetry Demo [24]. Nhóm chủ động bơm lỗi vào các hệ thống này trong khi chúng đang hoạt động.

Dữ liệu của OpenRCA đã được ghi lại từ trước, nên agent chỉ đọc được dữ liệu, không thể kiểm tra giả thuyết trên hệ thống thật và không thể thao tác để khắc phục lỗi. Các hệ thống tự vận hành là môi trường thật để agent làm việc: agent điều tra sự cố trên hệ thống đang chạy hoặc trực tiếp sửa lỗi, còn nhóm biết chính xác lỗi nào đã được bơm, tại thành phần nào và vào thời điểm nào. Quy mô dữ liệu, cách chia tập, cách chấm điểm và cấu hình thử nghiệm được trình bày ở mục 4.1.

## 1.3 Khó khăn hiện tại

Các LLM hiện nay có đủ kiến thức để suy luận về một sự cố, nhưng việc xác định nguyên nhân gốc vẫn gặp ba trở ngại.

### 1.3.1 Dữ liệu có khối lượng lớn và chứa nhiều nhiễu

Khối lượng dữ liệu giám sát vượt xa giới hạn ngữ cảnh của mô hình, và ngay cả khi hệ thống hoạt động bình thường, dữ liệu vẫn chứa nhiều biến động bất thường. Riêng phần trace của một câu hỏi trên Bank, ứng với khoảng 14:30–15:00 ngày 4/3/2021, đã có 589.067 span. Khi biểu diễn dưới dạng văn bản, lượng dữ liệu này ước tính tương đương 26,7 triệu token, gấp khoảng 27 lần cửa sổ ngữ cảnh 1 triệu token của Claude Sonnet 5 và Sonnet 5.5, hai mô hình mà nhóm dùng cho agent điều tra. Việc lọc dữ liệu theo mức độ bất thường cũng không giải quyết được vấn đề. Khi chấm điểm bằng BARO [11], một phương pháp thống kê được giới thiệu ở chương 2, mỗi khoảng thời gian không có lỗi của Bank vẫn có từ 130 đến 330 chuỗi metric đạt điểm từ 3 trở lên, tức đạt ngưỡng được coi là đáng chú ý (mục 3.3.2). Vì vậy, dữ liệu cần được tóm tắt bằng công cụ, và việc lựa chọn phần dữ liệu cần phân tích phải được thực hiện trong quá trình điều tra, dựa trên những gì đã quan sát được.

### 1.3.2 Triệu chứng lan truyền và thành phần không có trace

Khi thời gian phản hồi của một thành phần tăng, các thành phần gọi tới nó cũng phản hồi chậm vì phải chờ, nên triệu chứng xuất hiện tại nhiều vị trí trong hệ thống. Nếu thành phần gây lỗi không tự ghi span, thành phần đó không có thao tác nào trong trace, và thành phần gọi tới nó dễ bị xác định nhầm là nguyên nhân. Trong thực tế, các hệ thống hiếm khi được gắn đầy đủ thư viện ghi trace: trên Online Boutique, 6 trong 11 thành phần không ghi span; trên Bank, các máy chủ web Apache, cơ sở dữ liệu MySQL và bộ nhớ đệm Redis cũng không ghi span. Một sự cố trên Online Boutique minh họa rõ vấn đề này. Khi mạng tới `paymentservice` bị mất gói tin, yêu cầu đặt hàng bị chậm, nhưng trong trace chỉ có span của `checkoutservice` và `frontend` tăng thời lượng, vì `paymentservice` không ghi span. Với bộ công cụ tại thời điểm đó, agent đã kết luận nhầm nguyên nhân nằm ở `checkoutservice` (mục 3.5).

### 1.3.3 Sai sót trong việc lựa chọn và diễn giải bằng chứng

Do không thể đọc toàn bộ dữ liệu, agent phải tự lựa chọn phần dữ liệu cần phân tích, và đây là bước dễ dẫn đến kết luận sai nhất. Khi được cung cấp công cụ phân tích, agent có xu hướng chọn ngay tín hiệu nổi bật nhất, tức tín hiệu đứng đầu bảng xếp hạng của một công cụ, làm kết luận, mà không kiểm chứng tín hiệu đó có thực sự là nguyên nhân của sự cố đang điều tra hay không. Trong 48 phiên điều tra trên Bank dùng cùng một mô hình, agent trả lời đúng 21 trên 23 phiên có nguyên nhân là tín hiệu nổi bật nhất, nhưng chỉ đúng 7 trên 25 phiên còn lại (mục 3.4.2). Một mô hình mạnh hơn không tự khắc phục được kiểu sai này: khi phân tích 1.675 lần chạy agent của năm mô hình trên OpenRCA, Kim và cộng sự [33] nhận thấy hai kiểu sai phổ biến nhất là diễn giải sai dữ liệu và khảo sát dữ liệu chưa đầy đủ; cả hai xuất hiện ở mọi mô hình, bất kể năng lực của mô hình.

## 1.4 Mục tiêu

Tóm lại, việc xác định nguyên nhân gốc vẫn khó vì dữ liệu có khối lượng lớn và chứa nhiều nhiễu, vì triệu chứng lan truyền ra xa thành phần gây lỗi trong khi thành phần đó có thể không ghi span, và vì agent dễ lựa chọn hoặc diễn giải sai bằng chứng. Do đó, vấn đề cốt lõi không chỉ nằm ở việc thiếu một mô hình mạnh hơn, mà ở việc *giúp agent tập trung vào đúng phần dữ liệu cần phân tích và kiểm tra lại kết luận của mình*.

Đề tài đặt ra các mục tiêu sau:

- Xây dựng một bộ công cụ phân tích để tính toán và tóm tắt dữ liệu thay cho LLM, có khả năng quan sát cả các thành phần không ghi span. Các công cụ so sánh dữ liệu với trạng thái bình thường của hệ thống nhưng không kết luận nguyên nhân, và áp dụng được cho mọi hệ thống có dữ liệu cùng định dạng.
- Dùng phương pháp chẩn đoán sự cố của kỹ sư SRE làm hướng dẫn để agent tự điều tra, không dùng chương trình để ràng buộc thứ tự gọi công cụ.
- Bổ sung một bước phản biện tùy chọn trong chế độ điều tra: một agent thứ hai, chạy trong phiên riêng, kiểm tra lại kết luận dựa trên chính dữ liệu trước khi agent điều tra đưa ra câu trả lời cuối cùng.
- Cho agent làm việc trực tiếp trên các hệ thống thử nghiệm đang chạy: điều tra các lỗi do nhóm bơm vào, và trong chế độ sửa trực tiếp, thao tác để khắc phục lỗi. Độ chính xác của agent được đánh giá chủ yếu trên bộ dữ liệu OpenRCA.

---

# CHƯƠNG 2: CÁC PHƯƠNG PHÁP HIỆN CÓ

## 2.1 Quy trình xử lý sự cố

Trong thực tế, quá trình xử lý sự cố thường gồm năm bước: (1) phát hiện sự cố, thường thông qua cảnh báo; (2) khoanh vùng phần hệ thống bị ảnh hưởng; (3) xác định nguyên nhân gốc; (4) khắc phục; và (5) rút kinh nghiệm sau sự cố. Các cách tiếp cận hiện nay khác nhau chủ yếu ở bước thứ ba. Các mục 2.2 đến 2.4 trình bày ba cách tiếp cận chính cho bước này: điều tra thủ công, các phương pháp thống kê trên dữ liệu giám sát và các phương pháp dùng LLM. Mục 2.5 nêu những khoảng trống mà các cách tiếp cận này còn để lại, cũng là những vấn đề mà thiết kế của nhóm hướng tới.

## 2.2 Điều tra thủ công

Khi một chỉ số vượt ngưỡng, hệ thống giám sát gửi cảnh báo; Prometheus [4] và Grafana [5] thường được dùng để giám sát metric, còn ELK [6] hoặc Loki [7] được dùng cho log. Sau đó, kỹ sư trực theo dõi các biểu đồ giám sát, đọc log và trace để tìm ra nguyên nhân. Sách Site Reliability Engineering của Google [8] mô tả quá trình này như một vòng lặp gồm các bước *Triage* (đánh giá mức độ nghiêm trọng của sự cố), *Examine* (xem xét dữ liệu), *Diagnose* (đưa ra giả thuyết), *Test* (kiểm tra giả thuyết) và *Treat* (khắc phục). Hai phương pháp thường dùng ở bước Examine là:

- **RED** [9]: với mỗi dịch vụ trên đường đi của yêu cầu, xem xét lưu lượng yêu cầu (Rate), số lỗi (Errors) và thời gian xử lý (Duration).
- **USE** [10]: với mỗi tài nguyên (CPU, bộ nhớ, đĩa, mạng) của mỗi thành phần, xem xét mức sử dụng (Utilisation), mức bão hòa (Saturation) và lỗi (Errors).

Cách làm này kiểm tra giả thuyết trước khi kết luận, nhưng phụ thuộc nhiều vào kinh nghiệm của kỹ sư trực, và kỹ sư không thể tự xem xét toàn bộ khối lượng dữ liệu rất lớn.

## 2.3 Các phương pháp thống kê trên dữ liệu giám sát

Nhóm phương pháp này tự động xếp hạng các thành phần hoặc các chỉ số theo khả năng là nguyên nhân, không dùng LLM, và thường được phân loại theo nguồn dữ liệu.

**Trên metric.** Cách đơn giản nhất là z-score: đo độ lệch của mỗi giá trị so với trung bình của một giai đoạn tham chiếu, tính theo số lần độ lệch chuẩn. BARO [11] dùng BOCPD [12], một thuật toán phát hiện điểm thay đổi trực tuyến theo phương pháp Bayes, để tìm thời điểm hệ thống chuyển trạng thái trên các chuỗi thời gian phản hồi và tỉ lệ lỗi. Sau đó, BARO chấm điểm mỗi chuỗi metric bằng |x − trung vị| / IQR, trong đó trung vị và IQR (khoảng tứ phân vị, tức hiệu giữa phân vị 75 và phân vị 25) được tính trên giai đoạn trước thời điểm đó, rồi xếp hạng các chuỗi theo điểm cao nhất.

**Trên trace.** TraceRCA [13] đánh dấu các trace bất thường, rồi tìm thành phần xuất hiện nhiều trong trace bất thường nhưng ít trong trace bình thường. MicroRank [14] chạy thuật toán PageRank cá nhân hóa trên đồ thị nối các thao tác với nhau theo quan hệ gọi và với các trace chứa chúng, riêng cho nhóm trace bất thường và nhóm trace bình thường, rồi kết hợp hai kết quả bằng một công thức phân tích phổ để xếp hạng. Các phương pháp phân tích đường găng như CRISP [15] tính phần thời gian mà mỗi span thực sự dùng để tự xử lý, gọi là exclusive time, để một dịch vụ chỉ đang chờ dịch vụ phía sau không bị tính là chậm.

**Kết hợp nhiều nguồn.** TORAI [25] dùng dữ liệu giám sát từ nhiều nguồn và không cần đồ thị gọi, nên có thể tìm nguyên nhân ở cả những dịch vụ không có trace, vốn không xuất hiện trong đồ thị gọi được dựng từ trace.

Các phương pháp này thường được đánh giá trên các bộ dữ liệu đánh giá như RCAEval [16], trong đó thời điểm bơm lỗi được cung cấp sẵn. Chúng chạy nhanh trên toàn bộ dữ liệu và cho kết quả có thể tái lập.

## 2.4 Các phương pháp dùng mô hình ngôn ngữ lớn

Gần đây, nhiều tổ chức bắt đầu dùng LLM để hỗ trợ xác định nguyên nhân gốc. Một số công ty lớn đã công bố hệ thống nội bộ theo hướng này, ví dụ RCACopilot của Microsoft [2] và hệ thống hỗ trợ điều tra sự cố của Meta [3]. Về phía nghiên cứu, OpenRCA [1] thử nghiệm cả cách cung cấp trực tiếp dữ liệu đã lọc cho LLM lẫn cách để một agent dùng LLM tự viết chương trình truy vấn dữ liệu. Cách tổ chức agent phổ biến là vòng lặp ReAct [17], trong đó mô hình luân phiên giữa suy luận và gọi công cụ. Các nền tảng đánh giá mới hơn như AIOpsLab [18] và SREGym [19] chạy agent trên hệ thống thật, cho phép agent chạy lệnh để kiểm tra và khắc phục lỗi, rồi đánh giá việc khắc phục dựa trên việc hệ thống có hồi phục hay không. Các nghiên cứu năm 2026 xem xét cả quá trình điều tra chứ không chỉ đáp án cuối cùng: Kim và cộng sự [33] phân loại các kiểu sai trong 1.675 lần chạy agent của năm mô hình trên OpenRCA, còn OpenRCA 2.0 [34] bổ sung cho mỗi câu hỏi thông tin về đường lan truyền từ nguyên nhân tới triệu chứng, để chấm điểm cả chuỗi lập luận của agent.

LLM có khả năng suy luận và giải thích bằng ngôn ngữ tự nhiên, đồng thời có sẵn kiến thức chung về hệ thống phần mềm. Tuy nhiên, LLM không thể nạp toàn bộ dữ liệu giám sát vào ngữ cảnh, và khó tự so sánh hoặc thống kê chính xác trên dữ liệu chủ yếu gồm số liệu và mã định danh.

## 2.5 Các khoảng trống và hướng xử lý của nhóm

Các cách tiếp cận trên còn để lại bốn khoảng trống. Bảng 2.1 tóm tắt hướng xử lý của nhóm cho từng khoảng trống.

**Giả định đã biết thời điểm lỗi.** Nhiều phương pháp thống kê được đánh giá khi thời điểm bơm lỗi đã được cung cấp sẵn: trong thí nghiệm của bài báo BARO, dữ liệu được cắt sẵn quanh thời điểm bơm lỗi, còn trong RCAEval [16], thời điểm này được truyền vào từ bên ngoài. Trong thực tế, cũng như trong OpenRCA, thời điểm lỗi là một trong các thông tin cần xác định. Khi chưa biết trước thời điểm lỗi, điểm thay đổi mà BOCPD tìm được trên các chuỗi thời gian phản hồi và tỉ lệ lỗi thường không trùng với thời điểm lỗi (mục 3.3.2).

**Phụ thuộc vào dữ liệu trace.** Các phương pháp xếp hạng theo thao tác trong trace, như TraceRCA và MicroRank, chỉ xếp hạng được các thành phần có span; thành phần không tự ghi span chỉ xuất hiện gián tiếp, trong span của thành phần gọi tới nó. Thời lượng span của thành phần gọi lại bao gồm cả thời gian chờ thành phần được gọi, nên triệu chứng lan ngược theo đường gọi tới mọi thành phần phía trước. Các phương pháp phân tích đường găng như CRISP tách được phần thời gian tự xử lý, nhưng cũng cần thành phần được gọi có ghi span. TORAI không cần đồ thị gọi nhưng phải phân cụm các thành phần; trên Bank, 14 máy là quá ít để phân cụm ổn định (mục 3.3.2).

**Bảng xếp hạng chưa phải là kết luận.** Kết quả của các phương pháp thống kê là một bảng xếp hạng các biến động bất thường; bảng này thường không cho biết vì sao lỗi xảy ra và diễn biến nào dẫn tới triệu chứng. Trong khi đó, khi được cung cấp công cụ, agent dùng LLM thường chọn ngay kết quả đứng đầu bảng xếp hạng làm kết luận, kể cả khi kết quả đó sai [20]. Việc ràng buộc agent theo một chuỗi bước cố định cũng không giải quyết được vấn đề: agent bị ràng buộc đạt kết quả thấp hơn agent được tự do điều tra, vì các bước cố định thường bỏ sót bằng chứng có tính quyết định [22].

**Thiếu bước kiểm chứng kết luận.** Kỹ sư kiểm tra lại giả thuyết trước khi kết luận, nhưng agent hiếm khi làm như vậy. Việc bổ sung chỉ dẫn vào lời nhắc chỉ giảm được một phần xu hướng tin tưởng công cụ quá mức, còn kiểm chứng độc lập trong một lượt riêng mang lại hiệu quả rõ hơn [21]. Khi mô hình tự rà soát lại câu trả lời mà không có phản hồi từ bên ngoài, kết quả không cải thiện, thậm chí có thể kém đi [29]; khi việc kiểm tra lại dựa trên công cụ bên ngoài, mô hình có thể tự sửa lỗi [30]. Ngoài ra, một đáp án đúng chưa chắc đi kèm một chuỗi lập luận đúng [34], nên kết luận cần kèm bằng chứng để người vận hành tự kiểm chứng.

**Bảng 2.1.** Các khoảng trống và hướng xử lý của nhóm

| Khoảng trống | Hướng xử lý của nhóm | Mục |
|---|---|---|
| Giả định đã biết thời điểm lỗi | Chỉ dùng BARO để đề xuất; thời điểm được kiểm tra trên các chuỗi của thành phần bị nghi ngờ bằng `onset` | 3.3.2 |
| Phụ thuộc vào dữ liệu trace | `exclusive` phân biệt thành phần tự xử lý chậm với thành phần chỉ chậm do chờ; trường `call_target` cùng hai công cụ `red` và `logs` giúp quan sát thành phần không ghi span | 3.3.3, 3.3.4 |
| Bảng xếp hạng chưa phải là kết luận | Công cụ không đưa ra kết luận; agent tự điều tra theo quy trình SRE, không theo chuỗi bước cố định | 3.3.1, 3.4.1 |
| Thiếu bước kiểm chứng kết luận | Agent phản biện kiểm tra lại kết luận bằng cùng bộ công cụ, trong một phiên riêng | 3.4.2 |

---

# CHƯƠNG 3: PHƯƠNG PHÁP CỦA NHÓM

Chương này trình bày trợ lý điều tra sự cố mà nhóm xây dựng để giải quyết các khoảng trống nêu ở mục 2.5. Mục 3.1 nêu đầu vào, đầu ra của trợ lý và cách các lớp của trợ lý phối hợp với nhau. Mục 3.2 mô tả dữ liệu mà các công cụ sử dụng. Mục 3.3 trình bày bộ công cụ và các quyết định xử lý dữ liệu; mỗi quyết định gồm vấn đề, cơ chế, ví dụ và giới hạn. Mục 3.4 trình bày agent điều tra, agent phản biện, chế độ sửa trực tiếp, cách lựa chọn mô hình và cách giảm chi phí token. Mục 3.5 minh họa cách các công cụ phối hợp trong một phiên điều tra. Mục 3.6 đối chiếu yêu cầu với thiết kế.

Các ví dụ trong chương được lấy từ cùng một sự cố do nhóm bơm vào hệ thống Online Boutique đang chạy, sau đây gọi là sự cố minh họa: từ 04:16 đến 04:24 ngày 27/11/2026, mạng tới `paymentservice` bị mất gói tin. Vì `paymentservice` không ghi span, sự cố này cho thấy cả những gì các công cụ quan sát được lẫn những gì chúng không quan sát được ở một thành phần không có trace.

Các số liệu trên hệ thống Bank dùng các tập câu hỏi được định nghĩa ở mục 4.1: toàn bộ 136 câu hỏi (154 lỗi, vì một câu hỏi có thể có nhiều lỗi); tập phát triển gồm 40 câu hỏi (44 lỗi), được nhóm sử dụng trong quá trình xây dựng công cụ; và tập kiểm tra gồm 96 câu hỏi còn lại (110 lỗi). Tập kiểm tra không được dùng để điều chỉnh công cụ hoặc lời nhắc theo từng câu hỏi, nhưng một số kết quả trên tập này đã được dùng để so sánh các phương án ở mục 3.3. Vì vậy, đánh giá độc lập ở chương 4 cần dùng các câu hỏi chưa được dùng làm căn cứ cho bất kỳ quyết định thiết kế nào trong chương này. Các thử nghiệm trong chương nhằm lựa chọn thiết kế, nên chương chỉ trình bày những kết quả cần cho từng quyết định.

## 3.1 Yêu cầu và kiến trúc tổng thể

### 3.1.1 Đầu vào, đầu ra và phạm vi

Người sử dụng trợ lý là người vận hành (kỹ sư trực). Trợ lý đọc dữ liệu giám sát mà hệ thống cần vận hành gửi về bộ thu thập OpenTelemetry [27], và dùng một LLM bên ngoài để suy luận. Trợ lý có hai chế độ làm việc, ứng với hai ca sử dụng UC1 và UC2 trong Hình 3.1; ca sử dụng UC3 là việc đưa một hệ thống mới vào sử dụng.

```mermaid
flowchart LR
  NV["Người vận hành"]
  subgraph TL["Trợ lý điều tra sự cố"]
    UC1(["UC1 Điều tra một sự cố"])
    UC2(["UC2 Sửa trực tiếp một sự cố đang diễn ra"])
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
  UC3 --- HT
```

**Hình 3.1.** Sơ đồ ca sử dụng

**Bảng 3.1.** Đầu vào và đầu ra của hai chế độ

| | Chế độ điều tra (UC1) | Chế độ sửa trực tiếp (UC2) |
|---|---|---|
| Đầu vào | Một câu hỏi, cảnh báo, phản ánh của người dùng hoặc yêu cầu viết báo cáo sau sự cố; có thể kèm hoặc không kèm khoảng thời gian | Một cảnh báo về sự cố đang diễn ra, kèm sự cho phép của người vận hành để agent thao tác trên hệ thống |
| Đối tượng làm việc của agent | Dữ liệu giám sát đã chuẩn hóa (mục 3.2), thông qua bộ công cụ (mục 3.3) | Hệ thống đang chạy, thông qua các lệnh Bash |
| Phạm vi thao tác | Chỉ đọc dữ liệu, không thay đổi hệ thống | Kiểm tra và thay đổi hệ thống, ví dụ khởi động lại một container |
| Đầu ra | Nguyên nhân, cơ chế dẫn từ nguyên nhân tới triệu chứng, bằng chứng và những điểm chưa chắc chắn; hoặc kết luận không quan sát thấy sự cố trong dữ liệu đã xem xét | Nguyên nhân, các thao tác đã thực hiện và bằng chứng hồi phục; mọi lệnh đã chạy đều được ghi lại |

**Phạm vi.** Trợ lý chỉ quan sát được những gì hệ thống ghi lại: một thành phần không có metric, trace và log nào sẽ nằm ngoài phạm vi quan sát. Để đưa một hệ thống mới vào sử dụng (UC3), người vận hành khai báo hai thông tin trong cấu hình: dịch vụ tiếp nhận yêu cầu của người dùng và các thành phần chạy kèm nhưng không thuộc hệ thống. Khi cần, cấu hình còn khai báo thêm ba thông tin: cách đọc chỉ số ở cổng vào từ log truy cập, nếu dịch vụ tiếp nhận yêu cầu không ghi span; thành phần mà mỗi nhóm metric thuộc về; và thành phần ứng với mỗi hệ quản trị cơ sở dữ liệu. Nếu hệ thống gửi dữ liệu theo OTLP, giao thức truyền dữ liệu giám sát chuẩn của OpenTelemetry, dữ liệu được chuẩn hóa về các bảng chung (mục 3.2) và các công cụ chạy được mà không cần sửa đổi; nếu hệ thống không ghi trace, các công cụ dựa trên trace sẽ không có kết quả. Cách chuẩn hóa này đã được kiểm tra trên Online Boutique, Sock Shop và OpenTelemetry Demo; nguồn dữ liệu không theo OTLP cần một bộ chuyển đổi riêng.

### 3.1.2 Kiến trúc và luồng xử lý

Trợ lý gồm ba lớp, sắp xếp theo đường đi của dữ liệu (Hình 3.2).

```mermaid
flowchart TB
  SYS["Hệ thống cần vận hành<br/>metric · trace · log"]
  U["Người vận hành"]
  subgraph D["Lớp dữ liệu"]
    C["Chuẩn hóa dữ liệu<br/>• đưa về các bảng dữ liệu chung<br/>• ghi tên thành phần được gọi cho thành phần không có trace"]
  end
  subgraph T["Lớp công cụ phân tích"]
    T1["Nhóm đọc dữ liệu<br/>overview · red · calls · series · logs"]
    T2["Nhóm phân tích<br/>baro · exclusive · traces · onset"]
  end
  subgraph A["Lớp agent"]
    A1["Agent điều tra"]
    A2["Agent phản biện<br/>(phiên riêng)"]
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
  A1 -.->|"chế độ sửa trực tiếp: lệnh Bash"| SYS
```

**Hình 3.2.** Kiến trúc tổng thể

- **Lớp dữ liệu** chuẩn hóa dữ liệu giám sát của mọi hệ thống về cùng bốn bảng, với cùng tên trường (mục 3.2).
- **Lớp công cụ phân tích** gồm chín công cụ. Mỗi công cụ đọc hoặc phân tích dữ liệu trong khoảng thời gian được yêu cầu, rồi trả về một bảng kết quả ngắn gọn dưới dạng văn bản (mục 3.3). Lớp này chỉ dựa vào bốn bảng chung, nên áp dụng được cho mọi hệ thống đã được chuẩn hóa dữ liệu.
- **Lớp agent** gồm agent điều tra và agent phản biện (mục 3.4).

Hai chế độ sử dụng các lớp này theo hai cách khác nhau:
- **Chế độ điều tra** dùng cả ba lớp. Agent chỉ tiếp cận dữ liệu thông qua kết quả của công cụ. Khi bước phản biện được bật, kết luận được agent phản biện kiểm tra lại.
- **Chế độ sửa trực tiếp** chỉ dùng lớp agent. Agent thao tác trực tiếp trên hệ thống đang chạy bằng các lệnh Bash, như đường nét đứt trong Hình 3.2; chế độ này chưa dùng bộ công cụ phân tích và không có bước phản biện (mục 3.4.3).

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
3. **Giá trị cộng dồn.** Một bộ đếm cộng dồn từ lúc container khởi động được chuyển thành tốc độ thay đổi: (giá trị sau − giá trị trước) / khoảng thời gian giữa hai lần đo. Nếu bộ đếm giảm, thường do container khởi động lại khiến bộ đếm bị đặt lại, điểm đo đó bị loại bỏ. Một metric dạng phân phối, tức metric ghi số lượng giá trị đo rơi vào từng khoảng, được chuyển thành hai chuỗi: giá trị trung bình và số lượng giá trị đo được giữa hai lần ghi liên tiếp.
4. **Lời gọi và thành phần được gọi.** Span loại `client` hoặc `producer` là một lời gọi sang thành phần khác. Với span `client`, tên thành phần được gọi được xác định như sau. Nếu cấu hình của hệ thống khai báo một thành phần cho hệ quản trị cơ sở dữ liệu ghi trên span (thuộc tính `db.system.name` hoặc `db.system`, ví dụ `redis`), tên được lấy theo khai báo đó; cách này giả định mỗi hệ quản trị ứng với đúng một thành phần. Nếu không có khai báo như vậy, tên được lấy từ thuộc tính `peer.service`, `server.address` hoặc `net.peer.name` của span, sau khi bỏ số cổng. Ở cách thứ hai, tên trùng với chính thành phần gọi hoặc với một thành phần được khai báo là không thuộc hệ thống bị bỏ qua; khi không có thuộc tính nào, trường `call_target` được để trống. Span `producer` hiện chưa được điền tên thành phần được gọi theo cách này. Nhờ trường này, một thành phần không ghi trace vẫn xuất hiện như một thành phần được gọi tới (mục 3.3.4). Ví dụ: span của `checkoutservice` ghi `net.peer.name = paymentservice`, nên `paymentservice` vẫn xuất hiện trong dữ liệu dù không ghi span nào.
5. **Chỉ số ở cổng vào.** Với OpenRCA, bảng này được lấy trực tiếp từ các chỉ số nghiệp vụ có sẵn trong dữ liệu. Với các hệ thống tự vận hành, số yêu cầu, tỉ lệ thành công và thời gian phản hồi trung bình của mỗi phút được tính từ các span loại `server` của dịch vụ tiếp nhận yêu cầu. Nếu dịch vụ này không ghi span, ba chỉ số được tính từ log truy cập của nó.
6. **Dữ liệu không thuộc hệ thống.** Dữ liệu của bộ thu thập, bộ tạo tải và thành phần dùng để bật lỗi (nếu có) bị loại bỏ, để agent không biết lỗi nào đang được bật.

## 3.3 Bộ công cụ và các quyết định xử lý dữ liệu

Mục 3.3.1 giới thiệu chín công cụ và các nguyên tắc chung. Các mục tiếp theo trình bày bốn quyết định xử lý dữ liệu, mỗi quyết định ứng với một vấn đề khiến agent chọn nhầm tín hiệu: nhiễu và thời điểm lỗi (mục 3.3.2), triệu chứng lan sang các thành phần gọi (mục 3.3.3), thành phần không có trace (mục 3.3.4), và ngưỡng xác định yêu cầu bất thường của MicroRank (mục 3.3.5).

### 3.3.1 Tổng quan bộ công cụ

Quy trình điều tra của agent (mục 3.4.1) gồm sáu bước dựa trên sách SRE của Google [8]: Triage, RED, USE, Diagnose, Test và Conclude. Bảng 3.3 giới thiệu chín công cụ theo câu hỏi mà mỗi công cụ trả lời, bước của quy trình mà công cụ thường được dùng, và khoảng tham chiếu mà công cụ dùng để so sánh. Một công cụ vẫn có thể được dùng ở bước khác.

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
| `onset` | Thành phần bị nghi ngờ có bất thường trước các thành phần gọi tới nó không | Test | 15 giá trị ngay trước mỗi điểm |

**Khoảng tham chiếu.** Trừ chế độ đếm dòng của `logs`, mỗi công cụ so sánh dữ liệu trong khoảng thời gian đang xét với một khoảng tham chiếu, được coi là trạng thái bình thường của hệ thống. Các công cụ đọc dữ liệu so sánh trực tiếp giá trị, số lượng hoặc giá trị trung bình; các công cụ phân tích dùng điểm lệch, phân vị hoặc mức lệch, như được nêu ở từng công cụ. Giả định này không phải lúc nào cũng đúng: nếu khoảng tham chiếu đã chứa sự cố hoặc tải thay đổi, các biến động được tính so với một trạng thái tham chiếu không còn bình thường.

*Điểm lệch* của một giá trị x là (x − trung vị) / IQR, trong đó trung vị và IQR (khoảng tứ phân vị) được tính trên khoảng tham chiếu. Điểm từ 3 trở lên được coi là đáng chú ý. Khi IQR dương nhưng rất nhỏ, như ở một chuỗi gần như không đổi, chỉ một thay đổi nhỏ cũng cho điểm rất cao (mục 3.3.2). Để tránh chia cho 0, BARO thay IQR bằng 1 khi IQR bằng 0; còn `exclusive` đặt giá trị tối thiểu của IQR là 1 ms, bằng độ phân giải của thời lượng, nên mọi IQR nhỏ hơn 1 ms được tính là 1 ms.

Ngoài ra, mọi công cụ tuân theo ba nguyên tắc:
- **Không công cụ nào kết luận nguyên nhân.** Các công cụ đọc dữ liệu trả về dữ liệu đã tổng hợp để agent tự diễn giải; các công cụ phân tích đánh dấu hoặc xếp hạng các biến động bất thường.
- **Mỗi lần gọi trả về một bảng kết quả ngắn gọn, tối đa 40.000 ký tự.** Các tham số lọc (mục 3.4.5) được áp dụng trước khi cắt kết quả, nên agent có thể dùng chúng để lấy đúng phần cần xem xét. Nếu kết quả vẫn dài hơn giới hạn, phần vượt quá bị cắt bỏ mà agent không được thông báo. Các bước tính trung gian không được trả về.
- **Mô tả của mỗi công cụ, cùng phần đầu kết quả của công cụ, nêu rõ công cụ tính gì và không quan sát được gì.**

Hai công cụ đọc dữ liệu không gắn với một quyết định riêng:
- **`overview`** trả lời câu hỏi đầu tiên của mọi cuộc điều tra: người dùng có bị ảnh hưởng không, và từ phút nào. Công cụ trả về ba phần: bảng chỉ số ở cổng vào theo từng phút (tỉ lệ thành công, thời gian phản hồi, số yêu cầu); danh sách các thành phần có metric hoặc log nhưng không có span (mục 3.3.4); và tóm tắt các chuỗi RED bất thường, gồm thành phần, chuỗi, khoảng phút bất thường và giá trị trước → sau. Phút đầu tiên mà chỉ số ở cổng vào cho thấy chất lượng phục vụ suy giảm, tức tỉ lệ thành công giảm hoặc thời gian phản hồi tăng, được dùng làm mốc thời gian sơ bộ của sự cố.
- **`series`** trả về các giá trị đo theo thời gian của các metric của một thành phần, kèm giá trị trung bình và độ lệch chuẩn trong khoảng tham chiếu. Agent dùng công cụ này để xem xét từng tài nguyên theo phương pháp USE [10]. Với các metric container do Docker thu thập, mức sử dụng gồm các metric như `container.cpu.usage.total.rate` hoặc `container.memory.usage.total`; mức bão hòa là thời gian bị giới hạn CPU, `container.cpu.throttling_data.throttled_time.rate`; lỗi là số gói tin mạng bị loại bỏ, `container.network.io.usage.rx_dropped{interface=eth0}.rate`.

Các công cụ còn lại được trình bày cùng với quyết định mà chúng phục vụ, ở các mục 3.3.2 đến 3.3.5.

### 3.3.2 Đề xuất chuỗi metric cần kiểm tra và xác định thời điểm bất thường

BARO được dùng để đề xuất các chuỗi cần kiểm tra, không dùng trực tiếp để kết luận nguyên nhân. Trong các khoảng thời gian bình thường của Bank, nhiều chuỗi vẫn đạt điểm lệch cao, nhất là các chuỗi gần như không đổi hoặc có đột biến ngắn. Vì vậy, agent phải đối chiếu các chuỗi được đề xuất với triệu chứng và với đường đi của yêu cầu. Khi đã nghi ngờ một thành phần, `onset` hỗ trợ kiểm tra thời điểm biến động trên các chuỗi liên quan; kết quả này cung cấp bằng chứng về thời gian, không tự chứng minh quan hệ nhân quả.

**Cơ chế của `baro`.** Công cụ triển khai BARO [11] theo ba bước:
1. Chạy BOCPD [12] trên các chuỗi thời gian phản hồi và tỉ lệ lỗi của dịch vụ để tìm điểm thay đổi.
2. Chấm điểm mỗi chuỗi metric bằng điểm lệch lớn nhất sau điểm thay đổi, so với các phút trước đó.
3. Trả về điểm thay đổi và 20 chuỗi có điểm cao nhất; mỗi dòng kết quả gồm điểm, phút đầu tiên sau điểm thay đổi mà chuỗi đạt điểm 3, trung vị trước điểm thay đổi và giá trị cao nhất. Khi không tìm thấy điểm thay đổi, công cụ ghi rõ điều đó, rồi chấm điểm các chuỗi từ đầu khoảng thời gian, so với một giờ ngay trước khoảng này.

Công cụ giữ nguyên gói phần mềm do nhóm tác giả BARO công bố và chấm điểm một chiều như mặc định của gói, để kết quả khớp với mã nguồn của tác giả; cách chấm điểm hai chiều mô tả trong bài báo là một tùy chọn.

**Lý do chỉ dùng BARO để đề xuất.** Ngay cả khi hệ thống hoạt động bình thường, dữ liệu vẫn chứa nhiều biến động: trong các khoảng thời gian không có lỗi của Bank, mỗi khoảng có từ 130 đến 330 chuỗi metric đạt điểm từ 3 trở lên. Nhiễu xuất hiện dưới ba dạng:
- **Chuỗi gần như không đổi.** IQR gần bằng 0, nên chỉ một thay đổi nhỏ cũng cho điểm rất cao. Ví dụ: một chuỗi thay đổi từ 58,09 lên 58,13 triệu byte đạt 33.760 điểm.
- **Đột biến ngắn.** Một nhân CPU của `apache01` đạt 100% trong một phút cũng đủ để chuỗi đó đứng đầu bảng xếp hạng. Ở câu hỏi bank-001, trong 5 trên 7 lần chạy, agent kết luận nguyên nhân dựa trên một đợt tăng ngắn của một nhân CPU trên `IG01`.
- **Tăng dần bình thường.** Bộ nhớ của `IG02` tăng 0,02–0,09 MB mỗi phút khi hệ thống hoạt động bình thường. Nếu chỉ xét giá trị, chuỗi này giống một lỗi rò rỉ bộ nhớ thật, như trường hợp bộ nhớ của `MG02` tăng 18–30 MB mỗi phút.

BARO chịu ảnh hưởng mạnh của nhiễu vì bốn lý do:
1. **Điểm thay đổi thường không trùng với thời điểm lỗi.** BOCPD chỉ xét các chuỗi thời gian phản hồi và tỉ lệ lỗi, rồi lấy điểm thay đổi đầu tiên. Nhiều lỗi không làm các chuỗi này thay đổi, và nếu trong khoảng thời gian đang xét có một sự cố khác xảy ra trước, BOCPD sẽ lấy thời điểm của sự cố đó. Trên toàn bộ 136 câu hỏi của Bank, điểm thay đổi chỉ lệch không quá 60 giây so với thời điểm lỗi ở 24% số câu hỏi, và ở 47% số câu hỏi, điểm thay đổi trùng với đầu khoảng thời gian.
2. **Chấm điểm theo một giá trị đơn lẻ.** Điểm của một chuỗi chỉ phụ thuộc vào điểm lệch lớn nhất, nên một đột biến kéo dài một phút và một lỗi kéo dài nhiều phút, nếu có cùng điểm lệch lớn nhất, sẽ nhận cùng một điểm. Ở câu hỏi bank-114, một đợt đọc ghi đĩa ngắn của `Tomcat02` đạt 284 điểm, cao hơn mức tăng CPU của chính máy đó từ 26% lên 76% trong 5 phút (245 điểm).
3. **So sánh theo mức giá trị, không theo tốc độ thay đổi.** BARO không phân biệt được chuỗi tăng dần do lỗi với chuỗi tăng dần bình thường, vì hai chuỗi này chỉ khác nhau ở tốc độ tăng.
4. **Gói phần mềm khác với mô tả trong bài báo.** Gói chỉ chấm điểm theo chiều tăng, trong khi bài báo dùng giá trị tuyệt đối. Gói cũng bỏ qua các chuỗi không đổi trước điểm thay đổi, nên một chuỗi như số kết nối FIN-WAIT tăng từ 0 lên 59 không bao giờ được chấm điểm; agent kiểm tra các chuỗi như vậy bằng `onset` hoặc `series` trên thành phần bị nghi ngờ.

Nhóm đã thử bốn hướng để BARO tự tách được lỗi khỏi nhiễu (Bảng 3.4), nhưng không hướng nào thành công. Điều còn thiếu là ngữ cảnh để xác định biến động nào là lỗi, chứ không phải một công thức khác; việc đối chiếu ngữ cảnh này do agent thực hiện.

**Bảng 3.4.** Các hướng đã thử để BARO tự tách lỗi khỏi nhiễu

| Hướng đã thử | Kết quả |
|---|---|
| Thay đổi công thức tính điểm: đặt giá trị tối thiểu cho IQR, hoặc thay IQR bằng độ lệch tuyệt đối trung vị (MAD) | Không công thức nào tách được lỗi khỏi nhiễu |
| Bổ sung cho BARO các chuỗi về lượng log, số span và thời lượng span | Các chuỗi mới bị lấn át: lượng log giảm từ vài trăm dòng xuống 0 chỉ đạt vài điểm, trong khi các metric gần như không đổi đạt hàng nghìn điểm |
| Dùng TORAI [25]: phân cụm các thành phần theo vectơ mức lệch bằng mô hình hỗn hợp Gauss, rồi tìm nguyên nhân trong từng cụm | Trên Bank, phép phân cụm chỉ có 14 điểm dữ liệu, ứng với 14 máy, quá ít để ước lượng các cụm một cách ổn định |
| Lấy điểm thay đổi từ một quy tắc cảnh báo theo ngưỡng trên chỉ số dịch vụ, dựa trên SLO (mục tiêu mức dịch vụ) | Hiếm khi trùng thời điểm lỗi, và còn cảnh báo cả trong các khoảng bình thường, vì thời gian phản hồi tăng theo tải |

**Cơ chế của `onset`.** Thời điểm lỗi được tìm trên các chuỗi của thành phần bị nghi ngờ, thay cho một điểm thay đổi chung cho toàn hệ thống. Cách làm này phù hợp với cách OpenRCA [1] xác định nhãn: nhãn là thời điểm bơm lỗi, và bộ dữ liệu chỉ giữ lại những câu hỏi mà thời điểm này trùng với điểm đầu tiên của một đoạn bất thường trên metric của thành phần gây lỗi. Lỗi lan truyền từ thành phần được gọi sang thành phần gọi, nên nếu X là nguyên nhân thì bất thường trên các chuỗi của X thường bắt đầu không muộn hơn bất thường tại các thành phần gọi tới X. Công cụ thực hiện bốn bước:
1. Lấy mọi chuỗi theo phút của thành phần: metric, exclusive time, thời lượng span và lưu lượng RED.
2. So sánh mỗi giá trị với tối đa 15 giá trị ngay trước nó (cần ít nhất 8 giá trị), rồi xếp giá trị đó vào một trong bốn mức: bình thường, `moderate` (lệch nhẹ), `warning` (lệch) và `critical` (lệch mạnh). Mức được tính bằng z-score với các ngưỡng 1,5, 2 và 3 độ lệch chuẩn; khi một giá trị chiếm ít nhất một nửa số giá trị dùng để so sánh, mức được tính bằng phân vị thay cho z-score. Nếu trước khoảng đang xét, chuỗi không giảm lần nào và có ít nhất một lần tăng, như một bộ đếm cộng dồn, công cụ xét mức tăng giữa hai giá trị liên tiếp thay cho giá trị gốc.
3. Coi một đợt bất thường là ít nhất 2 giá trị liên tiếp từ mức `warning` trở lên, cùng được so với các giá trị đứng trước giá trị đầu tiên của đợt, rồi lùi điểm bắt đầu qua các giá trị liên tiếp từ mức `moderate` trở lên nằm ngay trước đợt đó, vì điểm phát hiện được thường nằm giữa sự cố chứ không nằm ở đầu.
4. Thực hiện tương tự với thời lượng span của các thành phần gọi tới X, rồi đánh dấu những thành phần gọi bắt đầu bất thường sớm hơn X quá 60 giây.

Kết quả gồm các chuỗi bất thường của thành phần, sắp xếp theo thời điểm bắt đầu bất thường, và các thành phần gọi kèm thời điểm bắt đầu bất thường của chúng. Công cụ đo thời điểm phát hiện được bất thường trên từng chuỗi, không phải thời điểm lỗi phát sinh, nên đây là phép kiểm tra tính tương thích về thời gian ở độ phân giải một phút, không phải bằng chứng nhân quả. Nếu không thành phần gọi nào bị đánh dấu, thứ tự thời gian phù hợp với giả thuyết X là nguyên nhân. Nếu có, đó là dấu hiệu cần kiểm tra thêm chứ không tự động bác bỏ giả thuyết, vì bất thường trên chuỗi của X có thể được phát hiện muộn hơn do khác đại lượng đo hoặc độ nhạy. Hai thành phần bất thường trong cùng một phút được coi là không xác định được thứ tự.

**Lý do chỉ dùng `onset` để kiểm tra, không dùng để tìm kiếm.** Nhóm đã thử áp dụng cách tính của `onset` cho toàn bộ dữ liệu, trên cả tập phát triển và tập kiểm tra; các tỉ lệ dưới đây được tính theo từng lỗi:
- **Tìm thời điểm,** khi đã biết đúng thành phần gây lỗi nhưng xét mọi chuỗi của thành phần đó: thời điểm tìm được lệch không quá 60 giây so với nhãn ở 20% số lỗi của tập phát triển và 25% số lỗi của tập kiểm tra. Phép đo này khác điều kiện với phép đo BOCPD ở trên, vì đã biết đúng thành phần và được tính theo lỗi chứ không theo câu hỏi, nên hai tỉ lệ không so sánh trực tiếp được. Kết quả cho thấy ngay cả khi biết đúng thành phần, việc xét mọi chuỗi của thành phần vẫn cho thời điểm sai ở phần lớn số lỗi.
- **Tìm thành phần gây lỗi:** một lỗi được tính là tìm đúng nếu thành phần gây lỗi nằm trong n vị trí đầu của bảng xếp hạng, với n là số lỗi của câu hỏi. Theo tiêu chí này, cách tính của `onset` đạt 11% (tập phát triển) và 7% (tập kiểm tra), so với 48% và 36% của `exclusive` trong cùng lần đo. Nguyên nhân vẫn là các chuỗi gần như không đổi hoặc tăng dần luôn chiếm các vị trí đầu bảng.
- **Khi chỉ xét đúng chuỗi ứng với loại lỗi trên đúng thành phần,** thời điểm tìm được chênh lệch 0–2 phút so với nhãn. Ở câu hỏi bank-114, chuỗi `processing` (mục 3.3.3) của `Tomcat02` lệch 2 phút, vượt quá dung sai 60 giây; các chuỗi thời gian xử lý và số luồng đang bận của máy này lệch 0 phút. Ở câu hỏi bank-018, chuỗi `network in` của `Tomcat01` lệch 0 phút.

**Ví dụ.** Trong sự cố minh họa, điểm thay đổi của `baro` là 04:21, muộn hơn thời điểm triệu chứng bắt đầu (04:16), nên agent không dùng điểm này làm thời điểm sự cố. Khi đã nghi ngờ `paymentservice`, `onset` cho thấy chuỗi `network in` của thành phần này bất thường từ 04:16, cùng phút với `checkoutservice`, nên thứ tự thời gian không mâu thuẫn với giả thuyết (bước Diagnose và Test của Bảng 3.6).

**Giới hạn.** Bảng xếp hạng của `baro` vẫn chứa nhiều nhiễu, nên đề xuất của công cụ chỉ hữu ích khi agent đối chiếu với triệu chứng. `onset` chỉ kiểm tra được thứ tự thời gian ở độ phân giải một phút, và chỉ trên một thành phần đã bị nghi ngờ.

### 3.3.3 Phân biệt thời gian tự xử lý với thời gian chờ

**Vấn đề.** Thời lượng span của thành phần gọi bao gồm cả thời gian chờ thành phần được gọi. Vì vậy, khi thời gian phản hồi của một thành phần tăng, thời lượng span của mọi thành phần gọi tới nó, trực tiếp hoặc gián tiếp, cũng tăng theo, và riêng thời lượng span không cho biết thành phần nào gây ra sự cố. Khi xếp hạng bằng MicroRank theo bài báo gốc, vốn dựa trên các yêu cầu chậm, thành phần gây lỗi chỉ đứng đầu ở 12 trong 110 lỗi của tập kiểm tra.

**Quyết định.** Công cụ `exclusive` tính exclusive time theo CRISP [15]: trừ thời gian chờ khỏi thời lượng của mỗi thành phần, nên một thành phần gọi chỉ chậm do chờ phản hồi không còn bị coi là chậm. Trước đó, nhóm đã thử đưa thời gian tự xử lý vào MicroRank làm trọng số: trên cùng 110 lỗi, số lỗi có thành phần gây lỗi đứng đầu tăng từ 12 lên 23, nhưng cách này khác với bài báo MicroRank, nên thời gian tự xử lý được tách thành một công cụ riêng, chấm điểm theo từng phút.

**Cơ chế.** Công cụ tách thời gian của mỗi thành phần thành hai đại lượng:
- `processing` = thời lượng span của thành phần − tổng thời lượng các span con của nó (các lời gọi mà thành phần gửi đi), tức phần thời gian thành phần tự xử lý;
- `network in` = thời lượng lời gọi của thành phần gọi − thời lượng span phục vụ của thành phần, tức phần thời lượng lời gọi không nằm trong span phục vụ: thời gian truyền trên mạng theo cả hai chiều và thời gian chờ trước khi thành phần bắt đầu xử lý.

Ví dụ, một yêu cầu đi qua chuỗi A → B → C. Nếu C tự xử lý chậm thêm 500 ms, thời lượng span của cả A, B và C đều tăng 500 ms, nhưng chỉ `processing` của C thay đổi. Nếu đường mạng tới B chậm thêm 300 ms, chỉ `network in` của B thay đổi. Công cụ trả về các chuỗi theo phút có điểm lệch từ 3 trở lên so với giờ tham chiếu, chỉ xét chiều tăng; mỗi dòng kết quả gồm thành phần, đại lượng (`processing` hoặc `network in`), giá trị tham chiếu → giá trị cao nhất, điểm và khoảng phút bất thường. `processing` tăng nghĩa là thành phần tự xử lý chậm; `network in` tăng nghĩa là phần thời gian ngoài xử lý của thành phần tăng, thường do mạng hoặc hàng đợi giữa thành phần gọi và thành phần đó. Một thành phần gọi có thời lượng tăng chỉ do chờ lời gọi tới thành phần phía sau sẽ không có chuỗi nào bất thường.

CRISP [15] dựng đường găng của mỗi yêu cầu. Trên Bank, chỉ khoảng 4% span có các span con chạy chồng lên nhau, nên nhóm dùng phép trừ đơn giản làm phép gần đúng thay cho việc dựng đường găng; ảnh hưởng của các span chồng nhau tới thứ hạng chưa được đo riêng. Mỗi thời lượng là hiệu của hai thời điểm đo trên cùng một máy, nên phép trừ các thời lượng không bị ảnh hưởng bởi độ lệch đồng hồ giữa các máy.

**Hiệu quả.** Khi đề xuất công cụ, nhóm kiểm tra tính khả thi bằng một chương trình riêng trên tập kiểm tra của Bank, không dùng LLM. Cách tính trong lần kiểm tra này thuộc phiên bản thử nghiệm ban đầu, khác với cách tính của công cụ hiện tại, nên số liệu không so sánh trực tiếp được với lần đo ở mục 3.3.2:
- Với lỗi mạng ở thành phần có trace, thành phần gây lỗi đứng đầu ở 32/35 lỗi, và thời điểm bắt đầu tăng lệch không quá 60 giây so với thời điểm lỗi ở 29/35 lỗi.
- Trên toàn bộ 110 lỗi, thành phần gây lỗi đứng đầu ở 44 lỗi, so với 12 lỗi khi dùng MicroRank theo bài báo gốc.

**Ví dụ.** Trong sự cố minh họa, `exclusive` chỉ ghi nhận một chuỗi bất thường là `network in` của `paymentservice`, dù thời lượng span của `checkoutservice` cũng tăng: `checkoutservice` chỉ chậm do chờ lời gọi tới `paymentservice` (bước Test của Bảng 3.6). Vì `paymentservice` không ghi span, đại lượng này bao gồm cả thời gian truyền trên mạng lẫn thời gian `paymentservice` tự xử lý (điều kiện thứ hai dưới đây).

**Giới hạn.** Phép trừ đòi hỏi hai điều kiện:
- **Các lời gọi con chạy tuần tự.** Khi các lời gọi con chạy song song, tổng thời lượng của chúng lớn hơn thời gian chờ thực tế, nên `processing` bị tính thấp hơn thực tế; kết quả âm được tính là 0.
- **Thành phần được gọi có ghi span.** Nếu không, toàn bộ thời lượng lời gọi được tính là `network in` của thành phần được gọi. Khi đó, `network in` bao gồm cả thời gian thành phần đó tự xử lý, và công cụ không phân biệt được mạng chậm với thành phần tự xử lý chậm.

Ngoài ra, `exclusive` không thay thế được BARO đối với lỗi tài nguyên: chỉ 5/15 lỗi CPU và 6/26 lỗi đĩa hoặc bộ nhớ có thành phần gây lỗi đứng đầu, vì các lỗi này thường không làm yêu cầu chậm đi.

### 3.3.4 Quan sát các thành phần không ghi span

**Vấn đề.** Thành phần không có trace là thành phần không tự ghi span. Trong trace, thành phần này chỉ xuất hiện gián tiếp, qua span `client` của thành phần gọi, nếu span đó ghi tên nó trong thuộc tính `peer.service` hoặc `server.address` [31]; các hệ thống giám sát hiệu năng ứng dụng (APM) gọi những thành phần được nhận diện theo cách này là dịch vụ suy ra (inferred service) [32]. Trong thực tế, các hệ thống hiếm khi được gắn đầy đủ thư viện ghi trace:
- Phần mềm hạ tầng như máy chủ web, bộ cân bằng tải, cơ sở dữ liệu hoặc bộ nhớ đệm thường không ghi span. Trên Bank, các máy chủ web Apache, cơ sở dữ liệu MySQL và bộ nhớ đệm Redis không có span nào.
- Một số dịch vụ không gắn được thư viện ghi trace. Trên Online Boutique phiên bản 0.10.3, `currencyservice` và `paymentservice` gặp lỗi khi bật chức năng ghi trace, nên phải chạy mà không ghi trace. Tổng cộng, 6 trong 11 thành phần của Online Boutique không ghi span.

Hình 3.4 thể hiện đường đi của một yêu cầu đặt hàng trên Online Boutique; các thành phần có viền nét đứt không ghi span.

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

Giả sử mạng tới `paymentservice` gặp lỗi. Bảng 3.5 minh họa những gì trace ghi lại.

**Bảng 3.5.** Thời lượng được trace ghi lại cho một yêu cầu đặt hàng (số liệu minh họa)

| Span | Khi hệ thống bình thường | Khi mạng tới `paymentservice` gặp lỗi |
|---|---|---|
| `frontend` xử lý yêu cầu | 12 ms | 210 ms |
| `checkoutservice` xử lý yêu cầu | 10 ms | 208 ms |
| `checkoutservice` gọi `paymentservice` | 2 ms | 200 ms |
| `paymentservice` xử lý lời gọi | không có span | không có span |

Phần thời gian tăng thêm nằm ở lời gọi tới `paymentservice`, nhưng trong trace chỉ thể hiện ở các span của `checkoutservice` và `frontend`. Trong các thành phần có span, `checkoutservice` là thành phần gần `paymentservice` nhất trên đường gọi, nên agent dễ xác định nhầm nguyên nhân là `checkoutservice`. Điều này đã xảy ra trong sự cố minh họa, khi bộ công cụ chưa có các cải tiến trình bày dưới đây (mục 3.5).

Ảnh hưởng tới việc xác định nguyên nhân phụ thuộc vào vị trí của thành phần trên đường đi của yêu cầu:
- **Ở cuối đường đi** (cơ sở dữ liệu, bộ nhớ đệm, `paymentservice`): thời gian của thành phần được tính vào span `client` của thành phần gọi, như dòng thứ ba của Bảng 3.5, nên thành phần gọi dễ bị coi là nguyên nhân.
- **Ở giữa đường đi:** nếu thành phần không chuyển tiếp ngữ cảnh trace, trace bị tách thành hai trace rời nhau, và quan hệ gọi giữa phần trước và phần sau bị mất.
- **Ở đầu đường đi** (máy chủ web Apache trên Bank): không span nào chứa thời gian của thành phần, kể cả độ trễ mạng giữa nó và thành phần kế tiếp; chỉ còn metric và log của chính thành phần đó.

Khi tên của thành phần không được ghi trên span của thành phần gọi, các công cụ dựa trên trace không thể đưa thành phần đó vào danh sách nghi ngờ. Khi dùng bốn mô hình để trả lời cùng 12 câu hỏi của Bank (mục 4.2.2), có 5 câu hỏi mà mọi mô hình đều trả lời sai. Nhóm kiểm tra lại dữ liệu của 5 câu hỏi này: 4 câu có lỗi mạng ở máy chủ web Apache, thành phần nằm ở đầu đường đi, không có span nào và chỉ có 3 metric liên quan tới mạng (số kết nối FIN-WAIT, CLOSE-WAIT và tổng số kết nối TCP). Ở cả 4 câu, các mô hình đều xác định nhầm nguyên nhân là các thành phần phía sau, như các máy thuộc nhóm IG, MG hoặc container `dockerB1`.

Log cũng hiếm khi trực tiếp chỉ ra nguyên nhân. Trên Bank, chỉ 5 trong 154 lỗi làm xuất hiện thêm một loại dòng log mới, hoặc làm tăng số lượng một loại dòng log, tại thành phần gây lỗi; ở đây, loại dòng log là nhóm các dòng giống nhau sau khi bỏ các giá trị số. Như vậy, việc tìm dòng log báo lỗi hiếm khi dẫn tới nguyên nhân.

**Quyết định.** Bộ công cụ hỗ trợ quan sát thành phần không có trace khi thành phần nằm ở cuối hoặc ở đầu đường đi, chưa hỗ trợ trường hợp nằm ở giữa, và sử dụng log theo cách khác với việc tìm dòng báo lỗi:
- **Ở cuối đường đi:** trường `call_target` (mục 3.2, biến đổi 4) được dùng trong `calls` và `exclusive`; `traces` vẫn không xếp hạng được thành phần đó, vì nó không có thao tác nào trong trace.
- **Ở đầu đường đi:** `red` tính lưu lượng và lỗi từ log của chính thành phần, còn `overview` liệt kê các thành phần không có span để agent biết cần xem xét chúng qua log và metric.
- **Ở giữa đường đi:** phương pháp chưa xử lý trường hợp trace bị tách đôi. Trong dữ liệu của nhóm chưa xuất hiện trường hợp này, vì các thành phần không có trace đều nằm ở đầu hoặc ở cuối đường đi.
- **Đối với log:** `red` đếm số dòng log mỗi phút như một chuỗi lưu lượng, nên lượng log giảm mạnh cũng là một tín hiệu; còn `logs` cho phép agent trích một giá trị số trong dòng log, ví dụ thời gian xử lý, để tính trung vị và phân vị 95 theo phút.

**Cơ chế.**
- **`calls`** liệt kê các cặp thành phần gọi → thành phần được gọi, với số lời gọi và thời lượng trung bình của lời gọi, so với giờ tham chiếu. Một lời gọi là một span của thành phần gọi có span con nằm trên thành phần khác, hoặc một span có ghi `call_target` khi thành phần được gọi không ghi span. Trường `call_target` chỉ được dùng khi span không có span con nào trên thành phần khác, nên một lời gọi không bị đếm theo cả hai cách. Thời lượng của lời gọi là thời lượng của chính span đó, tính từ lúc gửi lời gọi tới lúc nhận phản hồi, không phải thời gian xử lý của toàn bộ thành phần gọi. Thời lượng lời gọi tăng cho biết phần chậm nằm giữa hai thành phần nào. Số lời gọi giảm mạnh chỉ cho biết lưu lượng giữa hai thành phần đã giảm; để biết yêu cầu có tới được thành phần được gọi hay không, cần thêm bằng chứng như span lỗi.
- **`red`** trả về các chuỗi lưu lượng, lỗi và thời lượng theo từng phút, theo phương pháp RED [9], cho mọi thành phần hoặc cho một thành phần được chỉ định. Các chuỗi được giữ riêng theo nguồn: số dòng log, số dòng log mang mã HTTP 5xx, số span, số span lỗi và thời lượng span trung bình. Những phút thuộc một đợt tăng hoặc giảm, xác định theo cùng quy tắc của `onset` (mục 3.3.2), được đánh dấu tăng (↑) hoặc giảm (↓). Số dòng log chỉ phản ánh lưu lượng khi mỗi yêu cầu ghi đúng một dòng, như trong log truy cập của máy chủ web.
- **`logs`** trả về số dòng log mỗi phút và một số dòng mẫu của một thành phần. Agent cũng có thể chỉ định một giá trị số trong dòng log bằng một biểu thức chính quy; khi đó, công cụ trả về trung vị và phân vị 95 của giá trị đó theo từng phút. Ví dụ, dòng log truy cập `GET /login 200 22.695 ms` của Sock Shop chứa thời gian xử lý của yêu cầu; biểu thức `([0-9.]+) ms` trích ra giá trị này, để agent xác định thời gian xử lý tại thành phần đó có tăng hay không.

**Ví dụ.**
- **Ở cuối đường đi:** trong sự cố minh họa, lời gọi `checkoutservice → paymentservice` xuất hiện trong `calls` và `exclusive` dù `paymentservice` không ghi span (bước RED và Test của Bảng 3.6).
- **Ở đầu đường đi:** ở câu hỏi bank-025, `red` cho thấy số dòng log truy cập của `apache01` giảm từ 370 xuống 4 dòng mỗi phút, trong khi số dòng log truy cập của `apache02` tăng từ 397 lên 720 dòng mỗi phút: `apache01` gần như ngừng phục vụ và `apache02` tiếp nhận phần tải đó.

**Giới hạn.** `red` không phát hiện được lỗi tài nguyên khi yêu cầu vẫn được xử lý bình thường, ví dụ đĩa đầy hoặc mức sử dụng CPU cao. Trong sự cố minh họa, lượng log của `paymentservice` không thay đổi; lỗi chỉ thể hiện qua lời gọi từ `checkoutservice`.

### 3.3.5 Điều chỉnh định nghĩa yêu cầu bất thường của MicroRank

**Vấn đề.** Theo công thức 1 của bài báo MicroRank [14], một yêu cầu bị coi là bất thường khi thời lượng của nó vượt tổng các giá trị μ + 1,5σ của mọi span trong yêu cầu, với μ và σ là trung bình và độ lệch chuẩn thời lượng của thao tác ứng với từng span. Vì các span lồng nhau, tổng này tính lặp thời gian của các span con, nên ngưỡng cao hơn thời gian phản hồi thực tế hàng trăm lần. Ở 70 trong 136 câu hỏi của Bank, không yêu cầu nào trong khoảng thời gian của câu hỏi bị coi là bất thường, khiến bảng xếp hạng không còn ý nghĩa. Mã nguồn của tác giả cũng khác với bài báo ở ngưỡng (công thức 1) và trọng số (công thức 7, 8).

**Quyết định.** Nhóm triển khai lại MicroRank đúng theo bài báo, kèm một kiểm thử tái hiện ví dụ trong bài báo, và chỉ thay đổi định nghĩa yêu cầu bất thường.

**Cơ chế.** `traces` xếp hạng các thành phần theo mức độ xuất hiện trong các yêu cầu bất thường, qua bốn bước:
1. Chia các yêu cầu thành hai nhóm. Hai yêu cầu được coi là cùng dạng khi có cùng cây thao tác: cùng các thao tác, mỗi thao tác là một thành phần ở vai trò phục vụ hoặc gọi ra, với cùng quan hệ cha–con. Thời lượng của một yêu cầu là thời lượng của span dài nhất trong trace. Một yêu cầu là bất thường nếu thời lượng của nó vượt phân vị 99 thời lượng của các yêu cầu cùng dạng trong giờ tham chiếu, hoặc nếu nó có một span gọi không có span con, trong khi loại lời gọi đó thường có span con ở thành phần được gọi. Phân vị 99 riêng của một dạng chỉ được dùng khi dạng đó có từ 100 yêu cầu trở lên trong giờ tham chiếu; nếu ít hơn, công cụ dùng phân vị 99 của mọi yêu cầu. Tiêu chí thiếu span chỉ áp dụng cho loại lời gọi xuất hiện trong ít nhất 100 yêu cầu của giờ tham chiếu, và trong ít nhất 99% số yêu cầu đó, lời gọi đều có span con. Tiêu chí này giả định trace được thu thập đầy đủ, nên span bị mất trong quá trình thu thập cũng bị tính là lời gọi thất bại. Các yêu cầu còn lại là bình thường.
2. Dựng đồ thị gồm hai loại cạnh: cạnh nối mỗi yêu cầu với các thao tác mà yêu cầu đó đi qua, và cạnh nối mỗi thao tác với các thao tác mà nó gọi.
3. Chạy PageRank cá nhân hóa trên đồ thị, một lần cho mỗi nhóm, để mỗi thao tác có một điểm trong nhóm bất thường và một điểm trong nhóm bình thường.
4. Kết hợp hai điểm bằng công thức Ochiai có trọng số (công thức 8 của bài báo). Với mỗi thao tác o, gọi F và P là điểm PageRank của o trong nhóm bất thường và nhóm bình thường; N_ef và N_ep là số yêu cầu bất thường và bình thường có chứa o; N_f là tổng số yêu cầu bất thường. Khi đó:

   O_ef = F · N_ef,  O_nf = F · (N_f − N_ef),  O_ep = P · N_ep

   Ochiai(o) = O_ef / √[(O_ef + O_ep) × (O_ef + O_nf)]

   Điểm của một thành phần là điểm cao nhất trong các thao tác của thành phần đó.

Thành phần có điểm cao là thành phần xuất hiện nhiều trong các yêu cầu bất thường so với trong các yêu cầu bình thường, sau khi đã tính theo trọng số PageRank. Công thức đối chiếu mức độ xuất hiện giữa hai nhóm; một thành phần xuất hiện trong mọi yêu cầu vẫn có điểm khác 0 và vẫn có thể có thứ hạng cao, nên agent cần kiểm tra thêm trước khi coi thành phần đó là nguyên nhân. Công cụ chỉ xếp hạng khi có cả yêu cầu bất thường lẫn yêu cầu bình thường; nếu thiếu một trong hai nhóm, hoặc thiếu dữ liệu trong giờ tham chiếu, công cụ báo không có kết quả.

**Giới hạn.** MicroRank chỉ xếp hạng các thành phần có trace. Vì ngưỡng là phân vị 99 của giờ tham chiếu, ngay cả khi hệ thống hoạt động bình thường, một số yêu cầu vẫn có thể vượt ngưỡng và bị coi là bất thường; khi đó, công cụ vẫn trả về một bảng xếp hạng dù không có lỗi. Trong sự cố minh họa, `emailservice` đứng đầu dù không phải thành phần gây lỗi, còn `paymentservice` không có trong bảng.

## 3.4 Thiết kế agent

### 3.4.1 Agent điều tra

Agent điều tra nhận ba đầu vào: câu hỏi hoặc cảnh báo của người vận hành, danh sách công cụ kèm mô tả, và một quy trình điều tra. Quy trình do nhóm xây dựng dựa trên vòng lặp Triage – Examine – Diagnose – Test – Treat trong sách SRE của Google [8] (mục 2.2): bước Examine được tách thành hai bước RED và USE, và có thêm bước Conclude để viết kết luận. Quy trình gồm sáu bước:
1. *Triage:* xác định triệu chứng, mức độ nghiêm trọng và thời điểm bắt đầu.
2. *RED, từ trên xuống* [9]: với từng thành phần trên đường đi của yêu cầu, xem xét lưu lượng, lỗi và thời lượng.
3. *USE, từ dưới lên* [10]: với từng tài nguyên (CPU, bộ nhớ, đĩa, mạng) của mọi thành phần, xem xét mức sử dụng, mức bão hòa và lỗi.
4. *Diagnose:* liệt kê các nguyên nhân có thể giải thích những gì đã quan sát.
5. *Test:* chọn công cụ để phân biệt các nguyên nhân đó với nhau.
6. *Conclude:* nêu nguyên nhân, cơ chế dẫn tới triệu chứng, bằng chứng và những điểm chưa chắc chắn.

Bước Treat chỉ được dùng trong chế độ sửa trực tiếp (mục 3.4.3). Quy trình là một phương pháp, không phải thứ tự bắt buộc: agent có thể lặp lại, bỏ qua hoặc quay lại một bước. Lời nhắc của agent chỉ gồm câu hỏi, một câu giới thiệu công cụ và sáu bước trên.

Mỗi lần gọi công cụ, agent phải chỉ định khoảng thời gian cần xem xét; khi dùng `batch`, một khoảng thời gian chung được áp dụng cho các lời gọi con không tự chỉ định. Một câu hỏi không kèm khoảng thời gian thường vẫn nêu mốc thời gian bằng ngôn ngữ tự nhiên, ví dụ "sáng ngày 26/11, người dùng phản ánh trang giỏ hàng chậm" hoặc "cảnh báo lúc 06:28"; agent dựa vào mốc đó để chọn khoảng thời gian, rồi mở rộng hoặc thu hẹp để tìm thời điểm xuất hiện triệu chứng. Agent tự quyết định khi nào đã đủ bằng chứng để kết luận. Phần điều tra kết thúc khi agent viết kết luận, hoặc khi số lượt gọi mô hình đạt giới hạn đã cấu hình; trong trường hợp sau, agent vẫn được yêu cầu nêu đáp án dựa trên những gì đã kiểm tra. Nếu bước phản biện được bật và đã có kết luận, kết luận được chuyển cho agent phản biện (mục 3.4.2); cuối cùng, agent điều tra trình bày đáp án theo một định dạng thống nhất để ghi nhận và chấm điểm. Nếu đã kiểm tra mà không phát hiện dấu hiệu sự cố, agent kết luận không quan sát thấy sự cố trong dữ liệu đã xem xét, kèm những gì đã kiểm tra; kết luận này khác với việc khẳng định hệ thống không có sự cố.

**Lý do không dùng luồng cố định hoặc nhận định viết sẵn.** Ban đầu, chương trình điều khiển việc điều tra theo một chuỗi bước cố định: tóm tắt triệu chứng, chạy BARO và MicroRank, lập danh sách thành phần nghi ngờ, thu thập bằng chứng; LLM chỉ chọn đáp án trong danh sách đó. Khi rà soát các câu trả lời sai, nhóm nhận thấy ở khoảng 44% số lỗi trong các câu này, dữ liệu cung cấp cho LLM đã thiếu thành phần đúng, thiếu bằng chứng phù hợp hoặc sai khoảng thời gian. Các nhận định viết sẵn đưa vào lời nhắc cũng gây ra thiên kiến mỏ neo, tức agent ưu tiên một cách giải thích có sẵn dù dữ liệu hiện tại chưa xác nhận:
- Chỉ dẫn "tìm thành phần thay đổi đầu tiên" khiến agent chọn biểu hiện bất thường sớm nhất, kể cả biểu hiện đã có từ trước sự cố.
- Hồ sơ hệ thống viết sẵn chứa những nhận định như "`Tomcat02` luôn thực hiện thu hồi bộ nhớ (GC) với cường độ cao", và agent áp dụng các nhận định này như quy tắc, kể cả khi biểu hiện đó thuộc về một sự cố đang diễn ra.

Vì vậy, agent tự chọn công cụ, thứ tự gọi và khoảng thời gian, còn lời nhắc không chứa quy tắc kết luận hoặc nhận định viết sẵn về một hệ thống hoặc một thành phần cụ thể. Nghiên cứu [22] cũng cho thấy agent bị ràng buộc theo chuỗi bước cố định đạt kết quả thấp hơn agent được tự do điều tra.

### 3.4.2 Agent phản biện

**Vấn đề.** Số liệu ở mục 1.3.3 được rút ra từ việc phân tích 57 phiên điều tra trên Bank, dùng cùng một mô hình. Vì phân tích này đánh giá khả năng xác định đúng sự cố, nhóm loại ra 9 phiên chỉ sai ở nhãn lý do do nhầm giữa hai loại lỗi mạng có triệu chứng rất gần nhau; còn lại 48 phiên. Một phiên được tính là đúng khi mọi trường được hỏi đều đúng. Tín hiệu nổi bật nhất là tín hiệu đứng đầu một bảng xếp hạng của BARO, exclusive time hoặc MicroRank. Trong 18 trên 20 phiên trả lời sai, nguyên nhân không phải là tín hiệu nổi bật nhất. Agent không thiếu dữ liệu: ở 6 phiên, agent đã truy vấn đúng thành phần gây lỗi nhưng vẫn xác định một thành phần khác là nguyên nhân. Vấn đề nằm ở việc agent chọn ngay tín hiệu nổi bật nhất làm kết luận, mà không kiểm chứng tín hiệu đó có thực sự là nguyên nhân của sự cố đang điều tra hay không. Các thay đổi về cách diễn đạt mà nhóm đã thử không khắc phục được kiểu sai này: khi cho `baro` thông báo rõ là không tìm thấy điểm thay đổi, thay vì ngầm lấy đầu khoảng thời gian làm mốc, kết quả chỉ thay đổi ở 2 trong 14 câu hỏi. Các nghiên cứu [20, 21] cũng cho thấy việc bổ sung chỉ dẫn vào lời nhắc chỉ giảm được một phần xu hướng tin tưởng công cụ quá mức, còn kiểm chứng độc lập trong một lượt riêng mang lại hiệu quả rõ hơn.

**Quyết định.** Các nghiên cứu về khả năng tự sửa lỗi của LLM chỉ ra điều kiện để việc kiểm tra lại có ích: khi mô hình tự rà soát lại câu trả lời mà không có phản hồi từ bên ngoài, kết quả không cải thiện, thậm chí có thể kém đi [29]; khi việc kiểm tra lại dựa trên công cụ bên ngoài, mô hình có thể tự sửa lỗi [30]. Vì vậy, agent phản biện kiểm tra lại kết luận dựa trên chính dữ liệu, thông qua cùng bộ công cụ, chứ không chỉ đọc lại lập luận.

**Cơ chế.** Sau khi agent điều tra đưa ra kết luận, agent phản biện kiểm tra lại kết luận đó trên dữ liệu:
- **Chạy trong một phiên riêng.** Agent phản biện không dùng chung ngữ cảnh với agent điều tra, nhưng được đọc lập luận của agent điều tra để kiểm tra từng bước. Agent phản biện độc lập về phiên làm việc, nhưng không độc lập với lập luận đã có.
- **Đầu vào:** câu hỏi ban đầu; phần giải thích mà agent điều tra đã viết; các lần gọi công cụ của agent điều tra theo đúng thứ tự, gồm tên công cụ, tham số và lý do gọi; và kết luận. Agent phản biện không nhận kết quả công cụ mà agent điều tra đã đọc; khi cần dữ liệu, agent phản biện tự gọi lại cùng bộ công cụ.
- **Nội dung kiểm tra:** mỗi bước suy luận, theo đúng thứ tự đã nêu, có phù hợp với dữ liệu không; có bằng chứng nào mâu thuẫn với kết luận không; có cách giải thích nào phù hợp với triệu chứng hơn không.
- **Đầu ra:** mở đầu bằng `UPHELD` (giữ nguyên) hoặc `REFUTED` (bác bỏ), kèm lý do. Nếu bác bỏ, agent phản biện nêu cách giải thích mà nó cho là phù hợp với dữ liệu hơn.
- **Chỉ một vòng:** ý kiến phản biện được gửi lại agent điều tra đúng một lần. Agent điều tra xem xét, kiểm tra thêm bằng công cụ nếu cần, rồi đưa ra kết luận cuối cùng; quyền quyết định thuộc về agent điều tra.

**Hiệu quả.** Các lần chạy thử dùng Claude Sonnet 5.5 cho agent điều tra và gpt-6.1-sol cho agent phản biện, và đều dùng bộ công cụ trước khi có trường `call_target`. Vì vậy, các kết quả này là cơ sở để thiết kế bước phản biện, chưa phải bằng chứng về hiệu quả của phản biện với bộ công cụ hiện tại:
- **Trên 10 câu hỏi của OpenRCA mà nhóm đã tiếp xúc trong quá trình phát triển (9 câu hỏi của Bank, 1 câu hỏi của Telecom):** phản biện chuyển 3 câu từ sai thành đúng, không câu đúng nào thành sai, và 7 câu không đổi kết quả. Agent phản biện bác bỏ 7/10 kết luận, trong đó có 2 kết luận vốn đúng; agent điều tra đã giữ lại hai kết luận này.
- **Trên 11 phiên của Online Boutique:** sau phản biện, 4 phiên chuyển từ sai thành đúng, 5 phiên đúng giữ nguyên, 1 phiên sai giữ nguyên, và 1 phiên chuyển từ đúng thành sai. Phiên chuyển từ đúng thành sai ứng với một câu hỏi đối chứng, trong đó hệ thống không có lỗi: trước phản biện, agent kết luận đúng là không có sự cố; sau phản biện, agent nêu thêm hai sự cố tại các thời điểm lân cận, trong đó một sự cố được xác định sai thành phần. Cả 4 phiên được sửa đều có lỗi ở dịch vụ không có trace, trong đó có sự cố minh họa. Ở một phiên khác, agent phản biện bác bỏ một kết luận đúng, nhưng agent điều tra vẫn giữ được kết luận đó.

**Ví dụ.** Xét một phiên có lỗi trễ mạng ở `shippingservice`, cũng là một dịch vụ không có trace. Agent điều tra xác định đúng triệu chứng qua log truy cập của `frontend`, đọc bằng `logs`: trung vị thời gian xử lý của `GET /cart` tăng khoảng 300 ms, của `/cart/checkout` tăng khoảng 630 ms, còn thời gian xử lý các yêu cầu tới trang sản phẩm không thay đổi. Tuy nhiên, agent điều tra kết luận rằng chưa xác định được thành phần gây ra sự cố. Agent phản biện tự kiểm tra lại bằng `logs` và tìm thêm ba bằng chứng:
- `POST /cart`, tức thao tác ghi vào giỏ hàng, vẫn chỉ mất 1–2 ms, nên không ghi nhận độ chậm khi ghi vào giỏ hàng;
- log của `shippingservice` ghi thời điểm nhận và hoàn tất từng yêu cầu: trong sự cố, trung vị thời gian xử lý là 34 micro giây, so với 42 micro giây khi bình thường, nên chính `shippingservice` không xử lý chậm;
- log của `checkoutservice` cho thấy mỗi lần thanh toán có hai lần gọi `shippingservice`, để lấy báo giá và để tạo đơn gửi hàng, và thời gian chờ sau mỗi lần gọi khoảng 300 ms, so với 3–15 ms khi bình thường.

Từ đó, agent phản biện bác bỏ kết luận và đề xuất cách giải thích khác: mỗi lời gọi tới `shippingservice` bị trễ thêm khoảng 300 ms, và phần trễ này nằm ngoài thời gian xử lý của dịch vụ đó. Agent điều tra kiểm tra lại các bằng chứng này rồi sửa kết luận: bước thanh toán gọi `shippingservice` hai lần nên chậm thêm khoảng 650 ms. Giả thuyết `GET /cart` gọi `shippingservice` một lần nên chậm thêm khoảng 300 ms phù hợp với mức tăng đo được, nhưng chưa được kiểm chứng độc lập.

**Lý do phản biện là bước tùy chọn.** Từ các kết quả trên, có ba lý do:
- **Lợi ích tập trung ở các thành phần mà agent điều tra chưa quan sát được,** chủ yếu là thành phần không có trace; lợi ích trên các loại lỗi nói chung chưa được xác định.
- **Agent phản biện cũng có thể sai.** Agent phản biện bác bỏ cả kết luận đúng, và ở câu hỏi đối chứng đã làm câu trả lời chuyển từ đúng thành sai. Chất lượng cuối cùng phụ thuộc vào việc agent điều tra giữ được kết luận đúng.
- **Phản biện tốn thêm một phiên.** Chi phí mỗi câu hỏi ước tính tăng 1,5–2 lần. Theo [29], để đánh giá đúng một bước kiểm tra lại, cần so sánh với cách làm không có bước đó ở cùng mức chi phí.

Vì vậy, hiệu quả của phản biện cần được đánh giá trên các câu hỏi chưa được dùng làm căn cứ lựa chọn thiết kế, so sánh giữa có và không có phản biện với cùng một mô hình, và đếm đủ bốn trường hợp: sai thành đúng, đúng thành sai, đúng giữ nguyên, sai giữ nguyên. Nhóm dự kiến trình bày đánh giá này ở chương 4.

### 3.4.3 Chế độ sửa trực tiếp

Trong chế độ này, sự cố đang diễn ra trên hệ thống thật. Agent nhận cảnh báo của người vận hành, ví dụ "người dùng báo hệ thống có vấn đề", cùng một công cụ chạy lệnh Bash trên máy chủ đang chạy hệ thống: agent gửi một lệnh, nhận lại kết quả mà lệnh in ra, và có thể chạy nhiều lệnh liên tiếp. Agent kiểm tra và thay đổi hệ thống trực tiếp như một kỹ sư trực, ví dụ kiểm tra trạng thái container hoặc gửi thử yêu cầu. Không có công cụ nào được viết riêng cho chế độ này. Quy trình ở mục 3.4.1 có thêm bước *Treat* trước bước kết luận: thay đổi hệ thống để loại bỏ nguyên nhân, rồi kiểm tra lại để xác nhận triệu chứng đã hết. Báo cáo cuối cùng gồm nguyên nhân được xác định, các thao tác đã thực hiện, bằng chứng kiểm tra và trạng thái hồi phục quan sát được. Mọi lệnh agent đã chạy đều được ghi lại để người vận hành rà soát lại.

**Giới hạn.** Chế độ này chưa dùng bộ công cụ phân tích và chưa có bước phản biện, vì dữ liệu giám sát hiện chỉ được chuẩn hóa theo lô, sau khi một phiên thu thập kết thúc; chưa có quy trình chuẩn hóa liên tục cho hệ thống đang chạy.

### 3.4.4 Lựa chọn mô hình cho phần suy luận

**Vấn đề.** Với cùng bộ công cụ, các mô hình 4–7 tỉ tham số chạy cục bộ (qwen2.5-7B, qwen3-4B) bộc lộ đồng thời nhiều hạn chế:
- thiếu kiến thức về JVM, TCP và Linux;
- diễn giải bảng số liệu thiếu chính xác, chỉ chú ý tới giá trị lớn nhất;
- quên thông tin trong ngữ cảnh dài, ví dụ câu hỏi ghi năm 2021 nhưng mô hình trả lời năm 2024 hoặc 2025;
- lặp lại cùng một chuỗi lời gọi công cụ ở mọi câu hỏi đã thử;
- sai định dạng câu trả lời.

Nếu dùng chương trình để đảm nhận thay các bước điều tra, như luồng cố định ở mục 3.4.1, bằng chứng đưa cho mô hình lại bị thiếu.

**Quyết định.** Nhóm dùng mô hình lớn cho phần suy luận và giao phần tính toán cho công cụ; các thử nghiệm của nhóm dùng Claude Sonnet 5 và Sonnet 5.5 cho agent điều tra (mục 4.1.3). Để quyết định có cần sửa công cụ hay không, nhóm tách sai sót do mô hình khỏi sai sót do công cụ bằng cách dùng nhiều mô hình để trả lời cùng các câu hỏi (kết quả ở mục 4.2.2):
- **Với các câu mà mọi mô hình đều trả lời sai,** nhóm kiểm tra lại dữ liệu để tìm bằng chứng còn thiếu. Đây là cách nhóm phát hiện điểm mù của các thành phần không có trace, và là căn cứ để bổ sung `red` và trường `call_target` (mục 3.3.4).
- **Với các câu mà một số mô hình trả lời đúng và một số mô hình trả lời sai,** ít nhất một mô hình đã tìm ra đáp án với cùng dữ liệu và công cụ. Nhóm chưa kiểm tra chuỗi bằng chứng trong các lời giải đúng đó, nên đây là các câu cần phân tích thêm trước khi sửa công cụ.

Nhóm chỉ sửa công cụ khi đã chỉ ra được bằng chứng mà công cụ không quan sát được, và không bổ sung chỉ dẫn riêng vào lời nhắc để khắc phục hạn chế của một mô hình cụ thể. Vì kết quả phụ thuộc vào mô hình, mọi phép so sánh giữa các cách làm phải dùng cùng một mô hình; nếu không, không thể tách ảnh hưởng của mô hình khỏi ảnh hưởng của cách làm.

### 3.4.5 Giảm chi phí token khi gọi nhiều công cụ

**Vấn đề.** Sau mỗi lần gọi công cụ, mô hình phải đọc lại toàn bộ ngữ cảnh, gồm lời nhắc và mọi kết quả công cụ trước đó. Vì vậy, chi phí tăng nhanh hơn số lần gọi (số liệu ở mục 4.2.3).

**Quyết định.** Nhóm bổ sung một công cụ gộp và ba tham số lọc; công cụ gộp và các tham số này không phân tích dữ liệu, nên không thuộc chín công cụ ở mục 3.3:
- **`batch`** chạy tối đa 20 lời gọi công cụ trong một lượt và trả về lần lượt kết quả của từng lời gọi.
- **`filter`, `head`, `tail`** là các tham số của từng lời gọi công cụ điều tra, kể cả từng lời gọi con trong `batch`, dùng để cắt kết quả theo dòng: giữ các dòng chứa một chuỗi ký tự, hoặc giữ một số dòng đầu hoặc cuối.

Việc gộp nhiều lời gọi công cụ vào một lượt làm giảm số lần mô hình phải đọc lại ngữ cảnh, còn các tham số lọc giúp agent chỉ đưa vào ngữ cảnh phần kết quả cần thiết. Chi phí không giảm theo đúng tỉ lệ với số lượt, vì kết quả gộp của nhiều công cụ khá dài.

## 3.5 Minh họa cách phối hợp công cụ

Mục này trình bày phần điều tra trong luồng ở Hình 3.3 (bước 2 và 3) trên sự cố minh họa; một lần phản biện thực tế được trình bày ở mục 3.4.2. Người vận hành hỏi: "Từ 04:00 đến 04:30 ngày 27/11, hệ thống có sự cố gì?". Trong Bảng 3.6, cột "Kết quả của công cụ" là kết quả thực tế khi chạy công cụ trên dữ liệu của sự cố. Các cột còn lại do nhóm viết để minh họa cách agent sử dụng mỗi kết quả; đây không phải bản ghi của một phiên chạy thực tế.

**Bảng 3.6.** Một phiên điều tra mẫu cho sự cố mất gói tin trên mạng tới `paymentservice`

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

Phiên mẫu dùng phiên bản hiện tại của bộ công cụ. Trước khi có trường `call_target` (mục 3.3.4), lời gọi `checkoutservice → paymentservice` không xuất hiện trong `calls` và `exclusive`. Trong một phiên chạy thực tế với bộ công cụ tại thời điểm đó, agent điều tra kết luận nguyên nhân nằm ở `checkoutservice`; agent phản biện bác bỏ kết luận này, và sau phản biện, câu trả lời được sửa thành `paymentservice` (mục 3.4.2).

## 3.6 Đối chiếu yêu cầu với thiết kế

<!-- TODO: viết sau. -->

---

# CHƯƠNG 4: KIỂM NGHIỆM THỰC TẾ

## 4.1 Dữ liệu, cách chấm điểm và cấu hình thử nghiệm

### 4.1.1 Bộ dữ liệu OpenRCA

OpenRCA [1] được thiết kế để đánh giá khả năng xác định nguyên nhân gốc của các LLM. Các đặc điểm chính được tóm tắt trong Bảng 4.1.

**Bảng 4.1.** Đặc điểm của bộ dữ liệu OpenRCA

| Đặc điểm | Mô tả |
|---|---|
| Quy mô | 335 câu hỏi về sự cố, thuộc 3 hệ thống: Telecom, Bank và Market |
| Dung lượng | 68,5 GB dữ liệu giám sát |
| Loại dữ liệu | Metric, trace và log |
| Nội dung mỗi câu hỏi | Câu hỏi về một khoảng thời gian 30 phút, kèm đáp án đúng |
| Phạm vi sử dụng trong đề tài | Chủ yếu là Bank (136 câu hỏi thuộc 9 ngày; dữ liệu giám sát gồm 10 ngày); với Telecom và Market, nhóm mới thử nghiệm agent trên một phần số câu hỏi |

Mỗi câu hỏi yêu cầu xác định một hoặc nhiều trường trong ba trường: thành phần gây lỗi, thời điểm bắt đầu lỗi và lý do lỗi. Thời điểm được phép lệch tối đa 60 giây; thành phần và lý do phải khớp chính xác với danh sách đáp án. Một câu trả lời chỉ được tính là đúng khi mọi trường được hỏi đều đúng. Số nguyên nhân trong câu trả lời phải bằng số lỗi của câu hỏi, và các nguyên nhân được ghép với các lỗi theo cách ghép cho nhiều trường đúng nhất. Bộ chấm điểm của nhóm tái hiện đúng cách chấm này; trên 136 câu hỏi của Bank, kết quả chấm trùng với bộ chấm gốc của OpenRCA ở cả 136 câu.

Với Bank, nhóm chia 136 câu hỏi thành tập phát triển gồm 40 câu của hai ngày 9/3 và 25/3/2021, được sử dụng trong quá trình xây dựng công cụ, và tập kiểm tra gồm 96 câu của bảy ngày còn lại. Tập kiểm tra không được dùng để điều chỉnh công cụ hoặc lời nhắc theo từng câu hỏi, nhưng một số kết quả trên tập này đã được dùng để so sánh các phương án thiết kế ở chương 3.

Trong hệ thống Bank, không phải thành phần nào cũng có đủ ba loại dữ liệu. Các máy thuộc nhóm IG, Tomcat, MG và các container Docker có ghi span, còn các máy chủ web Apache (`apache01`, `apache02`), cơ sở dữ liệu MySQL (`Mysql01`, `Mysql02`) và bộ nhớ đệm Redis (`Redis01`, `Redis02`) thì không. Thời gian xử lý của MySQL và Redis chỉ xuất hiện gián tiếp, trong span của các thành phần gọi tới chúng; Apache là điểm tiếp nhận yêu cầu và không được thành phần nào gọi tới, nên không xuất hiện trong span nào. Với các thành phần này, metric và log của chính thành phần là nguồn bằng chứng trực tiếp.

### 4.1.2 Các hệ thống được thử nghiệm

Ba hệ thống trong Bảng 4.2 chạy liên tục cùng một bộ tạo tải, và gửi metric, trace và log về bộ thu thập OpenTelemetry [27].

**Bảng 4.2.** Các hệ thống được thử nghiệm

| Hệ thống | Quy mô | Cách bơm lỗi |
|---|---|---|
| Online Boutique [23] (Google, v0.10.3) | 11 dịch vụ và bộ tạo tải | dừng hoặc tạm dừng container; trễ mạng, mất gói tin (`tc netem`); giới hạn CPU |
| Sock Shop [35] (Weaveworks) | 14 dịch vụ và bộ tạo tải | tương tự Online Boutique |
| OpenTelemetry Demo [24] (3.1.0) | khoảng 20 container | các cờ lỗi có sẵn của OpenTelemetry Demo |

Mỗi lần bơm lỗi, bộ bơm lỗi ghi lại thành phần, loại lỗi và thời điểm, nên nhóm biết chính xác nguyên nhân để đối chiếu với kết luận của agent. Với Online Boutique và Sock Shop, lỗi được tạo từ bên ngoài thông qua Docker, nên không dịch vụ nào của hệ thống biết lỗi đang được bơm. Với OpenTelemetry Demo, lỗi được bật bằng cờ có sẵn trong chính hệ thống, nên dữ liệu của dịch vụ quản lý cờ `flagd` được loại bỏ, để agent chỉ quan sát được triệu chứng mà không biết cờ nào đang bật.

### 4.1.3 Cấu hình thử nghiệm

Bảng 4.3 liệt kê mô hình dùng trong từng phép đo của báo cáo. Mọi phép so sánh giữa các cách làm dùng cùng một mô hình (mục 3.4.4). Claude Sonnet 5 và Sonnet 5.5 đều có cửa sổ ngữ cảnh 1 triệu token.

**Bảng 4.3.** Mô hình dùng trong từng phép đo

| Phép đo | Agent điều tra | Agent phản biện |
|---|---|---|
| Phiên bản ngày 19/11 trên tập kiểm tra (mục 4.2.1) | Claude Sonnet 5.5 | không có |
| Thử nghiệm phản biện trên 10 câu hỏi OpenRCA và 11 phiên Online Boutique (mục 3.4.2) | Claude Sonnet 5.5 | gpt-6.1-sol |
| Ảnh hưởng của mô hình đến kết quả điều tra (mục 4.2.2) | Claude Sonnet 5, Sonnet 5.5, gpt-6.1-terra, gpt-5.6-terra | không có |
| Chi phí token trên câu hỏi bank-001 (mục 4.2.3) | Claude Sonnet 5 | không có |

## 4.2 Kết quả thử nghiệm

### 4.2.1 Kết quả của phiên bản ngày 19/11 trên tập kiểm tra

Trên 96 câu hỏi thuộc tập kiểm tra của Bank, phiên bản ngày 19/11/2026 của agent, dùng Claude Sonnet 5.5, trả lời đúng 64 câu, trong đó đúng 8 trên 12 câu hỏi yêu cầu xác định đồng thời cả thành phần, thời điểm và lý do. Phiên bản này khác thiết kế ở chương 3 ở các điểm sau:
- agent phải ghi giả thuyết vào một sổ riêng, và chỉ được nộp đáp án khi đáp án khớp với một giả thuyết đã được ủng hộ, đồng thời agent đã bác bỏ được ít nhất một giả thuyết khác;
- agent còn đọc một hồ sơ hệ thống viết sẵn (mục 3.4.1);
- chưa có công cụ tính lưu lượng từ log cho thành phần không có trace (mục 3.3.4);
- chưa có agent phản biện.

Bảng 4.4 phân loại 32 câu trả lời sai.

**Bảng 4.4.** Phân loại các câu trả lời sai

| Kiểu sai | Số câu | Mô tả |
|---|:---:|---|
| Lỗi ở thành phần không có trace | 9 | Lỗi nằm ở máy chủ web Apache, thành phần không có span nào; 9 trong 11 câu hỏi có lỗi ở Apache bị trả lời sai, so với 23 trong 85 câu hỏi còn lại. Agent trả lời theo một biểu hiện bất thường khác: nêu một thành phần phía sau như `Mysql01`, `Redis01` hoặc `Tomcat02`, hoặc nêu thời điểm và lý do của biểu hiện đó |
| Nhầm lẫn giữa hai loại lỗi có triệu chứng gần nhau | 10 | Chỉ sai nhãn lý do, do agent nhầm giữa các loại lỗi có triệu chứng tương tự: mất gói tin với trễ mạng (6 câu), vì cả hai đều làm yêu cầu chậm đi; các lý do liên quan tới bộ nhớ và JVM, gồm mức sử dụng bộ nhớ cao, JVM hết bộ nhớ heap và JVM sử dụng CPU ở mức cao (4 câu) |
| Sai thời điểm | 8 | Thời điểm lệch 2,5–21 phút so với nhãn |
| Trường hợp khác | 5 | 2 câu có hai lỗi nhưng agent chỉ nêu một, 2 câu sai thành phần, 1 câu sai lý do |

Mỗi câu hỏi chỉ được tính một lần. Các câu hỏi có lỗi ở Apache được tính ở dòng đầu tiên, kể cả khi câu hỏi không yêu cầu xác định thành phần.

### 4.2.2 Ảnh hưởng của mô hình đến kết quả điều tra

Nhóm dùng bốn mô hình Claude Sonnet 5, Sonnet 5.5, gpt-6.1-terra và gpt-5.6-terra, với cùng bộ công cụ, để trả lời cùng 12 câu hỏi của Bank; mỗi mô hình trả lời mỗi câu hỏi một lần:
- Có 5 câu hỏi mà mọi mô hình đều trả lời sai; 4 trong số đó có lỗi mạng ở máy chủ web Apache (mục 3.3.4).
- Sonnet 5.5 trả lời đúng cả bốn câu hỏi bank-059, bank-078, bank-129 và bank-130; gpt-6.1-terra trả lời đúng ba câu sau cùng; Sonnet 5 trả lời sai cả bốn câu. Trên các câu hỏi đã thử, kiểu sai do chọn ngay tín hiệu nổi bật nhất (mục 3.4.2) xuất hiện ở Sonnet 5 nhiều hơn ở các mô hình mới hơn. Nhóm chưa kiểm tra chuỗi bằng chứng trong các lời giải đúng của bốn câu này.

Vì mỗi mô hình mới trả lời mỗi câu hỏi một lần, kết quả này chỉ dùng để chọn ra các câu hỏi cần kiểm tra thêm, chưa đủ để kết luận chung về các mô hình.

### 4.2.3 Chi phí token

Nhóm so sánh chi phí của hai cặp phiên trả lời câu hỏi bank-001; mọi phiên đều dùng Claude Sonnet 5:
- **Theo số lần gọi công cụ:** trong phiên có 55 lần gọi, mô hình phải đọc lại 1,95 triệu token ngữ cảnh, với chi phí 1,34 USD; trong phiên có 22 lần gọi, mô hình chỉ đọc lại 0,58 triệu token, với chi phí 0,34 USD.
- **Khi dùng `batch`:** so với phiên ngay trước đó không dùng `batch`, ở phiên có dùng `batch`, số lượt trả lời của mô hình giảm từ khoảng 25 xuống 13, trong khi số lần chạy công cụ là 39; không còn lời gọi công cụ nào bị lỗi; chi phí giảm từ 0,66 USD xuống 0,51 USD, tức giảm 23%. Đây là chênh lệch quan sát được giữa hai phiên; cả hai phiên đều trả lời sai, nên chênh lệch này không đi kèm thay đổi về độ chính xác.

### 4.2.4 Đánh giá thiết kế hiện tại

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
