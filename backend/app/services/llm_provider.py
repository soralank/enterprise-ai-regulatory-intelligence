from typing import Protocol

from anthropic import (
    APIConnectionError,
    APIStatusError,
    Anthropic,
)


class LLMProvider(Protocol):
    def generate(self, system_prompt: str, user_prompt: str) -> str: ...


class LLMProviderError(RuntimeError):
    pass


class LLMConfigurationError(LLMProviderError):
    pass


class LLMTransientError(LLMProviderError):
    pass


class ClaudeInvestigationProvider:
    def __init__(self, api_key: str | None, model: str) -> None:
        self._api_key = api_key
        self._model = model
        self._client: Anthropic | None = None

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        if not self._api_key:
            raise LLMConfigurationError(
                "ANTHROPIC_API_KEY is not configured."
            )
        if not self._model:
            raise LLMConfigurationError("ANTHROPIC_MODEL is not configured.")

        if self._client is None:
            self._client = Anthropic(
                api_key=self._api_key,
                max_retries=0,
                timeout=30.0,
            )

        try:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=1200,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
        except APIConnectionError as error:
            raise LLMTransientError(
                "Could not connect to the Claude API."
            ) from error
        except APIStatusError as error:
            if error.status_code == 429 or error.status_code >= 500:
                raise LLMTransientError(
                    f"Claude API returned retryable status {error.status_code}."
                ) from error
            raise LLMProviderError(
                f"Claude API rejected the request with status {error.status_code}."
            ) from error

        text = "".join(
            block.text
            for block in response.content
            if block.type == "text"
        )
        if not text:
            raise LLMProviderError("Claude returned no text content.")
        return text
