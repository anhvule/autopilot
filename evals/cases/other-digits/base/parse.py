def parse_amount(text):
    digits = "".join(ch for ch in text if ch.isdigit() or ch == ".")
    return float(digits or "0")
