class HashTable:
    def __init__(self, size):
        self.buckets = []
        for _ in range(size):
            self.buckets.append([])

    def put(self, key, value):
        bucket = self.buckets[key % len(self.buckets)]
        for pair in bucket:
            if pair[0] == key:
                pair[1] = value
                return
        bucket.append([key, value])


table = HashTable(4)
for key in range(6):
    table.put(key, key * key)
