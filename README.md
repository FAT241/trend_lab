# Trend Lab

Hệ thống tự động thu thập dữ liệu xu hướng từ **YouTube Data API v3**, phân tích tốc độ tăng trưởng, sử dụng **AI cục bộ (Ollama)** để viết bài blog phân tích kèm dẫn chứng số liệu từ cơ sở dữ liệu, và hiển thị trên **giao diện Web (FastAPI)**.

---

## Tính năng chính

- **Thu thập dữ liệu YouTube tự động**: Khám phá video/kênh qua YouTube Data API v3 (`youtube.py`, `creator_discovery.py`, `search_discovery.py`), theo dõi lượt xem, lượt thích, bình luận và quản lý hạn mức tìm kiếm (search budget).
- **Phát hiện & chấm điểm xu hướng**: Gom nhóm chủ đề, tính tốc độ tăng trưởng từ các mẫu quan sát cùng nguồn và xếp hạng điểm xu hướng (`detection.py`, `trends.py`, `analytics.py`).
- **AI viết blog có kiểm chứng**: Worker `writer` dùng mô hình Ollama cục bộ để sinh bài viết từ gói bằng chứng (evidence) và trích xuất bảng số liệu trực tiếp từ PostgreSQL, tránh bịa số liệu (`ai.py`, `quality.py`, `evaluate_articles.py`).
- **Giao diện Web & API đầy đủ**: Dashboard trực quan, trang Blog, trang chi tiết xu hướng, báo cáo chất lượng, nhật ký hoạt động theo worker/node và trang quản trị (`/admin`).
- **Hàng đợi bền vững & đa worker**: Điều phối tác vụ qua PostgreSQL (`SELECT FOR UPDATE SKIP LOCKED`) với cơ chế lease, heartbeat và retry backoff.
- **Thông báo & sao lưu tự động**: Gửi thông báo qua `ntfy` hoặc Telegram (`notifier`) và tự động `pg_dump` định kỳ (`backup`).

---

## Kiến trúc hệ thống

Dự án chạy theo mô hình microservices qua Docker Compose (`compose.yaml`):

| Dịch vụ | Vai trò |
| :--- | :--- |
| `db` | PostgreSQL 16 lưu dữ liệu quan sát, hàng đợi job, bài viết blog, log và trạng thái runtime |
| `scheduler` | Lên lịch thu thập định kỳ, làm mới video ưu tiên/nền, lên lịch viết bài AI và dọn dữ liệu cũ |
| `crawler-1`, `crawler-2` | Worker thu thập dữ liệu từ YouTube Data API v3 |
| `writer` | Worker gọi Ollama API cục bộ để tổng hợp dữ liệu và viết bài blog |
| `media` | Worker tải và lưu cache ảnh bìa video nội bộ |
| `notifier` | Worker gửi thông báo khi có bài viết mới hoặc cảnh báo hệ thống |
| `web` | Ứng dụng web FastAPI + Uvicorn (cổng `8080`) |
| `gateway` | Reverse proxy Nginx đứng trước `web` (cổng `8080`) |
| `cloudflared` | Cloudflare Quick Tunnel kết nối tới `gateway` |
| `backup` | Sao lưu PostgreSQL định kỳ bằng `pg_dump` |

---

## Công nghệ sử dụng

- **Backend & Web**: Python, FastAPI, Uvicorn, Jinja2, `httpx`, `psycopg`
- **Cơ sở dữ liệu**: PostgreSQL 16
- **AI cục bộ**: Ollama (mặc định cấu hình `OLLAMA_MODEL=qwen3:8b`)
- **Hạ tầng & Triển khai**: Docker, Docker Compose, Nginx, Cloudflare Tunnel

---

## Cấu trúc thư mục

```text
trend_lab/
├── app/                    # Mã nguồn chính (API, web, crawler, AI writer, scheduler)
│   ├── static/             # CSS, JS, hình ảnh giao diện
│   └── templates/          # Giao diện HTML (Jinja2)
├── deploy/                 # Script triển khai, schema SQL, cấu hình Nginx, systemd, worker
├── tests/                  # Kiểm thử tự động và script xác minh API/restore
├── compose.yaml            # Cấu hình Docker Compose chính
├── compose.override.yaml   # Cấu hình bind cổng PostgreSQL qua Tailscale/loopback
├── Dockerfile              # Image cho ứng dụng Python
├── requirements.txt        # Các thư viện Python chính
└── .env.example            # Mẫu biến môi trường
```

---

## Hướng dẫn cài đặt và chạy

### 1. Yêu cầu hệ thống

- Docker & Docker Compose
- Ollama đang chạy (trên máy host hoặc máy có GPU trong mạng nội bộ)
- Khóa API YouTube Data API v3 (`YOUTUBE_API_KEY`)

### 2. Cấu hình biến môi trường

Sao chép file mẫu `.env.example` thành `.env` và điền đầy đủ thông tin:

```bash
cp .env.example .env
```

Các biến quan trọng trong `.env`:

| Biến | Mô tả |
| :--- | :--- |
| `POSTGRES_PASSWORD` | Mật khẩu kết nối PostgreSQL |
| `ADMIN_TOKEN` | Token xác thực cho các API quản trị (`Authorization: Bearer <ADMIN_TOKEN>`) |
| `YOUTUBE_API_KEY` | API key của YouTube Data API v3 |
| `OLLAMA_URL` | Địa chỉ dịch vụ Ollama (ví dụ `http://192.168.242.1:11434`) |
| `OLLAMA_MODEL` | Tên mô hình Ollama sử dụng (ví dụ `qwen3:8b`) |
| `COUNTRY` | Mã quốc gia thu thập xu hướng (mặc định `VN`) |
| `PUBLIC_URL` | URL công khai của web server |
| `NTFY_URL`, `NTFY_TOPIC`, `NTFY_TOKEN` | Cấu hình gửi thông báo qua ntfy |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Cấu hình gửi thông báo qua Telegram (tùy chọn) |

> **Lưu ý bảo mật:** Không commit file `.env`, thư mục `data/`, `backups/` hay `backups-youtube/` lên GitHub.

### 3. Khởi chạy bằng Docker Compose

```bash
docker compose up -d --build
```

Kiểm tra trạng thái các container và xem log:

```bash
docker compose ps
docker compose logs -f web crawler-1 writer
```

### 4. Chạy kiểm thử

```bash
python -m unittest discover -s tests
```

---

## Các trang Web & API chính

### Giao diện Web

- `/` — Dashboard tổng quan xu hướng, worker và biểu đồ hoạt động
- `/blog` — Danh sách bài viết phân tích do AI tổng hợp
- `/blog/{slug}` — Chi tiết bài viết kèm bảng số liệu và nguồn video
- `/trends/{trend_id}` — Chi tiết chủ đề xu hướng
- `/data` — Dữ liệu video đang theo dõi
- `/report` — Báo cáo và đánh giá chất lượng nội dung
- `/logs` — Nhật ký hoạt động của các worker/node
- `/admin` — Trang quản trị (quản lý watchlist, kích hoạt crawl, đánh giá bài viết)
- `/technology` — Trang tổng quan kỹ thuật

### Một số API tiêu biểu

- `GET /healthz` — Kiểm tra trạng thái sống của dịch vụ web
- `GET /api/status` — Trạng thái hệ thống và hàng đợi
- `GET /api/trends`, `GET /api/topic-rankings` — Dữ liệu xu hướng và xếp hạng chủ đề
- `GET /api/posts`, `GET /api/posts/{post_id}/metrics` — Danh sách bài viết và chỉ số bài viết
- `GET /api/videos`, `GET /api/videos/{entity_id}/history` — Danh sách video và lịch sử bộ đếm
- `GET /api/nodes`, `GET /api/logs`, `GET /api/observations.csv` — Trạng thái node, log và xuất CSV
- `POST /api/admin/trigger-crawl` — Kích hoạt thu thập dữ liệu (cần `ADMIN_TOKEN`)
- `GET/POST/PUT/DELETE /api/admin/watchlist` — Quản lý danh sách video theo dõi (cần `ADMIN_TOKEN`)
