# Coilmin

[English](README.md) · [Trang giới thiệu có hình](https://givoxxs.github.io/coilmin-demo/) · [Dùng trong kinh doanh](COMMERCIAL.md#dùng-coilmin-trong-kinh-doanh)

Coilmin lập kế hoạch xả băng cho xưởng gia công thép cuộn và nhôm cuộn. Bạn nhập danh sách đơn hàng và danh sách cuộn trong kho. Coilmin tính xem nên
cắt cuộn nào thành những khổ băng nào để tốn càng ít tiền càng tốt, và chứng minh một **mức tối thiểu**: với cùng các cuộn, đơn hàng và quy tắc đó, không kế
hoạch nào tốn ít hơn số tiền này.

![Một kế hoạch xả băng trong Coilmin, làm từ dữ liệu mẫu](docs/img/plan-vi.webp)

* **Biết kế hoạch thật sự tốn bao nhiêu.** Biên xén, băng dư, đầu và đuôi cuộn, canh dao, lên xuống cuộn, giao thiếu: tất cả đều tính ra tiền.
* **So với thực tế đã cắt.** Nhập cách xưởng đã cắt tuần trước để xem hao hụt bao nhiêu, nếu theo Coilmin thì bao nhiêu, và mức tối thiểu là bao nhiêu.
* **Sửa được mọi chỗ.** Khóa một cuộn, cấm cắt đơn này từ cuộn kia, tự thêm bớt băng. Chi phí và quy tắc được tính lại ngay.
* **Biết nên mua cuộn khổ nào.** So sánh các khổ cuộn cho những đơn hàng chưa giao.
* **Không cần tin, cứ kiểm tra.** Mỗi kế hoạch có một chứng nhận. Hai chương trình kiểm tra độc lập, không dùng chung mã với phần lập kế
  hoạch, tính lại chi phí và mức tối thiểu từ đầu.
* **Hợp với xưởng.** Đọc và ghi Excel, CSV. In phiếu xả băng có vị trí dao. Dùng mm hoặc inch, kg, tấn hoặc lb, tiếng Việt hoặc tiếng Anh. Coilmin chạy
  trên máy của bạn, dữ liệu không gửi đi đâu cả.

## Cài và chạy

Dùng phi thương mại thì miễn phí. Công ty được dùng thử 30 ngày, sau đó cần giấy phép, xem [COMMERCIAL.md](COMMERCIAL.md#dùng-coilmin-trong-kinh-doanh).

Máy cần có [Docker](https://docs.docker.com/get-started/get-docker/) kèm Compose. Mở cửa sổ lệnh trong thư mục này rồi chạy:

```bash
docker compose up -d --build
```

Lần đầu mất vài phút và cần có mạng. Những lần sau không cần mạng nữa. Mở **http://localhost:8460**, bấm *Tạo lô mới* rồi chọn một trong hai bộ dữ liệu
mẫu. Nút đổi ngôn ngữ nằm ở góc trên bên phải.

Muốn dừng thì chạy `docker compose down`. Dữ liệu vẫn được giữ trong Docker volume `coilmin_data`.

## Lập một kế hoạch

1. **Dây chuyền xả băng:** nhập giới hạn của máy (khổ cuộn, số vết cắt, bề rộng xén biên theo độ dày) và các chi phí. Các số có sẵn chỉ là
   [ước đoán có ghi nguồn](docs/DEFAULTS.md), không phải số liệu của xưởng bạn.
2. **Dữ liệu đầu vào:** nhập hai tệp Excel hoặc CSV, một tệp cuộn và một tệp đơn hàng. Coilmin tự đoán cột và đơn vị, bạn kiểm tra lại rồi hãy nhập. Đơn nào
   không có cuộn phù hợp sẽ được liệt kê kèm lý do.
3. **Kế hoạch cắt:** chọn thời gian tính rồi bấm *Lập kế hoạch*. Vài giây sau đã có kế hoạch đầu tiên. Trong lúc chạy tiếp, Coilmin tìm
   thêm kế hoạch tốt hơn. Bạn dừng lúc nào cũng được.
4. **So sánh thực tế:** nhập cách xưởng đã cắt trong thực tế để xem chênh lệch bao nhiêu tiền.
5. **In hoặc xuất tệp:** phiếu xả băng PDF, bảng kế hoạch Excel hoặc CSV, chứng nhận.

## Những điều cần biết trước khi tin vào con số

* **Mức tối thiểu đã được chứng minh, nhưng Coilmin không nói kế hoạch của mình là tốt nhất.** Lấy chi phí của kế hoạch trừ đi mức tối
  thiểu thì ra số tiền nhiều nhất *có thể* còn giảm được.
* Với riêng hao hụt thép, chênh lệch này thường nhỏ. Với tổng chi phí thì lớn hơn, vì khi tính mức tối thiểu, Coilmin chỉ tính nhiều nhất một lần canh
  dao cho mỗi nhóm cuộn có thể dùng chung bộ dao, còn thực tế thường phải canh dao nhiều lần hơn.
* **Cho chạy lâu hơn thì kế hoạch thường rẻ hơn.** Với dữ liệu mẫu, kế hoạch tính trong 20 giây có thể đắt hơn tới 4% so với kế hoạch tính trong một
  phút. Mọi [số liệu đo](docs/BENCHMARKS.md) đều được công bố, kể cả những chỗ Coilmin thua.
* Dữ liệu mẫu, kể cả phần thực tế đã cắt trong đó, là **do chúng tôi tự đặt ra**. Dữ liệu này cho thấy phần mềm hoạt động thế nào, không cho biết bạn sẽ
  tiết kiệm được bao nhiêu.
* Nếu giữ băng dư thì Coilmin giữ toàn bộ phần khổ còn thừa. Hai cuộn khác khổ sẽ có băng dư rộng hẹp khác nhau, nên được tính là hai lần canh
  dao, dù các băng cắt cho đơn hàng giống hệt nhau.
* Coilmin chưa làm được: xếp lịch chạy trong ngày, lập một kế hoạch cho nhiều dây chuyền, và cắt cuộn giấy hay cuộn màng.

## Tự kiểm tra một chứng nhận

Hãy tải chứng nhận của kế hoạch về. Nếu là trang HTML thì chỉ cần mở ra, trang sẽ tự kiểm tra. Nếu là tệp JSON thì cần Python 3.10 trở lên, không phải
cài thêm gì:

```bash
python3 checker/python/coilmin_check.py plan.json
```

Cách mở cho đồng nghiệp dùng chung, cách sao lưu và các giới hạn: xem [README.md](README.md), viết bằng tiếng Anh.

## Giấy phép

Bản quyền (c) 2026 Phan Văn Toàn. Mã nguồn mở cho mọi người đọc, dùng, sửa và chia sẻ, miễn là không nhằm mục đích thương mại, theo
[PolyForm Noncommercial License 1.0.0](LICENSE). Muốn dùng trong kinh doanh thì cần xin giấy phép có trả phí:
[COMMERCIAL.md](COMMERCIAL.md#dùng-coilmin-trong-kinh-doanh) ghi rõ thế nào là dùng trong kinh doanh và hỏi ở đâu. Phần mềm của bên thứ ba vẫn theo giấy phép
riêng: [THIRD_PARTY.md](THIRD_PARTY.md).
