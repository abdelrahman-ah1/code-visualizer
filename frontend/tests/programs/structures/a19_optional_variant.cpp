#include <optional>
#include <variant>
#include <string>
int main() {
    std::optional<int> a;
    std::optional<int> b = 7;
    std::variant<int, std::string> v = 3;
    v = std::string("text");
    return 0;
}
