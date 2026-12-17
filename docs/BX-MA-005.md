# V1.5 — kiểm tra gói Python trước CI

Dùng agency.fast_gate thay cho lệnh agency.team khi cần kiểm tra trong Docker. Đây là lệnh riêng. Lệnh V1.4 cũ vẫn chạy trên máy chủ và chỉ dùng cho dữ liệu tin cậy. Không chạy mã chưa được rà soát. Dùng runner Linux dùng một lần, không có dữ liệu nhạy cảm, Python 3.12, jsonschema và Docker cục bộ.

    docker build -t baoxtra-gate:1.5 tools/fastgate
    python -m agency.fast_gate --request examples/team/request.json --policy examples/team/policy.json --a examples/team/a.json --b examples/team/b.json --db ../fast-gate.db

Lần đầu chỉ kiểm tra gói, cú pháp, mẫu bí mật và import trực tiếp. NEEDS_REVIEW trả mã 1. Sau khi độc lập rà soát nguồn của kế hoạch, mã, test và ảnh Docker, chạy lại cùng lệnh với --reviewed-sha và giá trị bundle_sha256 đã duyệt. Không tự lấy hash từ gói vừa nhận để cấp phép. SHA không xác thực danh tính.

Ruff kiểm tra E9 và F. mypy kiểm tra cả thân hàm chưa khai báo kiểu, không bắt buộc có type annotation. Mỗi tiêu chí chạy trong container riêng, không mạng, mount mã chỉ đọc, user thường và giới hạn CPU, RAM, PID. Chỉ LOCAL_PASS_UNTRUSTED trả mã 0. Khi thiếu công cụ, timeout, thiếu test hoặc không ghi được ledger, lệnh chặn. Báo cáo JSON không chứa mã hay log thô. Lưu checkpoint ngoài SQLite nếu cần phát hiện việc thay thế sổ.

Workflow V1.5 dùng đúng hash của bộ mẫu đã rà soát. Job dependency-audit dùng pip-audit cho gói Python được phân giải từ requirements-control-api.txt. Không đánh giá frontend, hệ điều hành hoặc toàn bộ chuỗi cung ứng. Danh sách import và kiểm tra bí mật theo mẫu có thể bỏ sót hoặc báo nhầm. Ảnh Docker và công cụ cần được kiểm soát ở nơi build. Container không thay thế máy ảo cách ly cho mã không tin cậy. Chưa bắt buộc workflow này trong Ruleset, chưa cấp quyền merge hoặc triển khai.
