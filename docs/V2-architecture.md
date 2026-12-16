# BaoXtra V2.0 — kiến trúc mục tiêu

Sơ đồ chuyển đổi từ thiết kế của Thế Bảo. Các khối là mục tiêu. BX-MA-002 chỉ triển khai sổ kiểm chứng CI và biên bản chờ duyệt qua CLI.

```mermaid
flowchart TD
    Owner["Thế Bảo giao việc"] --> PM["PM phân rã DAG, đánh giá rủi ro và khóa đặc tả"]
    PM --> Budget{"Còn ngân sách?"}
    Budget -->|Không| Stop["BLOCKED và báo chủ dự án"]
    Budget -->|Có| DevA["Dev A"]
    Budget -->|Có| DevB["Dev B"]
    Budget -->|Có| Tester["Tester độc lập"]
    Budget -->|Có| Security["Security"]
    DevA & DevB & Tester & Security --> Fast["Local Fast Gate"]
    Fast -->|Đạt| CI["Trusted CI song song"]
    CI --> Build["Build matrix"]
    CI --> E2E["Integration và E2E"]
    CI --> Audit["SBOM và dependency audit"]
    Build & E2E & Audit --> Verify["Verifier độc lập đối chiếu đặc tả"]
    Verify --> Ledger["Evidence Ledger"]
    Fast -->|Lỗi| Ledger
    Ledger --> Gate{"Đủ bằng chứng?"}
    Gate -->|Thiếu hoặc lỗi| Retry{"Phân loại lỗi và giới hạn thử lại"}
    Retry -->|Hết lượt| Stop
    Retry -->|Còn lượt| PM
    Gate -->|Đạt| Handoff["Handoff chờ Thế Bảo duyệt"]
    Handoff -->|Từ chối| Stop
    Handoff -->|Phê duyệt đúng SHA| Canary["Canary trong môi trường được duyệt"]
    Canary --> Monitor{"Theo dõi"}
    Monitor -->|Lỗi| Rollback["Rollback"]
    Monitor -->|Ổn định| Release["Đề nghị phát hành"]
```

## Các bước tiếp theo

1. PM khóa tiêu chí, phạm vi file và chi phí trước khi phân công. Tester sở hữu test độc lập. Mỗi lần sửa phải gắn SHA mới và chạy lại kiểm tra.
2. Định tuyến lỗi code về Dev, lỗi test về Tester, lỗi bảo mật về Security. Chặn khi không rõ nguyên nhân, hết ngân sách hoặc quá 5 vòng. Không tự nới tiêu chí.
3. Khi mở rộng CI phải cập nhật chính sách hai job và digest của BX-MA-001 sau review. Kiểm tra bằng chứng thiếu, giả và sai SHA trước khi áp dụng.
4. Chỉ thử canary trong môi trường được phê duyệt. Không có quyền merge, giao dịch hay triển khai tự động trong BX-MA-002.

## BX-MA-002 — phạm vi đã lập trình

Cài requirements-control-api.txt trong môi trường tin cậy. Dùng token chỉ đọc và chạy từ mã đã duyệt. Không đưa token cho mã của PR.

    python -m agency.ci_review --task BX-MA-002 --sha <sha> --run <push_run_id> --db ledger.db --output <thu_muc_moi>

Kết quả hợp lệ tạo evidence-v1.json và handoff-v1.json trong thư mục mới. Phạm vi CI_ONLY. Mã thoát 0 biểu thị bước xác minh CI thành công. exit_code trong evidence là mã quy ước của bước xác minh, không phải mã tiến trình thô. Không suy ra mức bao phủ yêu cầu. Task ID là nhãn do người vận hành gán. Hash contract ràng buộc hai schema CI và workflow. Schema gốc cho local vẫn giữ nguyên.

Khi Verifier trả BLOCKED, lưu lý do vào SQLite và không phát hành handoff. Lỗi đầu vào hoặc lưu trữ trả mã 1 và có thể không ghi được sự kiện. Chỉ dùng thư mục mới từ lệnh thành công. Lưu checkpoint bên ngoài máy và truyền --expected-tip trong lần tiếp theo để phát hiện cắt đuôi hoặc thay sổ. SQLite có chuỗi hash không bảo đảm bất biến trước người có quyền ghi lại toàn bộ sổ. Kiểm tra JSON riêng lẻ không xác minh nguồn gốc. Chạy lại Verifier từ nguồn tin cậy.

CLI chưa tự động chạy trong workflow, chưa nối với API duyệt hay core.run_pipeline. Không đổi chính sách chặn bằng chứng tự khai.
