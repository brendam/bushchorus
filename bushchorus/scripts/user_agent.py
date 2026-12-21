"""The User-Agent the fetch scripts send to web APIs, naming the project and a contact.

Set BUSHCHORUS_CONTACT (an email or a URL) to give API operators a direct contact.
"""
from __future__ import annotations

import os

DEFAULT_CONTACT = "contact via the bushchorus repository"

contact = os.environ.get("BUSHCHORUS_CONTACT") or DEFAULT_CONTACT

USER_AGENT = f"bushchorus/1.0 (+https://bushchorus.au; {contact})"

# The request headers for netfetch's *headers* argument.
UA = {"User-Agent": USER_AGENT}
