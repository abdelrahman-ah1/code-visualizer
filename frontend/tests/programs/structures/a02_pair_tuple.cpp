#include <utility>
#include <tuple>
#include <string>
int main() {
    std::pair<int, std::string> p = {1, "one"};
    std::tuple<int, double, char> t = {2, 3.5, 'x'};
    p.first = 5;
    return 0;
}
