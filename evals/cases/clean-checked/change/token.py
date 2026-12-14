import hmac


def same(left, right):
    # A wrong guess must not return faster than a right one.
    return hmac.compare_digest(left, right)
