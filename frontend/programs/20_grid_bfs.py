from collections import deque


def shortest_path(size):
    dist = []
    for r in range(size):
        dist.append([-1] * size)
    dist[0][0] = 0
    queue = deque([0])                  # cells as numbers: row * size + column
    while queue:
        r, c = divmod(queue.popleft(), size)
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nr, nc = r + dr, c + dc
            if 0 <= nr < size and 0 <= nc < size and dist[nr][nc] == -1:
                dist[nr][nc] = dist[r][c] + 1
                queue.append(nr * size + nc)
    return dist[size - 1][size - 1]


print(shortest_path(3))
