# Chạy agent RCA bằng Codex CLI

Codex là một backend bổ sung cho UI; Claude Code và Claude API vẫn dùng như trước.
Backend này sử dụng Codex CLI và tài khoản đã đăng nhập trên máy, không dùng API key
Anthropic. Kiểm tra bằng `codex login status`.

```bash
uv sync --group ui --group baro
uv run --group ui --group baro python -m rca ui serve
```

Trong UI, chọn **Codex trên máy này** khi chạy case, viết hoặc dịch profile.
Ở Cài đặt, `Model của Codex` có thể để trống để dùng model mặc định của CLI,
hoặc nhập model mà tài khoản Codex hỗ trợ. Codex dùng lại tool RCA qua MCP,
event stream, hàng đợi, lưu session và bộ chấm của UI. Với case, sau lượt điều
tra, cùng thread được tiếp tục để chuyển kết luận sang định dạng bộ chấm.

Backend chạy `codex exec` với `--ignore-user-config`, nên không nạp model, MCP
server hay plugin trong cấu hình Codex cá nhân. Thay đổi model bằng ô cài đặt
của UI. Shell, plugin, apps và multi-agent được tắt; các tool RCA được cấu hình
riêng cho từng task. Codex lưu lịch sử thread trong thư mục dữ liệu của nó để
có thể tiếp tục lượt định dạng đáp án. Không coi cấu hình này là một sandbox
bảo mật hoặc đảm bảo làm mù tuyệt đối cho benchmark; cần môi trường cô lập và
kiểm tra truy cập nếu muốn đánh giá nghiêm ngặt.

Để xem session, mở **Lịch sử phiên** trong UI. Điểm của một vài case chỉ nhằm
kiểm tra tích hợp; so sánh model cần chạy cùng protocol, tập case và cấu hình.
