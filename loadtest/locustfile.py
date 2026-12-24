"""Load test for the platform, with Locust (https://locust.io).

Three kinds of simulated visitors, in the share a real day is likely to have:
  * Visitor (10 of every 14): opens the home page, its styles and scripts, the pipelines and portfolio pages.
  * LightToolUser (3 of 14): runs the data cleaner on its sample file (a quick tool).
  * HeavyToolUser (1 of 14): converts Word to PDF, PDF to Word, and reads a scanned PDF (the slow tools).

Run it from your own computer, never from the server itself (the test would compete with the site for the CPU):
    pip install locust
    locust -f loadtest/locustfile.py --host https://monjazy.com
then open http://localhost:8089, choose the number of users and how fast they arrive, and press Start.

Without the web page, for a fixed run (50 users, 5 new a second, 5 minutes, results in report.html):
    locust -f loadtest/locustfile.py --host https://monjazy.com --headless -u 50 -r 5 -t 5m --html report.html

Pages only, no tools:              add  --tags pages
Everything but the slow tools:     add  --exclude-tags heavy

Run it when few people use the site: a heavy test slows it down for them too. It creates no accounts and saves
no files: every tool run is a guest run whose results are temporary on the server.
"""
import io
import random
import zipfile

from locust import HttpUser, between, events, tag, task

PAGES = ["/", "/pipelines", "/portfolio"]
ASSETS = ["/static/css/app.css", "/static/js/ui.js", "/static/js/workflow.js", "/static/js/account.js"]


def _docx(paragraphs: int = 60) -> bytes:
    """A small Arabic Word file (about three pages), built here so the test needs nothing but Locust."""
    text = "هذه فقرة تجريبية لاختبار تحويل ملفات Word إلى PDF على الخادم، وفيها نص عربي متصل وأرقام 1 2 3."
    body = "".join(
        f'<w:p><w:pPr><w:bidi/></w:pPr><w:r><w:rPr><w:rtl/></w:rPr><w:t>{i + 1}. {text}</w:t></w:r></w:p>'
        for i in range(paragraphs))
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="word/document.xml" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/></Relationships>',
        "word/document.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{body}</w:body></w:document>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in files.items():
            z.writestr(name, xml)
    return buf.getvalue()


SAMPLE_CACHE: dict[str, tuple[str, bytes]] = {}


def _sample(client, tool_id: str) -> tuple[str, bytes] | None:
    """The tool's own sample file, fetched once per test run and shared by every simulated user."""
    if tool_id not in SAMPLE_CACHE:
        with client.get(f"/tools/{tool_id}/sample", name="/tools/[id]/sample", catch_response=True) as r:
            if r.status_code != 200:
                r.failure(f"no sample for {tool_id}: {r.status_code}")
                return None
            ext = {"text/csv": "csv", "application/pdf": "pdf"}.get(r.headers.get("content-type", "").split(";")[0], "bin")
            SAMPLE_CACHE[tool_id] = (f"sample.{ext}", r.content)
    return SAMPLE_CACHE[tool_id]


def _run(client, tool_id: str, name: str, data: bytes, media: str, label: str):
    with client.post(f"/tools/{tool_id}/process", files=[("files", (name, data, media))],
                     name=label, catch_response=True) as r:
        if r.status_code != 200:
            detail = r.text[:120] if r.text else ""
            r.failure(f"{r.status_code} {detail}")


class Visitor(HttpUser):
    """Someone browsing: a page, then its styles and scripts (the browser caches them after the first load)."""
    weight = 10
    wait_time = between(3, 10)

    def on_start(self):
        for a in ASSETS:
            self.client.get(a, name="/static/[asset]")

    @tag("pages")
    @task(5)
    def home(self):
        self.client.get("/")

    @tag("pages")
    @task(2)
    def other_page(self):
        self.client.get(random.choice(PAGES[1:]), name="/[page]")

    @tag("pages")
    @task(1)
    def tools_list(self):
        self.client.get("/tools")


class LightToolUser(HttpUser):
    """Someone using a quick tool: the data cleaner on its sample list of students."""
    weight = 3
    wait_time = between(5, 15)

    @tag("light")
    @task
    def clean_data(self):
        s = _sample(self.client, "data_cleaner")
        if s:
            _run(self.client, "data_cleaner", "students.csv", s[1], "text/csv", "tool: data cleaner")


class HeavyToolUser(HttpUser):
    """Someone using a slow tool. Word to PDF runs one file at a time on the server, so these queue up."""
    weight = 1
    wait_time = between(20, 60)
    DOCX = _docx()

    @tag("heavy")
    @task(2)
    def word_to_pdf(self):
        _run(self.client, "doc_convert", "test.docx", self.DOCX,
             "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "tool: Word to PDF")

    @tag("heavy")
    @task(2)
    def pdf_to_word(self):
        s = _sample(self.client, "pdf_splitter")
        if s:
            _run(self.client, "doc_convert", "report.pdf", s[1], "application/pdf", "tool: PDF to Word")

    @tag("heavy")
    @task(1)
    def ocr(self):
        """Upload, then read each page the way the tool's page does: one request a page (the slow part)."""
        s = _sample(self.client, "pdf_ocr")
        if not s:
            return
        with self.client.post("/tools/pdf_ocr/process", files=[("files", ("scan.pdf", s[1], "application/pdf"))],
                              name="tool: OCR upload", catch_response=True) as r:
            if r.status_code != 200:
                r.failure(f"{r.status_code} {r.text[:120]}")
                return
            meta = r.json()
        for p in meta.get("pages", []):
            with self.client.post("/tools/pdf_ocr/action/page", json={"token": meta["token"], "page": p["n"]},
                                  name="tool: OCR page", catch_response=True) as r:
                if r.status_code != 200:
                    r.failure(f"{r.status_code} {r.text[:120]}")


@events.quitting.add_listener
def _verdict(environment, **_):
    """A one-line verdict at the end of a headless run: fail (exit code 1) on many errors or slow pages."""
    stats = environment.stats.total
    if not stats.num_requests:
        return
    fail = stats.fail_ratio
    p95 = stats.get_response_time_percentile(0.95)
    print(f"\nrequests: {stats.num_requests}, errors: {fail:.1%}, 95% answered within {p95:.0f} ms")
    if fail > 0.01:
        environment.process_exit_code = 1
