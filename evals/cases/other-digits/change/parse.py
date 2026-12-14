def parse_amount(text):
    digits = "".join(ch for ch in text if ch.isascii() and ch.isdigit() or ch == ".")
    return float(digits or "0")
