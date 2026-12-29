#include <cstdint>
#include <fstream>
#include <iostream>
#include <string>

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    std::ifstream in(argv[1]);
    std::string header, group, events;
    if (!std::getline(in, header)) return 2;
    unsigned id, width, rows = 0, checks = 0;
    constexpr int next[3][4] = {{0,1,0,0},{1,1,2,0},{2,2,2,0}};
    while (in >> id >> group >> width >> events) {
        if (id != rows++ || width == 0) return 3;
        if (events == "-") events.clear();
        for (int start=0; start<3; ++start) {
            int state = start, count = 0, want_state, want_count;
            if (!(in >> want_state >> want_count)) return 4;
            for (char e : events) {
                if (e < '0' || e > '3') return 5;
                int out = next[state][e-'0'];
                count += (state == 1 && out != 1);
                state = out;
            }
            if (state != want_state || count != want_count) {
                std::cerr << "mismatch at row " << id << " start " << start << '\n';
                return 1;
            }
            ++checks;
        }
    }
    std::cout << rows << " streams; " << checks << " exact comparisons\n";
    return in.eof() && rows == 66564 && checks == 199692 ? 0 : 6;
}
