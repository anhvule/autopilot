import hmac


def same(left, right):
    return hmac.compare_digest(left, right)
