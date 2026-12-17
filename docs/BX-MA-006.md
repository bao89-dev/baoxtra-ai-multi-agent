# BX-MA-006 · Kiểm thử tích hợp V1.6

Phạm vi chỉ đọc. Bộ mẫu cố định của V1.5 chứa hai gói Developer và một chính sách kiểm thử riêng. PM tính DAG, hai gói có thể xử lý cùng đợt và được đọc song song. Chưa gọi mô hình AI hoặc phát tác vụ. Không cấp quyền giao dịch, merge hoặc triển khai.

## Kiểm thử

Chạy từ thư mục gốc sau khi cài requirements-control-api.txt.

    python -m unittest discover -s tests -p test_e2e.py -v

12 ca dùng dữ liệu GitHub giả lập trong thư mục tạm. Các ca 01–03 kiểm tra DAG, phân vai và xung đột. 04–05 kiểm tra điều kiện Docker, phụ thuộc và chính sách Tester. 06–08 kiểm tra giả mạo, CI lỗi và sai commit. 09–10 kiểm tra ngân sách, số lần thử và cấm tự phát hành. 11–12 kiểm tra cặp biên bản, sổ SQLite và quy trình liên kết. Không dùng kết quả giả lập để phê duyệt.

## Đối chiếu sau CI trên GitHub

Dùng bản công cụ đã rà soát trong môi trường tin cậy với GITHUB_TOKEN chỉ đọc Actions và Contents. Không chạy mã ứng viên chưa duyệt với token. Chọn hai lượt push đầu tiên thành công từ cùng SHA 40 ký tự trên cùng kho. Trong lệnh dưới đây CI_RUN và FAST_RUN là ID của hai workflow riêng.

    python -m agency.e2e --sha "$SHA" --ci "$CI_RUN" --fast "$FAST_RUN" --output "$NEW_DIR"

Thư mục đích phải mới. Workflow Fast Gate đã chạy Docker và pip-audit. Lệnh trên kiểm tra chứng cứ đã tải, không khởi chạy Docker lần nữa. Reviewer cần xác minh riêng job independent-verifier của CI chuẩn bằng SOURCE_RUN và SOURCE_SHA trước khi duyệt. Phiên bản này chỉ dùng với bộ mẫu và workflow đã ghim hash. CI chuẩn kiểm tra mã của dự án. Fast Gate chỉ kiểm thử gói mẫu, pip-audit giới hạn ở Control API.

Kết quả REVIEW_REQUIRED gồm review.json, evidence-v1.json, handoff-v1.json và ledger.db. Hai tệp v1 giữ phạm vi CI_ONLY. review.json liên kết hash của chúng với kết quả Fast Gate. Lưu checkpoint ngoài thư mục. Khi BLOCKED, xem stage, không tái sử dụng biên bản cũ. Không sửa chữ ký hay quy tắc CI để vượt chặn.
