"""Business rule 3: traffic from the running counter."""


def traffic_by_slot(readings):
    """Return {slot: (bytes, gap)}. gap = slots since the previous counter value.

    The first value is (0, None). A decrease means restart: traffic = current.
    gap > 1 means the bytes cover several intervals: valid for totals,
    but not comparable with a single-interval baseline.
    Readings with an empty counter are skipped.
    """
    out, prev_slot, prev = {}, None, None
    for slot in sorted(readings):
        cur = readings[slot].dl_bytes_total
        if cur is None:
            continue
        if prev is None:
            out[slot] = (0, None)
        else:
            out[slot] = (cur - prev if cur >= prev else cur, slot - prev_slot)
        prev_slot, prev = slot, cur
    return out
