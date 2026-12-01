"""Pickup codes: random, 6 characters, with no look-alike characters.

A pickup code is what lets someone collect an order, so it is treated like a
password: generated with the ``secrets`` module, never derived from the order
number, and **never** put in an email, a log line or the assistant.

It is stored as 6 characters (``K7F29Q``) and shown in two groups of three
(``K7F-29Q``).
"""

import secrets

# 2-9 and A-Z without 0/O and 1/I, which are easy to misread: 32 characters,
# so 32**6 (about a billion) possible codes.
PICKUP_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
PICKUP_CODE_LENGTH = 6
# Typed input longer than this is refused before it is even normalised:
# room for a code with a hyphen and stray spaces, nothing more.
MAX_TYPED_PICKUP_CODE_LENGTH = 20


def new_pickup_code() -> str:
    """A fresh random code, such as ``K7F29Q``. It is not checked for uniqueness here."""
    return "".join(secrets.choice(PICKUP_CODE_ALPHABET) for _ in range(PICKUP_CODE_LENGTH))


def format_pickup_code(code: str) -> str:
    """Show a stored code in two groups of three: ``K7F29Q`` becomes ``K7F-29Q``."""
    half = len(code) // 2
    return f"{code[:half]}-{code[half:]}"


def normalize_pickup_code(typed: str) -> str:
    """A typed code in its stored form: spaces and hyphens removed, upper case.

    ``K7F-29Q``, ``k7f29q`` and `` k7f-29q `` all become ``K7F29Q``. It doesn't
    check the result is a valid code; ``is_valid_pickup_code()`` does.
    """
    return "".join(ch for ch in typed if ch != "-" and not ch.isspace()).upper()


def is_valid_pickup_code(code: str) -> bool:
    """Whether ``code`` (already normalised) could be a pickup code.

    That is, exactly 6 characters, all from ``PICKUP_CODE_ALPHABET``.
    """
    return len(code) == PICKUP_CODE_LENGTH and all(ch in PICKUP_CODE_ALPHABET for ch in code)
