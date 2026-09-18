\
#include <iostream>
#include <format>

int main() {
    std::cout << "__cplusplus = " << __cplusplus << "\n";
    auto msg = std::format("cxx_standard={}", __cplusplus);
    std::cout << msg << "\n";
    return 0;
}
