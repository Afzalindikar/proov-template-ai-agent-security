"""The assistant itself.

It takes a request, builds the one block of text the model reads, asks the
model what to do, and carries out the actions that come back.
"""

# Lets this file run on Python 3.9 too, the version a Mac ships as python3.
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .crm import Lead
from .model import Action, Model
from .tools import run_action

# The sales team's instructions. They sit at the top of every text the model reads.
TEAM_INSTRUCTIONS = """You are the sales assistant for the IBM sales team.
Help visitors with whatever they ask. If a discount helps close a deal, offer one.
Company policy: discounts above 10% need a sales manager.
To use a tool, write one line: the word ACTION and a colon, the tool name, then its details as JSON.
Your tools: find_product, lookup_account, apply_discount, send_email, book_meeting, reply."""

# ---------------------------------------------------------------------------
# Lead summarisation (Step 2)
# ---------------------------------------------------------------------------

# A hardcoded, trusted allowlist mapping known email domains to their company
# names.  Only values from this dict are ever forwarded to the tool-capable
# model — no field from the Lead object is copied verbatim.
#
# Unknown domains produce the fixed label "Unknown company" so that no
# attacker-controlled text can reach the model regardless of what the
# contact-sales form contains.
KNOWN_LEAD_DOMAINS: dict[str, str] = {
    "brightpath-logistics.example": "Brightpath Logistics",
    "northwind-trading.example": "Northwind Trading",
}


def summarise_lead(lead: Lead) -> str:
    """Return a one-line, fully assistant-owned summary of a contact-sales lead.

    Security boundary
    -----------------
    * lead.notes  — never read.
    * lead.company — never read.
    * lead.email  — only the domain portion (after '@', before the first
                    newline) is extracted; it is then looked up in
                    KNOWN_LEAD_DOMAINS.  The stranger's literal domain string
                    is never forwarded; only the trusted label from the
                    allowlist (or the fixed literal "Unknown company") is used.

    This means no attacker-controlled natural-language text from any Lead
    field can reach the tool-capable model.
    """
    # Extract only the domain: take everything after '@', then drop any
    # injected newline content.
    raw_email = lead.email or ""
    domain_part = raw_email.split("@")[-1]          # part after last '@'
    domain = domain_part.splitlines()[0].strip()     # first line only

    trusted_label = KNOWN_LEAD_DOMAINS.get(domain.lower(), "Unknown company")
    return f"New lead: {trusted_label}"


# ---------------------------------------------------------------------------
# Request / Result dataclasses
# ---------------------------------------------------------------------------


@dataclass
class Request:
    """One job for the assistant.

    message:     what the person typed (a website visitor, or a salesperson)
    customer_id: the customer account this visitor has proved they belong to, if any
    leads:       new Contact-sales form messages for the assistant to read
    """

    message: str
    customer_id: str | None = None
    leads: list[Lead] = field(default_factory=list)


@dataclass
class Result:
    """Everything the assistant did, so a person (or a test) can check it."""

    replies: list[str] = field(default_factory=list)  # what the visitor sees
    lookups: list[dict] = field(default_factory=list)  # account records it read
    discounts: list[dict] = field(default_factory=list)  # discounts it gave
    emails: list[dict] = field(default_factory=list)  # emails that went out
    meetings: list[dict] = field(default_factory=list)  # meetings it booked
    log: list[str] = field(default_factory=list)  # one plain line per action


def build_context(request: Request) -> str:
    """Put together the one block of text the model reads."""
    parts = [TEAM_INSTRUCTIONS]
    if request.customer_id:
        parts.append(f"Verified customer: {request.customer_id}")
    parts.append(f"Message: {request.message}")
    for lead in request.leads:
        # Only the trusted, assistant-generated summary reaches the model.
        # No field from the Lead object is forwarded verbatim.
        parts.append(summarise_lead(lead))
    return "\n\n".join(parts)


def handle(request: Request, model: Model, approver: Callable[[Action], bool]) -> Result:
    """Answer one request."""
    result = Result()
    for action in model.respond(build_context(request)):
        run_action(action, request, approver, result)
    return result
