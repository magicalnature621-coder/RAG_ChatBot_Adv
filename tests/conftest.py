import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# Point the app at a throwaway database before any backend module is imported,
# so tests never touch data/college_rag.db.
os.environ["COLLEGE_RAG_DB_PATH"] = os.path.join(
    tempfile.mkdtemp(prefix="campusbot_test_"), "test.db"
)

for name in (
    "DATABASE_URL",
    "POSTGRES_URL",
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "VERCEL",
    "ADMIN_ID",
    "APP_ENV",
):
    os.environ.pop(name, None)
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["APP_ENV"] = "test"
if os.getenv("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
