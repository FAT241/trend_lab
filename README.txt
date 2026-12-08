TREND LAB — HỆ THỐNG THU THẬP TIKTOK VÀ AI CỤC BỘ

1. Chạy ở đâu
Ubuntu VMware: /mnt/new_images/trend-lab
Dashboard: http://192.168.242.129:8080
Blog: http://192.168.242.129:8080/blog
Nhật ký: http://192.168.242.129:8080/logs
Quản trị: http://192.168.242.129:8080/admin
Tài liệu bảo vệ Ubuntu: /technology trên cùng server.
AI: Ollama trên Windows, chỉ bind địa chỉ adapter VMware 192.168.242.1:11434.
Runtime, mô hình và watchdog Windows: C:\Users\Lenovo\Documents\Codex\TrendLabRuntime
Task Scheduler: TrendLab-LocalAI, khởi động khi người dùng Windows đăng nhập.
Không thuê máy chủ cloud. TikTok là nguồn; ntfy.sh là kênh gửi thông báo.

2. Dữ liệu thật và giới hạn
Nguồn khám phá: bảng hashtag và video công khai của TikTok Creative Center,
khu vực VN, cửa sổ 7 và 30 ngày. Danh sách ẩn danh có thể bị giới hạn.
Nguồn theo dõi: trang video TikTok công khai; lấy caption, lượt xem, lượt thích,
bình luận và chia sẻ. Không tải video và không làm tăng tương tác.
Mỗi mẫu giữ observed_at, provider, worker_id và job_id để truy vết.
Creative Center có độ trễ báo cáo. Trang video không công bố lúc cập nhật bộ đếm.
Lịch tìm video mới là 15 phút/lần; tối đa 5 video ưu tiên được lên lịch mỗi 2 phút.
Các khoảng này không phải tần suất TikTok cập nhật bộ đếm. Xem FAST-UPDATES.txt.
Chỉ kết luận trong tập video/hashtag được theo dõi, không đại diện toàn TikTok.
Nếu bị yêu cầu đăng nhập, CAPTCHA hoặc đổi cấu trúc, ghi lỗi và thử lại có giới hạn.
Không vượt CAPTCHA, không giả chữ ký truy cập, không dùng dữ liệu giả để thay thế.
Thêm URL video công khai qua /admin để theo dõi thêm tối đa 20 video.

3. Cách xử lý
Scheduler tạo tác vụ -> PostgreSQL queue -> hai crawler -> observations.
SELECT FOR UPDATE SKIP LOCKED chia việc; lease 5 phút, heartbeat 15 giây.
Tác vụ chưa xong được nhận lại khi lease hết hạn; token chống worker cũ ghi đè.
Lỗi thử tối đa 6 lần, backoff tối đa 1 giờ; hết lượt thì giữ trạng thái dead.
Gom chủ đề từ hashtag caption, loại hashtag quá chung, lưu riêng từng nguồn.
Video chỉ tính tốc độ tăng từ bộ đếm toàn thời gian của cùng video/cùng nguồn,
với hai mẫu cách nhau ít nhất 90 giây (với lịch theo dõi nhanh 120 giây). Bộ đếm giảm không bị đổi thành tăng.
Điểm nhóm = 40/sqrt(rank) + min(30,4*log10(max(1,views)))
             + min(30,max(0,growth_pct)*0.3), giới hạn 100.
growth_pct là biến động chỉ số phổ biến theo ngày cho hashtag; với video là
ước lượng tăng bộ đếm mỗi giờ trên các video có đủ hai mẫu cùng nguồn.
Bộ đếm công khai có thể đã được TikTok làm tròn/cache; không suy ra mọi lượt xem.
Đây là heuristic của đồ án; thứ hạng và quy mô không tự chứng minh xu hướng mới.
AI local viết bài từ gói evidence, trả JSON có nguồn cho từng đoạn.
Bảng số liệu trong bài do server dựng từ database, không lấy số AI tự nghĩ ra.
Không giới hạn bài mỗi ngày. Lên lịch một chủ đề đủ ngữ cảnh mỗi 10 phút; chống trùng nội dung nguồn, cùng chủ đề cách ít nhất 6 giờ.
Nếu caption, bộ đếm, thứ hạng và đường xu hướng của chủ đề không thay đổi,
không đăng lại chỉ vì hệ thống vừa lấy thêm một mẫu giống hệt.
Không có AI thì không xuất bản bài giả; tác vụ chờ/thử lại và ghi lỗi.
Thông báo dùng hàng đợi bền vững. HTTP gửi ít nhất một lần: crash đúng lúc sau
khi gửi nhưng trước khi lưu biên nhận có thể gây lặp thông báo; bài blog vẫn duy nhất.

4. Vận hành trên Ubuntu
cd /mnt/new_images/trend-lab
docker compose ps
docker compose logs --tail 100 crawler-1
sudo systemctl status trend-lab
sudo journalctl -u trend-lab -f
sudo systemctl restart trend-lab
docker compose exec db psql -U trend -d trend

File .env trên VM chứa mã quản trị và cấu hình ntfy/Telegram; quyền 600.
Không đưa file này hoặc mật khẩu SSH vào Git, ảnh chụp hay báo cáo công khai.
Mã nguồn bàn giao không chứa mật khẩu tài khoản fat.
API POST và CRUD phải có Authorization: Bearer <ADMIN_TOKEN>.
Giao diện /admin giữ token trong bộ nhớ trang, không lưu localStorage.
Trang HTTP dùng trong mạng riêng; không công khai cổng quản trị ra Internet.

5. Treo 2–3 tuần
Lịch sử mẫu và log ứng dụng giữ ít nhất 30 ngày; bài blog giữ lâu dài.
Dữ liệu PostgreSQL và backup nằm trên ổ thứ hai, không nằm trong lớp container.
Docker log mỗi container tối đa 3 file x 10 MB; backup hằng ngày giữ khoảng 8 ngày.
Backup ở cùng máy giúp khôi phục thao tác sai, không bảo vệ khi ổ đĩa vật lý hỏng.
Theo dõi dung lượng, số tác vụ dead, heartbeat và thời gian mẫu gần nhất mỗi ngày.
Máy thật phải bật và có mạng. Cắm sạc. Không sleep; đóng nắp laptop có thể sleep
tùy cấu hình Windows. Không hứa hệ thống vẫn chạy khi mất điện hoặc máy thật tắt.
systemd tự chạy khi Ubuntu boot. AI watchdog chạy trên Windows sau khi đăng nhập.
Nếu Windows restart, phải đảm bảo VM cũng được bật lại; watchdog không tự tạo VM.
Không cần mở cửa sổ terminal để giữ container chạy.

6. Backup và kiểm tra restore
Backup service chạy pg_dump custom, tạo file .dump sau khi ghi thành công.
Liệt kê: ls -lh backups/
Xem archive: docker compose exec backup pg_restore --list /backups/TEN_FILE.dump
Chỉ thử restore vào database kiểm thử mới; không restore đè database đang thu thập.

7. Chuyển sang ba máy khác
Giai đoạn hiện tại mô phỏng nhiều dịch vụ trên một VM.
Giữ db, scheduler, web, notifier trên máy chủ chính. Chạy crawler trên các Ubuntu
khác với cùng image và DATABASE_URL trỏ DB qua LAN/VPN riêng; WORKER_ID duy nhất.
Không mở PostgreSQL ra Internet. Giới hạn cổng chỉ tới IP worker được phép.
Writer nối DB nội bộ và Ollama trên máy có GPU. Các URL đều cấu hình bằng env.
Sau khi chia máy, kiểm thử lease, mất mạng và heartbeat lại trên mạng thực tế.

8. Phạm vi đối tượng
Đã có thiết kế cho tính toán, GET/POST API, API server, database nội bộ,
dashboard, monitoring, log, AI local, Docker, Ubuntu automation/virtualization,
trang quản trị và CRUD danh sách video theo dõi.
ntfy là kênh thông báo chính. Telegram cần bot token/chat ID riêng mới hoạt động;
không dùng bot Telegram liên lạc của Codex cho đồ án.
Cloudflare Quick Tunnel hiện bật qua gateway; Docker Hub và bot Telegram tương tác chưa triển khai.
Không coi các mục chưa cấu hình/kiểm thử là đã hoàn thành.

9. Bảo vệ lý thuyết Ubuntu
Chọn systemd + journald: service dependency, boot target, restart policy,
StandardOutput=journal và journalctl lọc theo unit/thời gian.
Phân biệt restart tiến trình, phục hồi tác vụ và tính sẵn sàng toàn hệ thống.
Các container chạy app bằng UID 10001, không root, filesystem read-only,
drop toàn bộ Linux capabilities và no-new-privileges.
Database không publish ra LAN; cổng 55432 chỉ bind 127.0.0.1 của VM.
PostgreSQL là điểm tập trung hiện tại, chưa có HA database.

Nguồn tham khảo chính thức
https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html
https://www.freedesktop.org/software/systemd/man/latest/journalctl.html
https://www.postgresql.org/docs/16/sql-select.html
https://docs.docker.com/compose/
https://docs.ollama.com/api
https://docs.ntfy.sh/publish/

Bổ sung bản giao diện/AI ngày 29/11/2026
- Sidebar và menu mobile; biểu đồ hoạt động, donut trạng thái, thanh worker và điểm chủ đề.
- Tìm/lọc chủ đề, xem thêm danh sách, trang chi tiết và biểu đồ bộ đếm video.
- Blog có hai ảnh minh họa trừu tượng được tạo riêng, tìm bài và mục lục.
- AI đổi sang qwen2.5:7b local. Bài mới có giải thích chủ đề, giả thuyết,
  câu mở đầu thử nghiệm, cách triển khai, cách đo và câu hỏi nghiên cứu.
- Nguồn thiếu ngữ cảnh được giữ ở Bàn biên tập AI; không ép xuất bản cho đủ số.
- Các bài cũ được ghi rõ thuộc phiên bản trước, không tự coi đã được viết lại.
- Chi tiết hình ảnh, kiểm tra và giới hạn: UI-AND-EDITORIAL.txt.

Xem trạng thái và log ngay trong CMD
1. Trên Windows gõ: ssh fat
2. Sau khi vào Ubuntu gõ: start
Lệnh start hiện link, trạng thái container, log thật liên tục và dòng trạng thái
mỗi 30 giây (web, heartbeat dịch vụ, số mẫu và hàng đợi).
Ctrl+C thoát xem log; dịch vụ systemd và container vẫn chạy nền.
Dòng trạng thái không có nghĩa nguồn TikTok vừa cập nhật; xem thời gian mẫu gần nhất.

Mở rộng TikTok và chất lượng bài AI
Xem TIKTOK-QUALITY.txt. Trang /report có phạm vi từng nhóm nội dung và chấm bài;
/admin có biểu mẫu người đọc chấm 1–5 kèm nhận xét. Điểm AI và trợ lý tách khỏi
đánh giá của người dùng. Chưa có đánh giá của người dùng thì không điền điểm giả.

Ảnh bìa TikTok
Blog ưu tiên ảnh bìa của video được chính bài đó dẫn nguồn, lưu nội bộ để phục vụ
ổn định; có tên tác giả và link nguồn. Bài chưa có ảnh dùng minh họa AI có nhãn.
Chi tiết và lệnh lấy ảnh cho bài đã có: VIDEO-COVERS.txt.

KẾT NỐI BA MÁY PHỤ VÀ TÍNH CÔNG VIỆC
Máy 1 giữ PostgreSQL, scheduler, AI GPU và các worker dự phòng. Máy 2 nhận collect và monitor; máy 3 nhận refresh_video và cache_cover; máy 4 chạy web và notifier.
Heartbeat 15 giây; sau khoảng 45 giây không có heartbeat của đúng vai trò, worker máy 1 được nhận loại việc tương ứng. Lease tác vụ thường 90 giây, AI 5 phút, gia hạn mỗi 15 giây. Không hủy job máy 1 đang làm khi máy phụ trở lại.
Gateway ưu tiên web 100.107.92.5:8080 và dự phòng web máy 1. Nginx kiểm tra cấu hình đã qua, hiện phục vụ dự phòng máy 1 vì máy 4 chưa online.
GET /api/nodes cung cấp vai trò, job đang làm và khối lượng thật theo máy thực hiện; /logs lọc node 1–4 và cập nhật khoảng 15 giây. Lịch sử trước khi chia máy tính về máy 1; máy 1 làm thay được tính cho máy 1. Thống kê tác vụ/mẫu/log dựa trên dữ liệu còn lưu 30 ngày; bài blog giữ lâu dài; lượt HTTP đếm tích lũy từ lúc bật chức năng. Không dùng job để suy ra công sức viết code.
Gói riêng: /home/fat/trend-onboarding/trend-node2.tar.gz, trend-node3.tar.gz, trend-node4.tar.gz. Image dùng chung và SHA256 ở cùng thư mục. Tất cả quyền 600, thư mục 700. Tải qua dịch vụ Tailscale 100.95.10.103:8090 theo whitelist; không qua Cloudflare hay SSH fat. Mỗi node dùng login DB riêng, không có private key SSH/ADMIN_TOKEN.
30 kiểm thử đã qua, gồm nhận lại lease và ghi công việc cho đúng máy thực hiện. Ba máy phụ chưa được nghiệm thu trên máy thật; cần chủ máy bật VM, nhận chia sẻ Tailscale và chạy gói đúng NODE_ID.
Hướng dẫn bàn giao: HUONG_DAN_3_MAY_PHU_KET_NOI_TREND_LAB.docx.
