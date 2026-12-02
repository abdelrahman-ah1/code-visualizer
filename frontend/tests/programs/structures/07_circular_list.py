class Node:
    def __init__(self, v, nxt=None):
        self.v = v
        self.next = nxt

c = Node(3)
b = Node(2, c)
a = Node(1, b)
c.next = a
start = a
