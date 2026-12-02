#include <list>
#include <deque>
int main() {
    std::list<int> l = {1, 2, 3};
    l.push_front(0);
    std::deque<int> d = {4, 5};
    d.push_front(3);
    d.push_back(6);
    return 0;
}
