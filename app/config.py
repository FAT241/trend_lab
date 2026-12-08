import os

DB = os.environ['DATABASE_URL']
WORKER = os.getenv('WORKER_ID', 'local')
ROLE = os.getenv('ROLE', 'web')
NODE_ID = os.getenv('NODE_ID','1')
COUNTRY = os.getenv('COUNTRY', 'VN')
POLL = max(300, int(os.getenv('POLL_SECONDS', '900')))
FAST_POLL = max(120,int(os.getenv('FAST_POLL_SECONDS','120')))
FAST_LIMIT = max(1,min(5,int(os.getenv('FAST_VIDEO_LIMIT','5'))))
BACKGROUND_LIMIT = max(1,min(20,int(os.getenv('BACKGROUND_VIDEO_LIMIT','20'))))
RETENTION = max(30, int(os.getenv('RETENTION_DAYS', '30')))
MIN_SCORE = float(os.getenv('MIN_TREND_SCORE', '50'))
OLLAMA_URL = os.getenv('OLLAMA_URL', 'http://192.168.242.1:11434').rstrip('/')
MODEL = os.getenv('OLLAMA_MODEL', 'qwen3:8b')
PUBLIC_URL = os.getenv('PUBLIC_URL', 'http://localhost:8080').rstrip('/')
NTFY_URL = os.getenv('NTFY_URL', 'https://ntfy.sh').rstrip('/')
NTFY_TOPIC = os.getenv('NTFY_TOPIC', '')
NTFY_TOKEN = os.getenv('NTFY_TOKEN', '')
TELEGRAM_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
TELEGRAM_CHAT = os.getenv('TELEGRAM_CHAT_ID', '')
ADMIN_TOKEN = os.getenv('ADMIN_TOKEN', '')

