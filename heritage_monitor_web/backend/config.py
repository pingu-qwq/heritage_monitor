import os
import sys

if getattr(sys, "frozen", False):
    BASE_DIR = sys._MEIPASS
    DB_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DB_DIR = BASE_DIR

DATABASE_PATH = os.path.join(DB_DIR, "inspection.db")
SIMULATOR_INTERVAL = 1.5

DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "**********")
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-v4-pro"
