
from tools.logging.icdev_logger import get_logger
# [TEMPLATE: CUI // SP-CTI]
"""Embedding provider implementations.

Supports OpenAI (including Ollama/vLLM via base_url -- vLLM is `vllm-embed` in
args/llm_config.yaml, omx-vllm-03), AWS Bedrock Titan,
and Google Gemini embeddings through a unified EmbeddingProvider interface.
"""

import json
import os
from typing import List, Optional

from tools.llm.provider import EmbeddingProvider
from tools.llm.proxy_resolver import httpx_client
from tools.llm.proxy_resolver import urlopen as proxied_urlopen

logger = get_logger("icdev.llm.embedding")

#: Seconds an AVAILABILITY PROBE may take before a provider counts as
#: unavailable. Applies only to probes — real embedding calls keep the SDK's
#: defaults, since a large batch legitimately takes longer than this.
#:
#: Kept short on purpose: the probe's entire job is to decide whether to fall
#: through to the next provider in the chain, and every second spent failing is
#: a second the caller waits for an embedding a LOCAL provider could already
#: have returned.
_PROBE_TIMEOUT_SECONDS = float(os.environ.get("ICDEV_EMBED_PROBE_TIMEOUT", "5"))

try:
    import openai as openai_sdk

    HAS_OPENAI = True
except ImportError:
    openai_sdk = None
    HAS_OPENAI = False

try:
    import boto3

    HAS_BOTO3 = True
except ImportError:
    boto3 = None
    HAS_BOTO3 = False

try:
    import google.generativeai as genai

    HAS_GEMINI = True
except ImportError:
    genai = None  # type: ignore[assignment]
    HAS_GEMINI = False


def resolve_embedding_model_id(chain_entry: str = "") -> str:
    """Model id declared in ``embeddings`` in args/llm_config.yaml.

    ``chain_entry`` names an entry in ``embeddings.models``; empty (the default)
    means "the first entry of ``embeddings.default_chain``".

    Exists so a call site that must name a model in a raw provider SDK call has
    somewhere to get it OTHER than a literal. A literal like
    ``model="nomic-embed-text"`` pins one vendor into code — and because those
    call sites are wrapped in broad excepts, a deployment routing embeddings
    anywhere else degrades silently rather than erroring.

    Raises:
        LookupError: llm_config declares no usable embedding model. Callers must
            propagate that rather than substituting a literal — guessing an id
            is what this function exists to prevent.
    """
    try:
        import yaml

        from tools.llm.config_path import resolve_llm_config_path

        with open(resolve_llm_config_path(), encoding="utf-8") as fh:
            config = yaml.safe_load(fh) or {}
    except Exception as exc:
        raise LookupError(f"llm_config.yaml is unreadable: {exc}") from exc

    embeddings = config.get("embeddings") or {}
    models = embeddings.get("models") or {}
    name = chain_entry or next(iter(embeddings.get("default_chain") or []), "")
    model_id = str((models.get(name) or {}).get("model_id") or "")
    if not model_id:
        raise LookupError(
            "no embedding model id in llm_config.yaml for "
            f"{name or 'embeddings.default_chain[0]'!r} — declare one under "
            "embeddings.models before calling an embedding endpoint by name"
        )
    return model_id


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """OpenAI-compatible embedding provider.

    Works with OpenAI API, Ollama, vLLM, or any server exposing
    the OpenAI embeddings endpoint via configurable base_url.
    """

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "https://api.openai.com/v1",
        model_id: str = "text-embedding-3-small",
        dims: int = 1536,
        local: Optional[bool] = None,
    ):
        self._api_key = api_key
        self._base_url = base_url
        self._model_id = model_id
        # 0 = not known in advance (a vLLM pooling instance serves whatever model
        # the operator started): the first vector this provider returns fixes it.
        self._dims = dims
        self._observed_dims = 0
        # Locality as judged by the router through THE one definition
        # (omx-vllm-01); None keeps the historical host-substring guess.
        self._local = local
        self._client = None

    supports_explicit_proxy = True  # rpx-egr-01

    @property
    def provider_name(self) -> str:
        if self._local is not None:
            return "local" if self._local else "openai"
        if "localhost" in self._base_url or "127.0.0.1" in self._base_url:
            return "local"
        return "openai"

    @property
    def dimensions(self) -> int:
        """The dimension this embedder ACTUALLY returns, probing once if unknown."""
        if not self._observed_dims and not self._dims:
            self.embed("dimension probe")
        return self._observed_dims or self._dims

    def _observe(self, vector: List[float]) -> List[float]:
        """Record the dimension of the first vector returned (omx-vllm-03).

        A declared ``dimensions`` that disagrees is logged, never trusted: the
        vector stores refuse on the OBSERVED dimension (tools/llm/embedding_dimension.py).
        """
        if vector and not self._observed_dims:
            self._observed_dims = len(vector)
            if self._dims and self._dims != self._observed_dims:
                logger.warning(
                    "embedding model %s declares %d dimensions but returned %d -- "
                    "fix `dimensions` in args/llm_config.yaml",
                    self._model_id, self._dims, self._observed_dims,
                )
        return vector

    def _get_client(self):
        if self._client is None:
            if not HAS_OPENAI:
                raise ImportError("openai SDK required. Install: pip install openai")
            kwargs = {"base_url": self._base_url}
            if self._api_key:
                kwargs["api_key"] = self._api_key
            else:
                kwargs["api_key"] = "not-needed"
            if self._llm_proxy:  # rpx-egr-01: egress proxy scoped to this client
                kwargs["http_client"] = httpx_client(self._llm_proxy)
            self._client = openai_sdk.OpenAI(**kwargs)
        return self._client

    def embed(self, text: str) -> List[float]:
        """Generate embedding for a single text."""
        self._egress_proxy()
        client = self._get_client()
        response = client.embeddings.create(input=text, model=self._model_id)
        return self._observe(response.data[0].embedding)

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Generate embeddings for multiple texts in one API call."""
        if not texts:
            return []
        self._egress_proxy()
        client = self._get_client()
        response = client.embeddings.create(input=texts, model=self._model_id)
        # Sort by index to preserve order
        sorted_data = sorted(response.data, key=lambda x: x.index)
        vectors = [item.embedding for item in sorted_data]
        if vectors:
            self._observe(vectors[0])
        return vectors

    def check_availability(self) -> bool:
        """Check if embedding endpoint is reachable.

        Probes with a SHORT timeout and no retries, using a throwaway client so
        the real embedding client keeps the SDK's generous defaults for genuine
        work (large batches legitimately take a while).

        This matters most where the endpoint is unreachable rather than merely
        unauthorized. The OpenAI SDK defaults to a 600s timeout with retries, so
        on an air-gapped host a probe of api.openai.com could stall the caller
        for minutes before the chain ever reached the local provider — turning a
        working local fallback into an apparent hang.
        """
        if not HAS_OPENAI:
            return False
        try:
            proxy = self._egress_proxy()
            kwargs = {
                "base_url": self._base_url,
                "api_key": self._api_key or "not-needed",
                "timeout": _PROBE_TIMEOUT_SECONDS,
                "max_retries": 0,
            }
            if proxy:
                kwargs["http_client"] = httpx_client(proxy)
            probe_client = openai_sdk.OpenAI(**kwargs)
            response = probe_client.embeddings.create(input="test", model=self._model_id)
            self._observe(response.data[0].embedding)
            return True
        except Exception:
            return False


class BedrockEmbeddingProvider(EmbeddingProvider):
    """AWS Bedrock embedding provider for Amazon Titan Embeddings."""

    def __init__(self, region: str = None, model_id: str = "amazon.titan-embed-text-v2:0", dims: int = 1024):
        self._region = region or os.environ.get("AWS_DEFAULT_REGION", "us-gov-west-1")
        self._model_id = model_id
        self._dims = dims
        self._client = None

    @property
    def provider_name(self) -> str:
        return "bedrock"

    @property
    def dimensions(self) -> int:
        return self._dims

    def _get_client(self):
        if self._client is None:
            if not HAS_BOTO3:
                raise ImportError("boto3 required. Install: pip install boto3")
            self._client = boto3.client("bedrock-runtime", region_name=self._region)
        return self._client

    def embed(self, text: str) -> List[float]:
        """Generate embedding via Bedrock Titan."""
        client = self._get_client()
        body = json.dumps({"inputText": text})
        response = client.invoke_model(modelId=self._model_id, body=body)
        result = json.loads(response["body"].read())
        return result.get("embedding", [])

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Titan doesn't have native batch — call embed() in loop."""
        return [self.embed(t) for t in texts]

    def check_availability(self) -> bool:
        """Check if Bedrock Titan embedding is available."""
        if not HAS_BOTO3:
            return False
        try:
            self.embed("test")
            return True
        except Exception:
            return False


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Google Gemini embedding provider using google-generativeai SDK.

    Uses the Gemini embedding models (e.g. text-embedding-004).
    Follows D66 provider pattern and D73 graceful degradation.
    """

    def __init__(self, api_key: str = "", model_id: str = "models/text-embedding-004", dims: int = 768):
        self._api_key = api_key
        self._model_id = model_id if model_id.startswith("models/") else f"models/{model_id}"
        self._dims = dims
        self._configured = False

    def _ensure_configured(self):
        """Configure the Gemini SDK with the API key (once)."""
        if self._configured:
            return
        if not HAS_GEMINI:
            raise ImportError("google-generativeai SDK required. Install: pip install google-generativeai")
        if self._api_key:
            genai.configure(api_key=self._api_key)
        self._configured = True

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def dimensions(self) -> int:
        return self._dims

    def embed(self, text: str) -> List[float]:
        """Generate embedding via Gemini API."""
        self._ensure_configured()
        result = genai.embed_content(
            model=self._model_id,
            content=text,
        )
        return result["embedding"]

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Generate embeddings for multiple texts.

        Gemini embed_content supports batch input via list of strings.
        """
        if not texts:
            return []
        self._ensure_configured()
        result = genai.embed_content(
            model=self._model_id,
            content=texts,
        )
        return result["embedding"]

    def check_availability(self) -> bool:
        """Check if Gemini embedding API is reachable."""
        if not HAS_GEMINI:
            return False
        if not self._api_key:
            return False
        try:
            self._ensure_configured()
            self.embed("test")
            return True
        except Exception:
            return False


# ============================================================
# Azure OpenAI Embeddings (D238)
# ============================================================
try:
    from openai import AzureOpenAI as _AzureEmbedClient

    _HAS_AZURE_EMBED = True
except ImportError:
    _HAS_AZURE_EMBED = False


class AzureEmbeddingProvider(EmbeddingProvider):
    """Azure OpenAI embedding provider."""

    def __init__(
        self,
        api_key: str = "",
        endpoint: str = "",
        api_version: str = "2024-02-01",
        deployment: str = "text-embedding-ada-002",
    ):
        self._api_key = api_key or os.environ.get("AZURE_OPENAI_API_KEY", "")
        self._endpoint = endpoint or os.environ.get("AZURE_OPENAI_ENDPOINT", "")
        self._api_version = api_version
        self._deployment = deployment
        self._client = None
        self._dims = 1536

    @property
    def provider_name(self) -> str:
        return "azure_openai"

    @property
    def dimensions(self) -> int:
        return self._dims

    def _get_client(self):
        if self._client is None and _HAS_AZURE_EMBED and self._api_key:
            self._client = _AzureEmbedClient(
                api_key=self._api_key,
                azure_endpoint=self._endpoint,
                api_version=self._api_version,
            )
        return self._client

    def embed(self, text: str) -> Optional[List[float]]:
        client = self._get_client()
        if not client:
            return None
        try:
            resp = client.embeddings.create(input=text, model=self._deployment)
            return resp.data[0].embedding
        except Exception:
            return None

    def embed_batch(self, texts: List[str]) -> List[Optional[List[float]]]:
        client = self._get_client()
        if not client:
            return [None] * len(texts)
        try:
            resp = client.embeddings.create(input=texts, model=self._deployment)
            return [d.embedding for d in resp.data]
        except Exception:
            return [None] * len(texts)

    def check_availability(self) -> bool:
        return _HAS_AZURE_EMBED and bool(self._api_key) and bool(self._endpoint)


# ============================================================
# OCI GenAI Embeddings — Cohere Embed (D238)
# ============================================================
try:
    import oci as _oci_embed

    _HAS_OCI_EMBED = True
except ImportError:
    _HAS_OCI_EMBED = False


class OCIEmbeddingProvider(EmbeddingProvider):
    """Oracle OCI Generative AI Cohere embedding provider."""

    def __init__(
        self, compartment_id: str = "", model_id: str = "cohere.embed-english-v3.0", service_endpoint: str = ""
    ):
        self._compartment_id = compartment_id or os.environ.get("OCI_COMPARTMENT_OCID", "")
        self._model_id = model_id
        self._endpoint = service_endpoint or os.environ.get(
            "OCI_GENAI_ENDPOINT",
            "https://inference.generativeai.us-chicago-1.oci.oraclecloud.com",
        )
        self._client = None
        self._dims = 1024

    @property
    def provider_name(self) -> str:
        return "oci_genai"

    @property
    def dimensions(self) -> int:
        return self._dims

    def _get_client(self):
        if self._client is None and _HAS_OCI_EMBED:
            try:
                config = _oci_embed.config.from_file()
                self._client = _oci_embed.generative_ai_inference.GenerativeAiInferenceClient(
                    config,
                    service_endpoint=self._endpoint,
                )
            except Exception:
                pass
        return self._client

    def embed(self, text: str) -> Optional[List[float]]:
        client = self._get_client()
        if not client:
            return None
        try:
            req = _oci_embed.generative_ai_inference.models.EmbedTextDetails(
                inputs=[text],
                serving_mode=_oci_embed.generative_ai_inference.models.OnDemandServingMode(
                    model_id=self._model_id,
                ),
                compartment_id=self._compartment_id,
                input_type="SEARCH_DOCUMENT",
            )
            resp = client.embed_text(req)
            return resp.data.embeddings[0]
        except Exception:
            return None

    def embed_batch(self, texts: List[str]) -> List[Optional[List[float]]]:
        client = self._get_client()
        if not client:
            return [None] * len(texts)
        try:
            req = _oci_embed.generative_ai_inference.models.EmbedTextDetails(
                inputs=texts,
                serving_mode=_oci_embed.generative_ai_inference.models.OnDemandServingMode(
                    model_id=self._model_id,
                ),
                compartment_id=self._compartment_id,
                input_type="SEARCH_DOCUMENT",
            )
            resp = client.embed_text(req)
            return resp.data.embeddings
        except Exception:
            return [None] * len(texts)

    def check_availability(self) -> bool:
        return _HAS_OCI_EMBED and bool(self._compartment_id)


# ============================================================
# IBM watsonx.ai Embeddings — Slate (D238)
# ============================================================
try:
    from ibm_watsonx_ai import Credentials as _IBMEmbedCreds
    from ibm_watsonx_ai.foundation_models import Embeddings as _IBMEmbeddings

    _HAS_IBM_EMBED = True
except ImportError:
    _HAS_IBM_EMBED = False


class IBMWatsonxEmbeddingProvider(EmbeddingProvider):
    """IBM watsonx.ai Slate embedding provider."""

    def __init__(
        self, api_key: str = "", project_id: str = "", url: str = "", model_id: str = "ibm/slate-125m-english-rtrvr-v2"
    ):
        self._api_key = api_key or os.environ.get("IBM_CLOUD_API_KEY", "")
        self._project_id = project_id or os.environ.get("IBM_WATSONX_PROJECT_ID", "")
        self._url = url or os.environ.get("IBM_WATSONX_URL", "https://us-south.ml.cloud.ibm.com")
        self._model_id = model_id
        self._client = None
        self._dims = 768

    @property
    def provider_name(self) -> str:
        return "ibm_watsonx"

    @property
    def dimensions(self) -> int:
        return self._dims

    def _get_client(self):
        if self._client is None and _HAS_IBM_EMBED and self._api_key:
            creds = _IBMEmbedCreds(api_key=self._api_key, url=self._url)
            self._client = _IBMEmbeddings(
                model_id=self._model_id,
                credentials=creds,
                project_id=self._project_id,
            )
        return self._client

    def embed(self, text: str) -> Optional[List[float]]:
        client = self._get_client()
        if not client:
            return None
        try:
            result = client.embed_documents([text])
            return result[0] if result else None
        except Exception:
            return None

    def embed_batch(self, texts: List[str]) -> List[Optional[List[float]]]:
        client = self._get_client()
        if not client:
            return [None] * len(texts)
        try:
            return client.embed_documents(texts)
        except Exception:
            return [None] * len(texts)

    def check_availability(self) -> bool:
        return _HAS_IBM_EMBED and bool(self._api_key) and bool(self._project_id)


class OllamaEmbeddingProvider(EmbeddingProvider):
    """Ollama native /api/embed embedding provider (air-gap safe, zero cost)."""

    def __init__(self, base_url: str = "", model_id: str = "nomic-embed-text", dims: int = 768):
        self._base_url = (
            base_url or os.environ.get("OLLAMA_BASE_URL", "").rstrip("/").replace("/v1", "") or "http://localhost:11434"
        )
        self._model_id = model_id
        self._dims = dims

    supports_explicit_proxy = True  # rpx-egr-01

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def dimensions(self) -> int:
        return self._dims

    def embed(self, text: str) -> Optional[List[float]]:
        import urllib.request

        proxy = self._egress_proxy()
        try:
            payload = json.dumps({"model": self._model_id, "input": text}).encode()
            req = urllib.request.Request(
                f"{self._base_url}/api/embed",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with proxied_urlopen(req, 30, proxy) as resp:  # nosec B310 -- URL scheme validated; internal/configured endpoints only
                data = json.loads(resp.read())
                embeddings = data.get("embeddings", [])
                return embeddings[0] if embeddings else None
        except Exception as exc:
            logger.debug("Ollama embed failed: %s", exc)
            return None

    def embed_batch(self, texts: List[str]) -> List[Optional[List[float]]]:
        import urllib.request

        proxy = self._egress_proxy()
        try:
            payload = json.dumps({"model": self._model_id, "input": texts}).encode()
            req = urllib.request.Request(
                f"{self._base_url}/api/embed",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with proxied_urlopen(req, 60, proxy) as resp:  # nosec B310 -- URL scheme validated; internal/configured endpoints only
                data = json.loads(resp.read())
                return data.get("embeddings", [None] * len(texts))
        except Exception as exc:
            logger.debug("Ollama batch embed failed: %s", exc)
            return [None] * len(texts)

    def check_availability(self) -> bool:
        import urllib.request

        try:
            proxy = self._egress_proxy()
            req = urllib.request.Request(f"{self._base_url}/api/tags", method="GET")
            with proxied_urlopen(req, 5, proxy) as resp:  # nosec B310 -- URL scheme validated; internal/configured endpoints only
                data = json.loads(resp.read())
                models = [m.get("name", "") for m in data.get("models", [])]
                return any(self._model_id in m for m in models)
        except Exception:
            return False
