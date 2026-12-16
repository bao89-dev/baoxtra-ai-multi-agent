# BX-MA-003 — lập kế hoạch trước khi chạy

Từ thư mục dự án, chạy bằng Python 3.12

    python -m agency.cli pm-plan --input examples/pm_vi.json --output out/pm-plan.json

Đầu vào JSON nhận nội dung tiếng Việt có cấu trúc. Người lập yêu cầu khai báo mục tiêu, các tính năng, quan hệ phụ thuộc và tiêu chí có thể kiểm tra. Thay base_sha của ví dụ bằng SHA gốc cần lập kế hoạch. Công cụ kiểm tra định dạng SHA và tên repo, chưa truy vấn GitHub để xác nhận hai giá trị này.

PM phân rã các tính năng thành công việc theo vai trò, xếp thứ tự DAG và luân phiên Developer A/B. Các phần tử cùng đợt có thể xử lý song song. Đây là lịch đề xuất, chưa gọi mô hình, giao việc thật hay chạy các bước trong lịch. Đầu ra NEEDS_HUMAN_APPROVAL chỉ yêu cầu duyệt kế hoạch. Khi bị chặn, CLI trả mã 1. Chỉ đọc đầu ra khi lệnh thành công.

## Quy tắc dự toán

Các số tiền là cent USD nguyên. round_cents là ước tính tổng cho một vòng của cả kế hoạch. retries_used là số vòng sửa đã bắt đầu, bằng 0 ở lượt đầu. Dự trù bằng round_cents nhân với (1 + max_retries − retries_used), tính cả vòng hiện tại. Chặn nếu số tiền còn lại sau spent_cents không đủ hoặc vượt 5 lần sửa. Đây là dữ liệu do người dùng khai báo, chưa có sổ trừ tiền hoặc bộ đếm bền vững.

Điểm rủi ro khai báo cộng dồn đến 10. external_data cộng 2, credentials, financial và deployment mỗi mục cộng 5. Điểm chỉ để ưu tiên rà soát. Mọi kế hoạch vẫn phải qua Security và chủ dự án. Danh sách rỗng chỉ có nghĩa chưa khai báo rủi ro.

## Ranh giới nghiệm thu

plan_sha256 là SHA-256 của contract theo JSON UTF-8, khóa sắp xếp, không khoảng trắng, ensure_ascii=False. Khi thay tiêu chí cần duyệt lại. Hash không thay chữ ký. Không dùng kết quả CI_ONLY của BX-MA-002 để coi các tiêu chí nghiệp vụ đã đạt. Bước tiếp theo cần lưu phê duyệt gắn hash và ánh xạ từng tiêu chí sang bằng chứng của phiên bản đã chạy.
