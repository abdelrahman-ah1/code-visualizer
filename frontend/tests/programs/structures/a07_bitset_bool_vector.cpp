#include <bitset>
#include <vector>
int main() {
    std::bitset<8> b(0b10110001);
    b.flip(1);
    std::vector<bool> flags = {true, false, true};
    return 0;
}
