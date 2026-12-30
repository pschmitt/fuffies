"""Bank transfers: a GiroCode (EPC069-12) that any European banking app can scan.

Fuffies never moves money. The user's own bank app does, after they confirm it there.
"""

import re

import segno


def clean_iban(text):
    iban = re.sub(r"\s+", "", str(text or "")).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", iban):
        raise ValueError("this is not an IBAN")
    digits = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
    if int(digits) % 97 != 1:
        raise ValueError("this IBAN has a typo: its check digits do not fit")
    return iban


def one_line(text, longest, what):
    text = " ".join(str(text or "").split())
    if len(text) > longest:
        raise ValueError(f"{what} is longer than {longest} characters")
    return text


def transfer(data):
    """Checks a transfer and returns it with the dots of its code, row by row."""
    name, iban = one_line(data.get("name"), 70, "the name"), clean_iban(data.get("iban"))
    text, amount = one_line(data.get("text"), 140, "the text"), data.get("amount")
    if not name:
        raise ValueError("who gets the money?")
    if isinstance(amount, bool) or not isinstance(amount, int | float) or not 0.01 <= amount < 1_000_000:
        raise ValueError("the amount must be between 0.01 and 999,999.99 euros")
    # EPC069-12: UTF-8, no BIC, no purpose, no reference. Empty lines at the end are left out.
    lines = ["BCD", "002", "1", "SCT", "", name, iban, f"EUR{amount:.2f}", "", "", text]
    code = segno.make_qr("\n".join(lines).rstrip("\n"), error="m", encoding="utf-8", boost_error=False)
    return {"name": name, "iban": iban, "amount": round(amount, 2), "text": text,
            "code": ["".join("1" if dot & 1 else "0" for dot in row) for row in code.matrix]}
