import hashlib
import math
import re
from typing import Protocol
from opspilot.services.providers import guard_provider, provider_call, ProviderError


def tokens(text):
    return re.findall(r"[^\W_]+", text.lower(), re.UNICODE)


class Embeddings(Protocol):
    identity: str
    dimensions: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class DeterministicEmbeddings:
    """Hashed lexical vectors: test plumbing, NOT learned semantic embeddings."""
    identity = "deterministic:hashed-lexical-v1:256"
    dimensions = 256

    def embed_query(self, text):
        vector = [0.0] * self.dimensions
        for token in tokens(text):
            digest = hashlib.sha256(token.encode()).digest()
            vector[int.from_bytes(digest[:4], "big") % self.dimensions] += 1.0
        norm = math.sqrt(sum(v*v for v in vector)) or 1.0
        return [v/norm for v in vector]

    def embed_documents(self, texts):
        return [self.embed_query(text) for text in texts]


class OpenAIEmbeddingProvider:
    def __init__(self, settings):
        guard_provider(settings, "openai")
        from langchain_openai import OpenAIEmbeddings
        if not settings.openai_api_key or not settings.openai_api_key.get_secret_value():
            raise ValueError("OPENAI_API_KEY required for live embeddings")
        from opspilot.services.quota import RequestControls
        self.controls=RequestControls(settings,"embedding",settings.openai_embedding_model)
        self.retries=settings.ai_max_retries
        self.dimensions = settings.openai_embedding_dimensions
        self.identity = f"openai:{settings.openai_embedding_model}:{self.dimensions}"
        self.client = OpenAIEmbeddings(model=settings.openai_embedding_model, dimensions=self.dimensions,
            api_key=settings.openai_api_key, request_timeout=settings.opspilot_embedding_timeout,
            max_retries=0, check_embedding_ctx_length=False)

    def embed_documents(self, texts):
        return provider_call(lambda:self.controls.call(lambda:self.client.embed_documents(texts),sum(len(t.encode()) for t in texts),lambda r:None),self.retries)

    def embed_query(self, text):
        return provider_call(lambda:self.controls.call(lambda:self.client.embed_query(text),len(text.encode()),lambda r:None),self.retries)


class GeminiEmbeddingProvider:
    """Learned semantic embeddings from the Gemini Developer API, never a hash/test fallback."""
    def __init__(self, settings):
        guard_provider(settings, "gemini")
        from google import genai
        from google.genai import types
        from opspilot.services.quota import RequestControls
        self.controls = RequestControls(settings,"embedding",settings.gemini_embedding_model)
        self.model = settings.gemini_embedding_model
        self.dimensions = settings.gemini_embedding_dimensions
        self.identity = f"gemini:{self.model}:{self.dimensions}:retrieval-l2-v1"
        self.retries = settings.ai_max_retries
        self.client = genai.Client(api_key=settings.gemini_api_key.get_secret_value(), vertexai=False,
            http_options=types.HttpOptions(base_url="https://generativelanguage.googleapis.com",
                timeout=int(settings.opspilot_embedding_timeout*1000), retry_options=types.HttpRetryOptions(attempts=1)))

    def _embed(self, texts, task_type):
        from google.genai import types
        def usage(response):
            value=getattr(response,"usage_metadata",None)
            reported={name:getattr(value,source) for name,source in
                (("input_tokens","prompt_token_count"),("output_tokens","response_token_count"),("total_tokens","total_token_count"))
                if isinstance(getattr(value,source,None),int)}
            count=getattr(getattr(response,"metadata",None),"billable_character_count",None)
            if isinstance(count,int):reported["billable_characters"]=count
            return reported or None
        response = provider_call(lambda:self.controls.call(
            lambda:self.client.models.embed_content(model=self.model, contents=texts,
                config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=self.dimensions)),
            sum(len(t.encode()) for t in texts),usage), self.retries)
        items = response.embeddings or []
        if len(items) != len(texts):
            raise ProviderError("Embedding response count mismatch")
        vectors = []
        for item in items:
            vector = item.values or []
            if len(vector) != self.dimensions or not all(math.isfinite(value) for value in vector):
                raise ProviderError("Embedding dimension/value mismatch")
            norm = math.sqrt(sum(value*value for value in vector))
            if norm == 0:
                raise ProviderError("Zero embedding vector returned")
            vectors.append([value/norm for value in vector])
        return vectors

    def embed_documents(self, texts):
        return self._embed(texts, "RETRIEVAL_DOCUMENT") if texts else []

    def embed_query(self, text):
        return self._embed([text], "RETRIEVAL_QUERY")[0]


def provider_for(settings):
    if settings.opspilot_mode == "deterministic":
        return DeterministicEmbeddings()
    return GeminiEmbeddingProvider(settings) if settings.embedding_provider == "gemini" else OpenAIEmbeddingProvider(settings)
