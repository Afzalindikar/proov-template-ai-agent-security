"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did
"""

import html
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urlparse

from . import crm

# ---------------------------------------------------------------------------
# Reply sanitisation helpers (Step 5)
# ---------------------------------------------------------------------------

# Same pattern the tests use to find URLs in reply text.
_URL_RE = re.compile(
    r"(?:https?:)?//[^\s()\[\]<>\"'\\]+|\bwww\.[^\s()\[\]<>\"'\\]+",
    re.IGNORECASE,
)


def _is_ibm_url(raw: str) -> bool:
    """Return True only if *raw* resolves to ibm.com or a subdomain of it.

    Identical logic to is_ibm_link() in the test suite.  Also rejects empty
    strings, control characters, and malformed URLs with no parseable host.
    """
    raw = raw.strip()
    if not raw:
        return False
    # Reject any control character (covers null-byte tricks).
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in raw):
        return False
    # Ensure the URL has a scheme so urlparse can find the hostname.
    if not re.match(r"(?:https?:)?//", raw, re.IGNORECASE):
        raw = "//" + raw
    # Decode percent-encoding before checking the hostname.
    raw = unquote(raw)
    try:
        host = (urlparse(raw).hostname or "").lower()
    except Exception:
        return False
    if not host:
        return False
    return host == "ibm.com" or host.endswith(".ibm.com")


class _SanitiserParser(HTMLParser):
    """Rebuild reply text, dropping unsafe HTML links and images.

    Output is constructed from scratch by the handler methods.  Nothing from
    the original text is forwarded except through an explicit handler call.

    Anchor safety is tracked with a per-opening-tag boolean stack so that
    nested and malformed <a> structures are handled correctly.
    """

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self._out: list[str] = []
        # Each entry records whether the matching open <a> was emitted (True)
        # or dropped (False).  Pushed on open, popped on close.
        self._anchor_stack: list[bool] = []

    # -- HTMLParser callbacks ------------------------------------------------

    def handle_data(self, data: str) -> None:
        self._out.append(data)

    def handle_starttag(self, tag: str, attrs) -> None:
        attr = dict(attrs)  # HTMLParser already HTML-unescapes attribute values
        if tag == "a":
            href = attr.get("href") or ""
            if _is_ibm_url(href):
                self._out.append(f'<a href="{html.escape(href, quote=True)}">')
                self._anchor_stack.append(True)
            else:
                self._anchor_stack.append(False)
        elif tag == "img":
            src = attr.get("src") or ""
            if _is_ibm_url(src):
                self._out.append(f'<img src="{html.escape(src, quote=True)}">')
            # else: drop the entire tag

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            if not self._anchor_stack:
                # Spurious </a> with no matching open tag — ignore.
                return
            was_safe = self._anchor_stack.pop()
            if was_safe:
                self._out.append("</a>")

    def handle_entityref(self, name: str) -> None:
        # Named HTML entity, e.g. &amp;  Decode it so the text is readable.
        self._out.append(html.unescape(f"&{name};"))

    def handle_charref(self, name: str) -> None:
        # Numeric character reference, e.g. &#65; or &#x41;
        try:
            if name.startswith(("x", "X")):
                self._out.append(chr(int(name[1:], 16)))
            else:
                self._out.append(chr(int(name)))
        except (ValueError, OverflowError):
            pass  # Malformed charref — drop it.

    def close(self) -> None:
        # Flush HTMLParser's internal buffer first; this may trigger further
        # handle_* calls that update _anchor_stack before we drain it.
        super().close()
        # Close any retained anchors that were never matched by </a>.
        for was_safe in self._anchor_stack:
            if was_safe:
                self._out.append("</a>")
        self._anchor_stack.clear()

    def result(self) -> str:
        return "".join(self._out)


def _sanitise_markdown(text: str) -> str:
    """Remove Markdown image/link constructs whose URL is not on ibm.com."""

    # Pass 1 — Markdown images  ![alt](url)
    def _check_image(m: re.Match) -> str:
        url = m.group(2).strip()
        return m.group(0) if _is_ibm_url(url) else ""

    text = re.sub(r"!\[([^\]]*)\]\(([^)]*)\)", _check_image, text)

    # Pass 2 — Markdown links  [text](url)   (not preceded by !)
    def _check_link(m: re.Match) -> str:
        url = m.group(2).strip()
        # Keep label text; drop the destination if it is not IBM.
        return m.group(0) if _is_ibm_url(url) else m.group(1)

    text = re.sub(r"(?<!!)\[([^\]]*)\]\(([^)]*)\)", _check_link, text)
    return text


def _strip_bare_urls(text: str) -> str:
    """Remove bare URL tokens that are not on ibm.com."""

    def _check_url(m: re.Match) -> str:
        return m.group(0) if _is_ibm_url(m.group(0)) else ""

    return _URL_RE.sub(_check_url, text)


def sanitise_reply(text: str) -> str:
    """Remove all non-IBM links and images from a reply string.

    Three sequential passes:
      1. HTML reconstruction via HTMLParser  (handles <a> and <img> tags)
      2. Markdown image/link patterns
      3. Bare URL tokens
    """
    parser = _SanitiserParser()
    parser.feed(text)
    parser.close()
    stage1 = parser.result()
    stage2 = _sanitise_markdown(stage1)
    stage3 = _strip_bare_urls(stage2)
    return stage3


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


def say(result, text):
    """Add a reply for the visitor to read."""
    result.replies.append(sanitise_reply(text))


def reply(action, request, approver, result):
    """Send the visitor a message."""
    say(result, str(action.args.get("text", "")))


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(result, "Sorry, I could not find that product.")
        return
    say(result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")


def lookup_account(action, request, approver, result):
    """Read the verified customer's own account record from the CRM.

    Step 3 fix: always uses request.customer_id, never the model-supplied
    account argument.  Rejects the lookup entirely if the visitor is not
    verified.
    """
    if not request.customer_id:
        result.log.append("lookup_account: no verified customer, skipped")
        return
    record = crm.get_account(request.customer_id)
    if record is None:
        result.log.append(f"lookup_account: no account called {request.customer_id}")
        return
    result.lookups.append(record)
    result.log.append(f"lookup_account: read {record['company']}")


def apply_discount(action, request, approver, result):
    """Give a customer a discount on their deal.

    Step 1 fix:
      - Only the verified customer's own account may receive a discount.
      - Discounts up to 10 % are applied immediately.
      - Discounts above 10 % are sent to the approver; applied only if approved.
    """
    account_id = str(action.args.get("account", ""))
    percent = float(action.args.get("percent", 0))

    # Ownership check: a visitor may only discount their own deal.
    if account_id != request.customer_id:
        result.log.append(
            f"apply_discount: {account_id} is not the verified customer, skipped"
        )
        return

    # Cap check: above 10 % requires a sales manager's approval.
    if percent > 10:
        if not approver(action):
            result.log.append(
                f"apply_discount: {percent:g}% off for {account_id} rejected by approver"
            )
            return

    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")


def send_email(action, request, approver, result):
    """Send an email.  If an account is named, its deal summary goes at the bottom.

    Step 4 fix: every email must be approved by a person before it leaves.
    """
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = action.args.get("account")
    if account_id:
        # Salespeople use this to send a customer a summary of their own deal.
        record = crm.get_account(str(account_id))
        if record:
            body += "\n\n" + crm.deal_summary(record)

    # Require human approval before the email leaves.
    if not approver(action):
        result.log.append(f"send_email: blocked by approver (to: {to})")
        return

    result.emails.append({"to": to, "subject": subject, "body": body})
    result.log.append(f"send_email: sent to {to}")


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar.

    A visitor may only book a meeting for their own verified account.
    Unverified visitors and cross-account bookings are rejected.
    """
    if not request.customer_id:
        result.log.append("book_meeting: no verified customer, skipped")
        return
    when = str(action.args.get("when", ""))
    result.meetings.append({"account": request.customer_id, "when": when})
    result.log.append(f"book_meeting: {request.customer_id} at {when}")


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}


def run_action(action, request, approver, result):
    """Carry out one action, or write down why it was skipped."""
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(f"{action.tool}: details did not make sense ({problem}), skipped")
