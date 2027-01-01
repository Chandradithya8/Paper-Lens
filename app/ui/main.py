"""Run with python -m app.ui while the PaperLens API is running."""

import json
import os
from base64 import b64encode
from html import escape
from pathlib import Path
from time import perf_counter

import gradio as gr
import httpx
from pydantic import PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.middleware import Middleware

HERE = Path(__file__).resolve().parent


class UISettings(BaseSettings):
    # The UI can run independently, without any database or provider credentials.
    model_config = SettingsConfigDict(
        env_file=os.getenv("PAPERLENS_ENV", HERE.parents[1] / ".env"), extra="ignore", env_ignore_empty=True
    )
    API_BASE_URL: str = "http://paperlens-api.services-core.svc.cluster.local:8000"
    UI_HOST: str = "0.0.0.0"
    UI_PORT: PositiveInt = 7860
    UI_POLL_SECONDS: PositiveInt = 3
    HTTP_TIMEOUT_SECONDS: PositiveInt = 60
    SEARCH_DEFAULT_K: PositiveInt = 5
    CHAT_TOP_K: PositiveInt = 5
    CHAT_HISTORY_MESSAGES: PositiveInt = 6


settings = UISettings()
api = httpx.Client(base_url=settings.API_BASE_URL, timeout=settings.HTTP_TIMEOUT_SECONDS)


def api_error(response):
    try:
        detail = response.json().get("detail")
        if isinstance(detail, str):
            return detail
    except ValueError:
        pass
    return f"Request failed (HTTP {response.status_code}). Check your input and try again."


def request(method, path, **kwargs):
    try:
        response = api.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        raise gr.Error("Cannot reach the PaperLens API. Please try again.") from exc
    if response.is_error:
        raise gr.Error(api_error(response))
    return response.json()


def paper_table(papers):
    rows = []
    for paper in papers:
        title = escape(paper["title"] or "Fetching...")
        url = escape(paper["url"])
        status = escape(paper["status"])
        rows.append(f"""
            <tr>
              <td><div class="paper-title">{title}</div></td>
              <td><a href="{url}" target="_blank" rel="noopener noreferrer">{url} ↗</a></td>
              <td><span class="status {status}">{status.capitalize()}</span></td>
            </tr>""")
    if not rows:
        rows.append('<tr><td colspan="3" class="empty">Add your first arXiv paper above.</td></tr>')
    return f"""<div class="library"><table>
        <thead><tr><th>Paper title</th><th>arXiv URL</th><th>Status</th></tr></thead>
        <tbody>{''.join(rows)}</tbody></table></div>"""


def refresh_papers():
    papers = request("GET", "/context")
    processing = any(p["status"] == "processing" for p in papers)
    heading = f'<h2>Your papers <span class="count">{len(papers)}</span></h2>'
    indexed = sum(p["status"] == "succeeded" for p in papers)
    summary = f'<span class="status succeeded">{indexed} indexed paper{"s" if indexed != 1 else ""}</span>'
    return heading, paper_table(papers), gr.Timer(settings.UI_POLL_SECONDS, active=processing), summary


def add_paper(url):
    if not url.strip():
        raise gr.Error("Paste an arXiv abstract or PDF link first.")
    paper = request("POST", "/context", json={"url": url.strip()})
    if paper["status"] == "succeeded":
        gr.Info("This paper is already in your library.")
    return "", *refresh_papers()


def search(query, mode, k, rerank, unique_papers=False):
    if not query.strip():
        raise gr.Error("Enter a search query.")
    started = perf_counter()
    rows = request("POST", "/search", json={"query": query.strip()},
                   params={"search_type": mode, "k": k, "rerank": rerank, "unique_papers": unique_papers})
    latency_ms = (perf_counter() - started) * 1000
    summary = (
        f'<div class="search-summary"><span>{len(rows)} result{"s" if len(rows) != 1 else ""}</span>'
        f'<span class="latency">Search latency <strong>{latency_ms:,.0f} ms</strong></span></div>'
    )
    if not rows:
        return summary + '<p class="empty">No matching passages. Try another query or search type.</p>'
    results = [summary]
    for row in rows:
        url = escape(row["url"])
        page = "" if unique_papers else f' &nbsp; · &nbsp; Page {row["page"]}'
        results.append(f"""<article class="result">
            <a href="{url}" target="_blank" rel="noopener noreferrer">{escape(row["title"])} ↗</a>
            <div>{url}{page}</div>
            <p>{escape(row["snippet"])}</p></article>""")
    return "".join(results)


def source_links(sources):
    if not sources:
        return ""
    links = []
    for source in sources:
        title = escape(source["title"]).replace("[", r"\[").replace("]", r"\]")
        label = "Page" if len(source["pages"]) == 1 else "Pages"
        pages = ", ".join(map(str, source["pages"]))
        links.append(f"- [{title}]({source['url']}) · {label} {pages}")
    return "\n\n**Sources**\n" + "\n".join(links)


def stream_events(params, body, endpoint="/chat"):
    with api.stream("POST", endpoint + "/stream", params=params, json=body) as response:
        if response.is_error:
            response.read()
            raise gr.Error(api_error(response))
        for line in response.iter_lines():
            if line.startswith("data:"):
                yield json.loads(line[5:])


def chat(question, history, mode, k, rerank, stream=True, agentic=False):
    question = question.strip()
    if not question:
        raise gr.Error("Enter a question.")
    # Display citations, but send only the conversation text back to the API.
    messages = [{"role": role, "content": text + links} for role, text, links in history]
    messages.append({"role": "user", "content": question})
    previous = [{"role": role, "content": text}
                for role, text, _ in history[-settings.CHAT_HISTORY_MESSAGES:]]
    yield "", messages + [{"role": "assistant", "content": "*Thinking…*"}], gr.skip()
    answer = ""
    params = {"search_type": mode, "k": k, "rerank": rerank}
    body = {"question": question, "history": previous}
    endpoint = "/chat/agent" if agentic else "/chat"
    try:
        if stream:
            for event in stream_events(params, body, endpoint):
                if event["type"] == "error":
                    raise gr.Error(event["detail"])
                if event["type"] == "token":
                    answer += event["text"]
                    if not answer.strip():
                        continue
                    yield gr.skip(), messages + [{"role": "assistant", "content": answer}], gr.skip()
                elif event["type"] == "sources":
                    sources = event["sources"]
                    break
            else:
                raise gr.Error("The response ended early. Please try again.")
        else:
            response = request("POST", endpoint, params=params, json=body)
            answer = response["answer"]
            sources = response["sources"]
    except (httpx.HTTPError, ValueError, gr.Error) as exc:
        yield question, messages[:-1], gr.skip()
        if isinstance(exc, gr.Error):
            raise
        raise gr.Error("The chat connection was interrupted. Please try again.") from exc
    links = source_links(sources)
    updated = history + [("user", question, ""), ("assistant", answer, links)]
    yield gr.skip(), messages + [{"role": "assistant", "content": answer + links}], updated


def options(k, rerank, *, show_unique_papers=False):
    with gr.Row(elem_classes="options"):
        mode = gr.Radio([("Lexical", "lexical"), ("Semantic", "semantic"), ("Hybrid", "hybrid")],
                        value="hybrid", label="Search type", scale=3, min_width=238, elem_classes="modes")
        limit = gr.Number(value=k, label="Results", minimum=1, maximum=10000,
                          precision=0, min_width=100)
        rank = gr.Checkbox(value=rerank, label="Rerank results", min_width=155, elem_classes="ranking")
        controls = [mode, limit, rank]
        if show_unique_papers:
            controls.append(gr.Checkbox(value=False, label="Unique papers", min_width=155,
                                        elem_classes="ranking"))
    return controls


def composer(label, placeholder, action, icon):
    with gr.Row(equal_height=True, elem_classes="composer"):
        field = gr.Textbox(label=label, show_label=False, placeholder=placeholder, container=False,
                           lines=1, max_lines=4 if icon == "ask" else 1, scale=5, min_width=110, elem_classes=icon)
        button = gr.Button(action, variant="primary", scale=0, min_width=88)
    return field, button


with gr.Blocks(title="PaperLens", analytics_enabled=False) as demo:
    gr.HTML('<div class="brand"><span></span>PaperLens</div>', elem_id="brand")
    with gr.Tabs(elem_id="workspace"):
        with gr.Tab("Chat", elem_id="chat-tab") as chat_tab:
            history = gr.State([])
            with gr.Column(elem_id="chat-panel"):
                conversation = gr.Chatbot(
                    show_label=False, buttons=[], height="100%", elem_id="conversation",
                    placeholder="# Ask your papers *anything*\n\nAsk a question and follow the citations back to the page.",
                )
                with gr.Column(elem_id="dock"):
                    question, send = composer("Question", "Ask a question about your papers…", "Send ↑", "ask")
                    with gr.Row(elem_id="chat-controls"):
                        with gr.Accordion("Retrieval settings", open=False, elem_id="retrieval"):
                            chat_options = options(settings.CHAT_TOP_K, True)
                        agentic = gr.Checkbox(value=False, label="Agentic mode", container=False,
                                              scale=0, min_width=0, elem_id="agentic-mode",
                                             elem_classes=["ranking", "chat-toggle"])
                        stream = gr.Checkbox(value=True, label="Stream response", container=False,
                                             scale=0, min_width=0, elem_id="stream-response",
                                             elem_classes=["ranking", "chat-toggle"])
                with gr.Row(elem_id="chat-footer"):
                    indexed_count = gr.HTML(elem_id="indexed-count", scale=5)
                    clear = gr.Button("Clear chat", size="sm", scale=0, min_width=90)
            reply = gr.on([question.submit, send.click], chat, [question, history, *chat_options, stream, agentic],
                          [question, conversation, history], show_progress="hidden")
            gr.on([clear.click, conversation.clear], lambda: ("", [], []),
                  outputs=[question, conversation, history], cancels=[reply])

        with gr.Tab("Search", elem_id="search-tab"):
            with gr.Row(elem_id="search-heading"):
                gr.HTML("<h1>Search <em>papers</em></h1><p>Find passages across all indexed papers.</p>", scale=5)
                clear_search = gr.Button("Clear search", size="sm", scale=0, min_width=120, elem_id="clear-search")
            with gr.Column(elem_id="search-panel"):
                query, find = composer("Query", "Search for a term or concept", "Search", "magnify")
                filters = options(settings.SEARCH_DEFAULT_K, False, show_unique_papers=True)
            results = gr.HTML()
            lookup = gr.on([query.submit, find.click], search, [query, *filters], results)
            clear_search.click(lambda: ("", ""), outputs=[query, results], cancels=[lookup],
                               queue=False, api_name="clear_search", show_progress="hidden")

        with gr.Tab("Context", elem_id="context-tab") as context_tab:
            with gr.Column(elem_id="hero"):
                gr.HTML('<h1>Paper <em>library</em></h1><p>Add arXiv papers to search and chat across your collection.</p>'
                        + (HERE / "library.svg").read_text())
                url, add = composer("arXiv URL", "Paste an arXiv link, e.g. https://arxiv.org/abs/1706.03762",
                                    "＋  Add paper", "link")
            with gr.Row(elem_id="library-actions"):
                count = gr.HTML("<h2>Your papers</h2>", scale=5)
                refresh = gr.Button("Refresh", size="sm", scale=0, min_width=98, elem_id="refresh")
            table = gr.HTML()
            timer = gr.Timer(settings.UI_POLL_SECONDS, active=False)
            library = [count, table, timer, indexed_count]
            gr.on([demo.load, chat_tab.select, context_tab.select, refresh.click, timer.tick], refresh_papers,
                  outputs=library, show_progress="hidden")
            gr.on([url.submit, add.click], add_paper, url, [url, *library], show_progress="minimal")


def tab_routes(app):
    """Serve the same Gradio workspace on direct visits to each tab URL."""
    async def route(scope, receive, send):
        if scope["type"] == "http" and scope["method"] in {"GET", "HEAD"}:
            if scope["path"].rstrip("/") in {"/chat", "/search", "/context"}:
                scope = {**scope, "path": "/", "raw_path": b"/"}
        await app(scope, receive, send)

    return route


def launch():
    theme = gr.themes.Base(
        primary_hue="teal", secondary_hue="orange",
        font=["Avenir Next", "Trebuchet MS", "Arial", "sans-serif"],
    ).set(body_background_fill="#fffaf2")
    # Keep the paper palette and control contrast consistent on dark-mode systems.
    theme.set(**{key: getattr(theme, key.removesuffix("_dark"))
                 for key in vars(theme) if key.endswith("_dark")})
    illustration = b64encode((HERE / "chat.svg").read_bytes()).decode()
    demo.launch(
        server_name=settings.UI_HOST, server_port=settings.UI_PORT, theme=theme,
        app_kwargs={"middleware": [Middleware(tab_routes)]},
        js=(HERE / "tabs.js").read_text(),
        css=(HERE / "ui.css").read_text().replace("CHAT_ART", illustration), footer_links=[], share=False,
    )
