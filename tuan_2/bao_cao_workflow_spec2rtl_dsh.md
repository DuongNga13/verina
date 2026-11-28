<img width="1185" height="645" alt="Screenshot 2026-11-28 105153" src="https://github.com/user-attachments/assets/676e096a-dc53-4382-8b86-d049801ff2d2" />

# BÁO CÁO KỸ THUẬT: CẢI TIẾN KIẾN TRÚC WORKFLOW SPEC2RTL-AGENT VÀ CHUẨN HÓA TRÊN DEEPSEEK HARNESS (`dsh`)
## I: TỔNG QUAN & ĐẶT VẤN ĐỀ

### 1.1. Kiến trúc gốc của Spec2RTL-Agent (Figure 3)
Hệ thống *Spec2RTL-Agent* tự động hóa quá trình chuyển đổi từ tài liệu đặc tả phần cứng phức tạp sang mã RTL (Verilog/SystemVerilog) thông qua công cụ High-Level Synthesis (HLS), gồm 4 khối chính:
1. **Khối 1 — Iterative Understanding and Reasoning:** Đọc hiểu đặc tả, phân rã thành các hàm con (`Sub-Func 1..N`) và lập kế hoạch thực thi (`Implementation Plan`).
2. **Khối 2 — Implementation Plan & Progressive Coding:** Triển khai tuần tự từng `Sub-Func` qua 3 bước ngôn ngữ (`Pseudo Coder` $\rightarrow$ `Python Coder` $\rightarrow$ `C++ Coder`) kèm vòng lặp `Coder Design` (`Verifier`, `Prompt Optimizer`, `Code Generator`).
3. **Khối 3 — Adaptive Reflection & Candidate Actions:** Khi kiểm thử thất bại, `Analysis Agent` và `Reflection Agent` chọn 1 trong 4 hướng xử lý (`Choice 1`: sửa mô tả; `Choice 2`: quay lại `Sub-Func` trước; `Choice 3`: viết lại `Sub-Func` hiện tại; `Choice 4`: gọi con người can thiệp).
4. **Khối 4 — Code Optimization and Conversion:** Tối ưu hóa mã C++ đã đạt chuẩn và đưa qua `HLS Tool` để xuất mã RTL.

### 1.2. Các hạn chế mang tính cấu trúc của Workflow gốc

1. **1 mô hình:** Hệ thống sử dụng duy nhất một mô hình LLM cho mọi vai trò từ đọc hiểu đặc tả dài, viết Python chuẩn, sinh mã C++ HLS đến tự phân tích lỗi của chính mình. Không một mô hình đơn lẻ nào tối ưu đồng thời cho cả suy luận kiến trúc, lập trình kịch bản kiểm thử và tối ưu cú pháp phần cứng cấp thấp.
2. **Thực thi tuần tự cứng nhắc (`Sequential Sub-Func`):** Các `Sub-Func 1..N` phải chờ nhau hoàn thành nối đuôi do thiếu cơ chế khóa giao diện từ trước. Điều này làm tăng mạnh thời gian chạy và khiến ngữ cảnh hội thoại phình to qua từng hàm con (*context pollution*).
3. **Lệch giao diện & Kiểm chứng tự quy chiếu (Interface Drift & Circular Verification):** Vì chữ ký hàm không được đóng băng trước khi viết code, các `Sub-Func` dễ lệch kiểu dữ liệu (`ap_uint`, `hls::stream`) khi ghép lên tầng đỉnh (`Top-Level`). Để LLM tự viết mã nguồn lẫn tự viết testbench kiểm tra dễ tạo ra sự "đồng thuận sai lầm" khi hiểu sai đặc tả ngay từ đầu.
4. **"mù điểm nhận thức"(`Self-Reflection Blindness`):** Khi `C++ Coder` viết sai, chính mô hình đó lại đóng vai `Analysis Agent` tự soi lỗi của mình và viết lại toàn bộ hàm (`Regeneration`). Hệ quả là mô hình dễ lặp lại lối mòn tư duy cũ hoặc làm hỏng phần mã đang chạy đúng (*regression*).
5. **Phụ thuộc can thiệp thủ công và thiếu ép luồng cứng:** Thống kê trong bài báo gốc cho thấy hệ thống vẫn cần trung bình **4.33 lần con người can thiệp (`Choice 4`)** trên mỗi thiết kế. Ngoài ra, việc điều phối chỉ dựa vào nhắc nhở bằng prompt khiến Agent dễ bỏ qua bước kiểm tra hoặc ghi đè ngoài ý muốn.

---

## II: ĐỀ XUẤT KIẾN TRÚC WORKFLOW CẢI TIẾN

### 2.1. Model (`M1`–`M4` & `TOOL`)

Thay vì dùng 1 model duy nhất hoặc chạy 4 model cạnh tranh lãng phí trên mọi hàm con, hệ thống phân công **4 nhóm Model chuyên biệt kết hợp Tool xác định**:

| Ký hiệu | Nhóm Model / Công cụ | Điểm mạnh cốt lõi | Điểm yếu cần tránh | Vị trí phân công tối ưu |
| :--- | :--- | :--- | :--- | :--- |
| **`M1`** | **Reasoning Specialist**<br>*(VD: DeepSeek-R1 / o3)* | Đọc tài liệu kỹ thuật dày ít sót chi tiết; suy luận toán học, cây phụ thuộc và phân tích nguyên nhân gốc rất sắc bén. | Tốc độ chậm, chi phí cao nếu dùng để sinh code lặp đi lặp lại cho từng hàm con. | • **Khối 1:** `Understanding`, `Decomposer`, `Description`<br>• **Khối 2B:** `Pseudo Coder`<br>• **Khối 3:** `Reflection Agent`<br>• **Khối 4:** `Code Optimizer` |
| **`M2`** | **Python & Prompt Specialist**<br>*(VD: GPT-4o)* | Sinh code Python nhanh, chuẩn xác; nắm vững thư viện chuẩn để dựng bộ kiểm thử đối sánh; biên tập prompt rất hiệu quả. | Dễ bỏ sót các ràng buộc phần cứng cấp thấp (`ap_uint`, `pragma HLS`) trong mã C++ dài. | • **Khối 1:** `Verifier` (rà soát tính đầy đủ của Spec)<br>• **Khối 2B:** `Python Coder` (Golden Oracle) & `Prompt Optimizer` |
| **`M3`** | **C++/HLS Workhorse**<br>*(VD: Claude Sonnet / Qwen-Coder)* | Viết C++ sạch, tuân thủ chặt kiểu dữ liệu bit-width, `hls::stream` và giữ phong cách mã nguồn cực kỳ nhất quán. | Nếu tự sửa lỗi của chính mình quá 2 lần vẫn fail thì dễ bị lặp lại lối mòn cũ. | • **Khối 2A & 2B:** **Chỉ dùng duy nhất `M3`** nhân bản thành `N` Worker chạy song song cho toàn bộ `Sub-Func` (`C++ Coder` & `Code Generator`). |
| **`M4`** | **Cross-Auditor & Escalation**<br>*(Model khác họ với `M3`)* | Có kiến trúc/trọng số khác `M3`, nhìn mã nguồn của `M3` với góc nhìn độc lập nên dễ phát hiện điểm mù của `M3`. | Không cần chạy ngay ở lượt đầu để tiết kiệm chi phí và giữ tính đồng nhất code. | • **Khối 3:** `Analysis Agent` (soi chéo lỗi HLS/Contract của `M3`) & **`Choice 3`** (chỉ vá hộ khi `M3` kẹt $> 2$ lần). |
| **`TOOL`** | **Deterministic EDA/Compiler**<br>*(Clang, HLS Lint, Sim)* | Xác định 100%, tốc độ dưới 2 giây, không tốn token và không có ảo giác. | Không tự sinh hay sửa logic trừu tượng. | • **Khối 2B:** `Verifier` (C-Sim đối chiếu Python Oracle + HLS Lint)<br>• **Khối 4:** `HLS Tool` |

### 2.2. Chi tiết luồng thực thi cải tiến trên từng khối

#### A. Khối 1 (`Iterative Understanding & Reasoning`) — Giữ nguyên khung Base, bổ sung thông tin phụ thuộc
* `Understanding Agent`, `Decomposer Agent` và `Description Agent` đều do **`M1`** đảm nhận để đảm bảo độ sâu khi đọc `Spec Doc`.
* `Decomposer Agent` không chỉ liệt kê tên các `Sub-Func 1..N`, mà bắt buộc xuất kèm **danh sách phụ thuộc (`calls`)** dựa trên đặc tả (ví dụ trong AES: `KeyExpansion` gọi `SubWord` và `RotWord`, còn `SubBytes`, `ShiftRows`, `MixColumns` không gọi hàm khác bên trong).
* `Verifier [M2]` kiểm tra chéo tính đầy đủ của Input/Output và trường `calls` trước khi xuất `Implementation Plan`.

#### B. Khối 2A (`Implementation Plan: Sub-Func Pool`) Thay đổi bản chất từ Tuần tự sang Song song
1. **`Contract Lock` (Khóa hợp đồng giao diện):** Trước khi viết phần thân hàm, hệ thống tạo lập bản đặc tả giao diện bất biến (chữ ký hàm, kiểu dữ liệu `ap_uint`, chuẩn `hls::stream`). Toàn bộ các Worker phía sau chỉ được phép điền phần thân `{ ... }`, triệt tiêu hoàn toàn lỗi lệch chân cắm khi ghép `Top-Level`.
2. **`Wave Scheduler` (Lập lịch theo đợt Wave):** Đọc trường `calls` để tách đồ thị phụ thuộc (DAG) thành các Wave:
   * **Wave 0 (`W0`):** Các `Sub-Func` không gọi hàm con khác bên trong thân code $\rightarrow$ được phép thực thi **đồng thời**.
   * **Wave 1 (`W1`):** Các `Sub-Func` có gọi trực tiếp hàm ở `W0` $\rightarrow$ chỉ chạy sau khi `W0` đã vượt qua `Verifier`, tránh lỗi biên dịch dây chuyền.
3. **Nhân bản 1 Model `M3` chạy song song (`M3 x N`):** Vì tác vụ lập trình C++ cho các `Sub-Func` có cấu trúc tương đồng nhau, việc nhân bản **cùng 1 model `M3`** trên các làn song song giúp:
   * Giảm **75% chi phí** so với việc chạy 4 model đấu nhau ở mỗi hàm.
   * Đảm bảo **100% mã nguồn đầu ra đồng nhất về phong cách và quy ước biến**, giúp bước ghép `Code Optimizer` ở Khối 4 diễn ra trơn tru.

#### C. Khối 2B (`Progressive Coding & Prompt Optimization`)
Mỗi `Sub-Func` đi qua một "phòng sạch" độc lập theo 3 bước:
1. `Pseudo Coder [M1]` chốt giả mã thuật toán.
2. `Python Coder [M2]` viết bản Python chuẩn kèm bộ vector kiểm thử biên đóng vai **Golden Oracle** (nguồn tham chiếu khách quan).
3. `C++ Coder [M3 x N]` sinh mã C++ HLS tuân thủ `Contract Lock`.
4. **Vòng lặp `Coder Design`:**
   * `Verifier [TOOL]` chạy biên dịch Clang (`C-Sim`) đối chiếu kết quả thực thi C++ với `Python Oracle`, kết hợp quét `HLS Lint`.
   * Nếu lỗi nhẹ (1–2 lần đầu), `Prompt Optimizer [M2]` tinh chỉnh gợi ý lỗi để `Code Generator [M3]` thực hiện **vá cục bộ (AST Patch)** thay vì viết lại toàn bộ file.

#### D. Khối 3 (`Adaptive Reflection & Candidate Actions`)
Khối 3 chỉ được kích hoạt khi một `Sub-Func` thất bại sau ngưỡng thử nhẹ tại Khối 2B:
1. **`Analysis Agent [M4]` + `Reflection Agent [M1]`:** Sử dụng `M4` (khác họ model với `M3`) để đọc log lỗi HLS/Contract của `M3`, sau đó `M1` tổng hợp nguyên nhân gốc và chọn 1 trong 4 nhánh:
   * **`Choice 1` (Lỗi Spec):** Quay về `Description Agent [M1]` ở Khối 1 cập nhật đặc tả của riêng hàm lỗi.
   * **`Choice 2` (Lỗi hàm trước):** Quay lui (Rollback) đúng về `Wave` trước đó, không ảnh hưởng các nhánh song song khác.
   * **`Choice 3` (Kẹt cục bộ $> 2$ lần):** Thay vì bắt `M3` viết lại mù quáng, kích hoạt **chuyển giao cho `M4` trực tiếp vá hộ** đoạn mã bị kẹt đó.
   * **`Choice 4` (Mâu thuẫn không thể tự giải quyết):** Báo cáo chẩn đoán bế tắc lên con người ở tầng giám sát kiến trúc (*Human-on-the-loop*), thay vì nhờ con người tự đi gõ sửa code C++.

#### E. Khối 4 (`Code Optimization and Conversion`)
`Code Optimizer [M1]` tổng hợp các `Sub-Func` đồng nhất từ `M3`, chèn `#pragma HLS DATAFLOW` và nối dây ở mức `Top-Level`, sau đó đưa qua `HLS Tool` để sinh mã RTL hoàn chỉnh.

---

## III: CHUẨN HÓA TRÊN DEEPSEEK HARNESS (`dsh`)

Để biến sơ đồ logic ở Chương 2 thành một hệ thống phần mềm chạy ổn định, không bị LLM "làm tắt" hay bỏ qua bước kiểm thử, toàn bộ Workflow được đóng gói thành Plugin trên nền tảng **DeepSeek Harness (`dsh`)** (TypeScript/Node.js trên khung **Cordis**).

### 3.1. Đóng gói Bundle & Cấu hình Cordis
Workflow không chỉnh sửa mã nguồn lõi của `dsh`, mà được cài đặt dưới dạng hai gói plugin nội bộ liên kết qua `cordis.patch.yml`:
* **`@local/dsh-spec2rtl`:** Chứa toàn bộ bộ điều phối DAG (`workflow-ptc`), cấu hình `agentPreset` (`spec-architect`, `golden-py`, `cpp-rtl-coder`, `cross-auditor`), và các Hook kiểm soát vòng chạy.
* **`@local/dsh-tool-eda`:** Cung cấp các công cụ kiểm chứng phần cứng (`rtl_lint`, `rtl_sim`, `vcd_inspect`, `yosys_synth`) thông qua `defineTool`.
* **Bảo mật thực thi:** Tắt `tool-bash` tự do mặc định trong `cordis.patch.yml` để ngăn Agent chạy các lệnh hệ thống ngoài tầm kiểm soát.

### 3.2. Bảng ánh xạ từ Workflow Logic sang Thành phần `dsh`

| Thành phần trong Workflow | Thành phần chuẩn `dsh` tương ứng | Cơ chế vận hành kỹ thuật |
| :--- | :--- | :--- |
| **Khối 1 (`Contract Lock`)** | `spawn` (`agentPreset: spec-architect`, `complete: true`) + `dsh-tool-office/read` | Đọc PDF và xuất `dictionary.json` (lưu pinout, bit-width, cây `calls`). |
| **Bảo toàn Contract lâu dài** | `ctx.systemPrompt.section({ name: 'rtl:contract', interpolate: false })` | Đăng ký nội dung `dictionary.json` vào section hệ thống để `dsh` tự động dựng lại ở đầu prompt sau mỗi lần nén ngữ cảnh (*compaction*). |
| **Khối 2A (`Wave Scheduler`)** | `workflow-ptc` (`pipeline()`, `parallel()`) | Script JS trong sandbox điều phối cứng thứ tự DAG: `parallel()` cho Wave 0, tuần tự `pipeline()` sang Wave 1. |
| **Phòng sạch từng `Sub-Func`** | `spawn` (`subagent-spawn-in-process`) + `agentPreset` riêng | Mỗi `Sub-Func` và mỗi vai (`golden-py`, `cpp-rtl-coder`) mở một session trắng tinh, không kế thừa rác hội thoại của hàm khác. |
| **Khối 2B (`Verifier`)** | `defineTool` (`rtl_lint`, `rtl_sim`, `vcd_inspect`) với `output.schema` | Cho phép `workflow-ptc` gọi trực tiếp `await tools.rtl_sim(...)` và lọc bỏ dữ liệu VCD khổng lồ bên ngoài prompt. |
| **Khối 3 (`Reflection` & `Choice 1..4`)** | Orchestrator trong `workflow-ptc` + `dynamic section callback` + `tool-ask-user` | Điều hướng 4 nhánh bằng code: sửa `dictionary.json` (`Choice 1`), mở khóa quay lui (`Choice 2`), cập nhật prompt động + gọi `M4` (`Choice 3`), hoặc hỏi người (`Choice 4`). |

### 3.3. Cơ chế "Ép luồng cứng" (Hard Enforcement) qua 4 lớp của `dsh`
Điểm yếu chí mạng của các hệ thống Multi-agent thông thường là chỉ dặn dò bằng văn bản trong prompt. Trên `dsh`, Workflow khóa chặt kỷ luật thực thi bằng **4 chốt chặn lập trình**:

1. **Khóa công cụ theo pha (`ctx.tools.restrict()` & `ctx.tools.guard()`):**
   * Ở agent gốc, ẩn các công cụ ghi sửa file trực tiếp, chỉ mở công cụ khởi chạy `workflow-ptc`.
   * Tại pha `golden-py`, ẩn hoàn toàn quyền ghi file `.cpp`/`.sv`. Dùng `guard()` khóa cứng thư mục `golden/` và các `Sub-Func` đã Pass để không plugin hay agent nào sửa nhầm.
2. **Kiểm soát đầu vào trước mỗi lượt gọi Model (`agent/pre-step` — Bước 2):**
   * Mọi lượt gọi LLM đều đi qua hook `agent/pre-step`. Plugin kiểm tra trạng thái pha hiện tại của `Sub-Func` để bơm đúng ngữ cảnh bắt buộc thông qua `enter(messages)` hoặc từ chối lượt chạy nếu có dấu hiệu nhảy cóc.
3. **Tự động kiểm chứng ngay sau khi lưu file (`tools/post-execute` — Bước 4):**
   * Hễ Agent vừa lưu xong mã C++/RTL, hook `tools/post-execute` lập tức kích hoạt `rtl_lint` / `rtl_sim` mà không cần chờ Agent tự giác gọi lệnh test. Log lỗi rút gọn được gắn trực tiếp vào `additionalContext` cho lượt phản hồi ngay sau đó.
4. **Cấm dừng sớm khi chưa đạt chuẩn (`agent/turn-stopping` — Bước 5):**
   * Khi Agent định kết thúc lượt và báo hoàn thành, listener tại `agent/turn-stopping` đối chiếu trạng thái kiểm thử. Nếu chưa Pass 100%, hệ thống gọi `agent.steer(...)` ép Agent tiếp tục sửa lỗi. Chỉ khi đạt chuẩn hoàn toàn, tool kết thúc mới gọi `ToolExecution.concludeTurn()`.
