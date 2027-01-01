import json
import re
import ssl
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from paper_ingestion import config


def validate_paper(paper_id, url):
    # Accept both modern arXiv IDs and legacy IDs such as hep-th/9901001.
    if not re.fullmatch(r"(?:[0-9]{4}\.[0-9]{4,5}|[a-zA-Z.-]+/[0-9]{7})(?:v[1-9][0-9]*)?", paper_id):
        raise ValueError("Invalid arXiv paper ID")
    parsed = urlsplit(url)
    paths = {f"/abs/{paper_id}", f"/pdf/{paper_id}", f"/pdf/{paper_id}.pdf"}
    if (parsed.scheme not in {"http", "https"} or parsed.netloc not in {"arxiv.org", "www.arxiv.org"}
            or parsed.path not in paths):
        raise ValueError("Expected an arXiv URL matching the paper ID")


def download_paper(paper_id):
    base = config.variable("ARXIV_URL")
    timeout = int(config.variable("HTTP_TIMEOUT_SECONDS"))
    return httpx.get(f"{base}/pdf/{paper_id}", timeout=timeout, follow_redirects=True).raise_for_status().content


def fetch_title(paper_id):
    base = config.variable("ARXIV_URL")
    timeout = int(config.variable("HTTP_TIMEOUT_SECONDS"))
    page = httpx.get(f"{base}/abs/{paper_id}", timeout=timeout, follow_redirects=True).raise_for_status()
    title = BeautifulSoup(page.content, "html.parser").find("meta", attrs={"name": "citation_title"})
    if not title or not title.get("content", "").strip():
        raise ValueError("Missing arXiv title")
    return " ".join(title["content"].split())


def extract_pages(pdf_path):
    reader = PdfReader(pdf_path)
    return [page.extract_text().replace("\x00", "").strip() for page in reader.pages]


def validate_pages(pages):
    if not pages:
        raise ValueError("PDF has no pages")
    if not any(pages):
        raise ValueError("PDF has no extractable text")


def chunk_pages(pages):
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=int(config.variable("CHUNK_SIZE")),
        chunk_overlap=int(config.variable("CHUNK_OVERLAP")),
    )
    chunks = []
    # Keep blank pages in the numbering even though they produce no chunks.
    for page_number, text in enumerate(pages, start=1):
        for number, part in enumerate(splitter.split_text(text), start=1):
            chunks.append((page_number, number, part))
    return chunks


def embed(texts):
    vectors = []
    batch_size = int(config.variable("JINA_BATCH_SIZE"))
    url, api_key = config.jina()
    model = config.variable("JINA_EMBEDDING_MODEL")
    dimensions = int(config.variable("EMBEDDING_DIMS"))
    headers = {"Authorization": "Bearer " + api_key}
    with httpx.Client(headers=headers, timeout=int(config.variable("HTTP_TIMEOUT_SECONDS"))) as client:
        for start in range(0, len(texts), batch_size):
            batch = texts[start:start + batch_size]
            response = client.post(url, json={
                "model": model,
                "task": "retrieval.passage",
                "dimensions": dimensions,
                "input": batch,
            })
            data = response.raise_for_status().json()["data"]
            data.sort(key=lambda item: item["index"])
            if [item["index"] for item in data] != list(range(len(batch))):
                raise ValueError("Jina returned unexpected embedding indices")
            for item in data:
                if len(item["embedding"]) != dimensions:
                    raise ValueError("Jina embedding dimensions do not match the index")
                vectors.append(item["embedding"])
    return vectors


def index_chunks(paper_id, url, title, chunks, vectors):
    lines = []
    for (page, number, text), vector in zip(chunks, vectors, strict=True):
        lines.append(json.dumps({"index": {"_id": f"{paper_id}:{page}:{number}"}}))
        lines.append(json.dumps({
            "paper_id": paper_id, "url": url, "title": title,
            "page": page, "text": text, "embedding": vector,
        }))

    base_url, auth = config.elasticsearch()
    index = config.variable("ES_INDEX")
    with httpx.Client(
        base_url=base_url,
        auth=auth,
        verify=ssl.create_default_context(cafile=config.variable("ES_CA_CERT")),
        timeout=int(config.variable("HTTP_TIMEOUT_SECONDS")),
    ) as client:
        response = client.post(
            f"/{index}/_bulk",
            params={"refresh": "wait_for"},
            extensions={"sni_hostname": config.variable("ES_TLS_NAME")},
            headers={"Content-Type": "application/x-ndjson"},
            content="\n".join(lines) + "\n",
        )
    result = response.raise_for_status().json()
    if result["errors"]:
        error = next(item["index"]["error"] for item in result["items"] if "error" in item["index"])
        raise RuntimeError(f"Elasticsearch indexing failed: {error['type']}")
