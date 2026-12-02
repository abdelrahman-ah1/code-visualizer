#include <memory>
struct T { int k; std::shared_ptr<T> left, right; };
int main() {
    auto root = std::make_shared<T>();
    root->k = 2;
    root->left = std::make_shared<T>();
    root->left->k = 1;
    root->right = std::make_shared<T>();
    root->right->k = 3;
    auto alias = root->left;
    return 0;
}
