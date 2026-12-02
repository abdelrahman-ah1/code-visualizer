class Node:
    def __init__(self, v):
        self.v = v
        self.prev = None
        self.next = None

a, b, c = Node(1), Node(2), Node(3)
a.next, b.prev = b, a
b.next, c.prev = c, b
head, tail = a, c
