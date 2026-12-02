struct Shape { int id; virtual ~Shape() {} };
struct Circle : Shape { double r; };
struct Square : Shape { double side; };
int main() {
    Circle c; c.id = 1; c.r = 2.5;
    Square s; s.id = 2; s.side = 3;
    Shape* shapes[2] = {&c, &s};
    return 0;
}
