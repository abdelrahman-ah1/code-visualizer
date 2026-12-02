#include <map>
#include <string>
int main() {
    std::map<std::string, int> ages;
    ages["ada"] = 36;
    ages["bob"] = 25;
    ages["ada"] = 37;
    return 0;
}
