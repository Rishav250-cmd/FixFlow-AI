"""Turn a text into 768 numbers that capture its meaning. To change the model, change this file.

Embeddings from different models cannot be compared. After a change, clear the embedding
column and run mcp_servers.complaint.load_database again.
"""

import os

import httpx
from google import genai
from google.genai import errors, types

from .store import ServiceUnavailable


MODEL = "gemini-embedding-2"
SIZE = 768  # must match complaints.embedding in docs/database.sql
# This model takes its task as a prefix. Every text must use the same one.
PREFIX = "task: sentence similarity | query: "


def embed(text: str) -> list[float]:
    # One text per call: several texts in one call come back as a single combined embedding.
    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError("Set GOOGLE_API_KEY in the project-root .env file")
    client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"],
                          http_options=types.HttpOptions(timeout=20_000))
    try:
        reply = client.models.embed_content(model=MODEL, contents=PREFIX + text,
                                            config=types.EmbedContentConfig(output_dimensionality=SIZE))
    except (errors.APIError, httpx.HTTPError) as error:
        raise ServiceUnavailable("embedding model") from error
    return reply.embeddings[0].values
