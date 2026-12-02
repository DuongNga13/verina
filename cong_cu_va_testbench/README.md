# Công cụ & Testbench (Spec2RTL-Agent / DSH)

Thư mục này tổng hợp các công cụ kiểm chứng RTL, bộ benchmark mẫu trên GitHub và hướng dẫn viết testbench phục vụ đánh giá độ chính xác cho hệ thống **Custom DeepSeek Harness (`dsh-spec2rtl-multiagent`)**.

---

## 1. Các GitHub mẫu (Benchmark & Testbench)

### 1.1. Bộ Benchmark Spec-to-RTL & Testbench chuẩn
* **[hkust-zhiyao/RTLLM](https://github.com/hkust-zhiyao/RTLLM)** *(Ưu tiên tham khảo đầu tiên)*
  * Gồm ~50 bài thiết kế RTL từ mô tả ngôn ngữ tự nhiên.
  * Cấu trúc chuẩn cho từng bài: `design_description.txt` (spec đầu vào), `testbench.v` (testbench chạy bằng `iverilog`), `verified_verilog.v` (RTL mẫu) và `auto_run.py` (script chấm tự động).
* **[NVlabs/verilog-eval](https://github.com/NVlabs/verilog-eval)** *(VerilogEval v2 — NVIDIA)*
  * Bộ benchmark từ HDLBits cho bài toán Spec-to-RTL, hỗ trợ tính **Pass@k**, chạy kiểm chứng tự động bằng `iverilog` / `verilator` và phân loại lỗi mô phỏng.
* **[NVlabs/cvdp_benchmark](https://github.com/NVlabs/cvdp_benchmark)** *(NVIDIA CVDP)*
  * Benchmark kiểm chứng phần cứng sử dụng **Cocotb + pytest + Verilator + Yosys**.

### 1.2. Các repo Spec2RTL & Tổng hợp tài nguyên liên quan
* **[MKII3184/dsh-spec2rtl-multiagent](https://github.com/MKII3184/dsh-spec2rtl-multiagent)**
  * Custom DeepSeek Harness (`dsh@0.2.2-rc.5`) của nhóm (Dual-Mode `hls_cpp` | `native_sv` | `dual`, 8 EDA tools, VCD Delta Inspector, Ralph Loop).
* **[CirbuildProject/Cirbuild-Spec2RTL](https://github.com/CirbuildProject/Cirbuild-Spec2RTL)**
  * Bản triển khai mở theo bài báo Spec2RTL-Agent (`Pseudocode -> Python -> C++ -> g++ testbench -> HLS`).
* **[Cirkitly/spec2rtl](https://github.com/Cirkitly/spec2rtl)**
  * Framework chuyển Markdown spec thành Verilog + testbench với vòng lặp tự sửa qua `iverilog`.
* **[panhaiqi/awesome-llm-for-rtl-generation](https://github.com/panhaiqi/awesome-llm-for-rtl-generation)**
  * Danh sách tổng hợp các bài báo, dataset và benchmark LLM cho thiết kế RTL.

### 1.3. Framework viết Testbench bằng Python
* **[cocotb/cocotb](https://github.com/cocotb/cocotb)**
  * Thư viện viết testbench bằng Python chạy trực tiếp trên `iverilog` hoặc `verilator` — phù hợp để gọi trực tiếp **Python Golden Model** (Stage 2 của Spec2RTL) đối chiếu từng chu kỳ clock với RTL `.sv`.
