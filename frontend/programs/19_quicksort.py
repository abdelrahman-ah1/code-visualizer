def make_data(n):
    data, x = [], 7
    for _ in range(n):
        x = (x * 1103515245 + 12345) % 2147483648
        data.append(x % 100000)
    return data


def quicksort(items):
    if len(items) <= 1:
        return items
    pivot = items[len(items) // 2]
    smaller, equal, larger = [], [], []
    for v in items:
        if v < pivot:
            smaller.append(v)
        elif v == pivot:
            equal.append(v)
        else:
            larger.append(v)
    return quicksort(smaller) + equal + quicksort(larger)


data = make_data(10)
print(quicksort(data))
