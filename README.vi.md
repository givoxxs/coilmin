# Coilmin

Coilmin lập kế hoạch xả băng cho xưởng gia công cuộn thép, nhôm. Bạn đưa vào danh sách đơn hàng và danh sách cuộn trong kho. Coilmin tính cuộn nào cắt
ra dải nào để mất ít tiền nhất, và chứng minh một **mức sàn**: số tiền mà không kế hoạch nào theo cùng quy tắc có thể mất ít hơn.

* **Thấy kế hoạch thật sự tốn bao nhiêu:** phế biên, dải thừa, đầu và đuôi cuộn, gá dao, bốc xếp, giao thiếu, tất cả tính bằng tiền.
* **So với kế hoạch đã chạy:** nhập kế hoạch tuần trước, xem đã mất bao nhiêu, Coilmin sẽ mất bao nhiêu và mức sàn là bao nhiêu.
* **Sửa được mọi thứ:** khóa lần xả, cấm một cuộn cho một đơn, tự thêm bớt dải. Giá và quy tắc được kiểm tra ngay.
* **Biết nên mua khổ nào:** so sánh các khổ cuộn mẹ cho những đơn đang có.
* **Không cần tin, hãy kiểm tra:** mỗi kế hoạch có một chứng nhận. Hai chương trình kiểm tra độc lập, không dùng chung mã với bộ lập kế hoạch, tính lại từ đầu.
* **Hợp với xưởng:** đọc và ghi Excel, CSV; in phiếu xả băng có vị trí dao; mm hoặc inch; kg, tấn hoặc lb; tiếng Việt hoặc tiếng Anh. Chạy trên máy của
  bạn, dữ liệu không đi đâu cả.

## Chạy

Cần có [Docker](https://docs.docker.com/get-started/get-docker/) kèm Compose. Trong thư mục này:

```bash
docker compose up -d --build
```

Lần dựng đầu mất vài phút và cần mạng. Sau đó không cần mạng nữa. Mở **http://localhost:8460**, chọn *Đợt mới* rồi chọn một trong hai bộ dữ liệu mẫu. Đổi
ngôn ngữ ở góc trên bên phải.

Dừng bằng `docker compose down`. Dữ liệu vẫn nằm trong Docker volume `coilmin_data`.

## Lập một kế hoạch

1. **Dây chuyền:** nhập giới hạn máy của bạn (khổ, số dao, phế biên theo độ dày, chi phí gá dao). Giá trị có sẵn chỉ là
   [ước đoán có nguồn](docs/DEFAULTS.md), không phải số của xưởng bạn.
2. **Dữ liệu:** thả vào hai tệp Excel hoặc CSV (cuộn, đơn hàng). Coilmin đoán cột và đơn vị, hãy kiểm tra trước khi nhận.
3. **Kế hoạch:** chọn thời gian chạy rồi bắt đầu. Kế hoạch đầu tiên có sau vài giây và tốt dần lên, dừng lúc nào cũng được.
4. **So sánh:** nhập kế hoạch đã chạy để thấy chênh lệch bằng tiền.
5. **In hoặc xuất:** phiếu xả băng PDF, kế hoạch Excel hoặc CSV, chứng nhận.

## Nên tin đến đâu

* **Mức sàn được chứng minh, còn kế hoạch thì không tự nhận là tốt nhất.** Khoảng cách giữa hai số là phần tiền *có thể* còn tiết kiệm được.
* Riêng hao hụt kim loại, khoảng cách thường nhỏ. Với tổng chi phí, khoảng cách lớn hơn, vì mức sàn chỉ tính tối đa một lần gá dao cho mỗi nhóm cuộn.
* Dữ liệu mẫu và "kế hoạch lập tay" trong đó là **do chúng tôi tạo ra**. Chúng cho thấy phần mềm chạy thế nào, không phải bạn sẽ tiết kiệm được bao nhiêu.
* Dải dư giữ lại luôn là toàn bộ phần dư. Vì vậy hai cuộn khác khổ cùng giữ phần dư được tính là hai lần gá dao, dù các dải khác giống nhau.
* Chưa có: thứ tự chạy trong ngày, nhiều dây chuyền trong một kế hoạch, cuộn giấy và màng.

## Tự kiểm tra một chứng nhận

Tải chứng nhận của kế hoạch về. Trang HTML tự kiểm tra khi bạn mở nó. Với tệp JSON thì cần Python 3.10 trở lên, không cần cài thêm gói nào:

```bash
python3 checker/python/coilmin_check.py plan.json
```

Cách mở cho đồng nghiệp dùng chung, sao lưu và giới hạn: xem [README.md](README.md). Phân tích kinh doanh: [docs/BUSINESS.md](docs/BUSINESS.md).

## Giấy phép

Bản quyền (c) 2026 Phan Văn Toàn. Bảo lưu mọi quyền. Coilmin là phần mềm độc quyền: muốn dùng, sao chép hoặc chuyển giao phải có hợp đồng bằng văn bản, xem
[LICENSE](LICENSE). Người nhận chứng nhận được tự do kiểm tra nó. Phần mềm của bên thứ ba: [THIRD_PARTY.md](THIRD_PARTY.md).
