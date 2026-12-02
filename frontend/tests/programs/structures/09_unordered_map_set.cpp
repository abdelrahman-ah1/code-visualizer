#include <unordered_map>
#include <set>
int main() {
    std::unordered_map<int, int> counts;
    counts[3] = 1;
    counts[7] = 2;
    std::set<int> s = {5, 1, 3};
    s.insert(2);
    return 0;
}
