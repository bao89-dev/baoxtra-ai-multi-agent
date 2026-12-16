# V1.4 — kiểm tra hai gói Python theo kế hoạch PM

Dùng Python 3.12 và dependencies trong requirements-control-api.txt. Ví dụ trong examples/team dùng hai vai trò do PM phân công. A cung cấp hàm trạng thái, B cung cấp nhãn tiếng Việt. Tester giữ policy.json với danh sách đường dẫn và một bộ unittest cho từng tiêu chí. Người điều phối phải kiểm soát nguồn các tệp đầu vào và danh tính người giao. CLI chỉ gán vai trò theo vị trí --a và --b.

## Kiểm tra trước khi chạy

    python -m agency.team --request examples/team/request.json --policy examples/team/policy.json --a examples/team/a.json --b examples/team/b.json --db ../team-review.db

NEEDS_REVIEW chỉ xác nhận cấu trúc. Đối chiếu request, SHA gốc, kế hoạch, policy và mã của cả hai bên. Giữ bundle_sha256 đã duyệt ở nơi riêng. Chỉ sau khi kiểm tra, chạy lại lệnh trên với tùy chọn sau trong runner dùng một lần không có bí mật.

    --reviewed-sha <bundle_sha256_da_duyet>

Không tự động chuyển hash từ bước đầu sang bước hai. Hash phát hiện thay đổi, không xác thực người duyệt. Dữ liệu nằm trong JSON, chỉ hỗ trợ module Python mới dưới features/ và không sửa checkout. base_sha là tham chiếu của kế hoạch. Công cụ chưa tải mã gốc hay so sánh Git diff. Khi thay đổi request, tạo lại plan_sha256 bằng pm-plan trước khi gửi lại các gói.

## Kết quả và giới hạn

Mỗi tiêu chí chạy trên bản sao sạch gồm cả hai gói và bài kiểm thử riêng, tối đa 10 giây cho tiến trình chính. Python -I và thư mục tạm không ngăn truy cập máy chủ hoặc mạng. Chỉ chạy mã đã kiểm tra, không dùng với mã lạ. Trình chạy không xác minh tính đầy đủ của nội dung test. Không có LLM, tự động giao việc hay thực thi song song trong phiên bản này.

LOCAL_PASS_UNTRUSTED và NEEDS_REVIEW đều có mã thoát 0. Phải kiểm tra trường status. BLOCKED trả mã 1. Kết quả cục bộ ghi vào SQLite với loại LOCAL_TEAM_REVIEW và SHA-256 log khi có. Bảo quản checkpoint riêng. Không dùng bản ghi này thay cho bằng chứng GitHub CI. Không cấp quyền merge, phát hành hoặc giao dịch.
