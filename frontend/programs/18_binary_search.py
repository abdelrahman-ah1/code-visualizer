def make_sorted(n):
    return list(range(0, 2 * n, 2))


def binary_search(items, target):
    lo, hi = 0, len(items) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if items[mid] == target:
            return mid
        if items[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1


items = make_sorted(16)
print(binary_search(items, -1))
