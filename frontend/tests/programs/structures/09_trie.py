class TrieNode:
    def __init__(self):
        self.children = {}
        self.end = False

root = TrieNode()
for word in ['to', 'tea', 'ten']:
    node = root
    for ch in word:
        if ch not in node.children:
            node.children[ch] = TrieNode()
        node = node.children[ch]
    node.end = True
