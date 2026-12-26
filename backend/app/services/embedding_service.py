
from openai import OpenAI

from backend.app.core.config import settings


class EmbeddingService:
    """Generate embeddings using the configured OpenAI model."""

    def __init__(self) -> None:
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is not configured")

        self.client = OpenAI(
            api_key=settings.openai_api_key.get_secret_value()
        )
        self.model = settings.embedding_model
        self.dimensions = settings.embedding_dimensions

    def embed_text(self, text: str) -> list[float]:
        if not text or not text.strip():
            raise ValueError("Cannot embed empty text")

        response = self.client.embeddings.create(
            model=self.model,
            input=text,
            dimensions=self.dimensions,
        )

        embedding = response.data[0].embedding

        if len(embedding) != self.dimensions:
            raise RuntimeError(
                f"Expected {self.dimensions} dimensions, "
                f"received {len(embedding)}"
            )

        return embedding
