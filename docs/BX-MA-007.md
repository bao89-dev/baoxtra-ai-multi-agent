# V1.7 · Hội đồng AI chỉ tư vấn

Lệnh riêng nhận yêu cầu PM V1.3. Luồng hiện có giữ nguyên. Hội đồng không có quyền duyệt CI, chạy lệnh, merge, giao dịch hay triển khai. Chỉ dùng từ bản mã đã rà soát, Python 3.12. Không đưa khóa vào tệp, nhánh PR hoặc CI.

## Chạy thử không tốn phí

    python -m agency.ai_council examples/team/request.json examples/council/demo.json
    python -m unittest discover -s tests -p test_ai_council.py -v

PREVIEW kiểm tra DAG, giá, hạn mức và in nội dung dự kiến gửi. Không mở mạng. Tên model EXAMPLE và đơn giá chỉ để thử, không thể dùng nguyên tệp mẫu để gọi thật.

| Thành viên | Vai trò | Biến môi trường |
|---|---|---|
| GPT | Kiến trúc | OPENAI_API_KEY |
| Claude | Rủi ro | ANTHROPIC_API_KEY |
| Gemini | Kiểm thử | GEMINI_API_KEY |
| DeepSeek | Chi phí | DEEPSEEK_API_KEY |

Mỗi thành viên nhận riêng mục tiêu, tiêu chí nghiệm thu và cờ rủi ro. Rà soát nội dung trước khi gửi ra ngoài. Không đưa dữ liệu nhạy cảm vào các trường đó. Ý kiến là văn bản chưa tin cậy. Một BLOCK dừng ngay. Một REVISE yêu cầu chỉnh sửa nếu không có BLOCK. Bốn OK chỉ dẫn đến REVIEW_REQUIRED. Phản hồi sai, thiếu token, lỗi HTTP hay quá thời gian đều bị chặn.

## Ngân sách

Tạo chính sách riêng ngoài Git. Chọn ID lượt duy nhất và đúng tên model hỗ trợ dạng API đã dùng. Xác minh giá tại nhà cung cấp, kể cả phí token suy luận, bậc giá và phụ phí. Chỉ dùng giá token cố định với cận trên đủ cao. Không bật nếu không xác định được các cận này.

- input_nano và output_nano tính bằng phần tỷ USD cho một token. Giá 1 USD trên một triệu token tương ứng 1.000 nano USD mỗi token.
- round_micro và day_micro dùng phần triệu USD. Đặt trước toàn bộ bốn khoản, làm tròn lên từng yêu cầu. Không vượt round_cents của PM. Tệp thử dự trù 20.480 micro USD, tương đương 0,02048 USD giả định.
- input_bound là cận người vận hành cung cấp. Kiểm tra độ dài byte cộng 512 chỉ là bước lọc sơ bộ. output_tokens giới hạn từng phản hồi. Số tiền tính từ usage là ước tính. Không có cam kết trần hóa đơn từ nhà cung cấp. Nên đặt thêm hạn mức tại nhà cung cấp.
- Dùng cùng một sổ SQLite bền vững và cùng chính sách ngày UTC cho mọi tiến trình trên máy. Không tự đồng bộ giữa máy hoặc tự trừ chi tiêu PM ngoài sổ. Không xóa sổ hoặc đổi đường dẫn để thử lại. PENDING hoặc UNCERTAIN chặn lượt mới. Nếu mất phản hồi, đối chiếu hóa đơn và sổ với chủ dự án trước khi khôi phục thủ công. Không tự gửi lại.

## Kích hoạt có chủ ý

Chưa kiểm chứng với API trả phí. Chỉ sau khi chủ dự án duyệt nội dung, chi phí và việc gửi cho đủ bốn bên, chạy PREVIEW với chính sách thật, kiểm tra fingerprint, rồi cấp bốn biến khóa qua trình quản lý bí mật và đặt BX_ENABLE_COUNCIL=YES cho riêng tiến trình. Không dùng fingerprint của dữ liệu chưa được duyệt.

    python -m agency.ai_council "$REQUEST" "$POLICY" --approve "$APPROVED_FINGERPRINT" --db "$SHARED_LEDGER"

Không dùng trong workflow nhận dữ liệu PR chưa tin cậy. Fingerprint ràng buộc nội dung và cấu hình, không xác thực danh tính. Tắt quyền gọi sau khi dùng. Báo cáo có lời nhận xét do mô hình sinh, không diễn giải thành lệnh.

## Tài liệu giao thức

- https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create
- https://platform.claude.com/docs/en/api/messages/create
- https://ai.google.dev/api/generate-content
- https://api-docs.deepseek.com/api/create-chat-completion/
