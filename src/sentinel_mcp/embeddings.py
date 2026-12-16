import os

from dotenv import load_dotenv
from langchain_google_genai import GoogleGenerativeAIEmbeddings


load_dotenv()

GOOGLE_API_KEY = (
    os.getenv("GEMINI_API_KEY", "").strip()
    or os.getenv("GOOGLE_API_KEY", "").strip()
)
if not GOOGLE_API_KEY:
    raise RuntimeError("GEMINI_API_KEY or GOOGLE_API_KEY must be set")

embeddings = GoogleGenerativeAIEmbeddings(
    model="models/gemini-embedding-2",
    output_dimensionality=768,
    google_api_key=GOOGLE_API_KEY,
)


def _validate_text(text: str) -> str:
    text = text.strip()
    if not text:
        raise ValueError("Embedding text must not be empty")
    return text


def embed_document(text: str) -> list[float]:
    return embeddings.embed_documents([_validate_text(text)])[0]


def embed_query(text: str) -> list[float]:
    return embeddings.embed_query(_validate_text(text))
