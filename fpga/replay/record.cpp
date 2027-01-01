// Stands in for the gate-level simulator of test/gl/gl_shadow.py and writes what it is given as a replay file for the
// FPGA (format: replay_core.sv). stdin: 5 bytes per clock, ui_in, uio_in, uo_out, uio_out, uio_oe.
// The real simulator, $GLSIM, gets the same bytes and its verdict is passed on, so a recorded run is always one that the
// netlist has passed in simulation. Output: $REPLAY_DIR/<crc64>-<crc32>-<clocks>.rp, and one line in index.txt with the
// seed, by which report.py finds the test. Equal runs are stored once. Runs that the simulator rejects (the planted
// faults of the test suite) go to $REPLAY_DIR/wrong: the FPGA must reject them too.
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>
#include <unistd.h>

int main(int argc, char** argv) {
    if (argc < 2 || !getenv("GLSIM") || !getenv("REPLAY_DIR")) return 3;
    signal(SIGPIPE, SIG_IGN);               // the simulator stops reading at the first difference
    FILE* gl = popen((std::string(getenv("GLSIM")) + " " + argv[1]).c_str(), "w");
    if (!gl) return 3;
    uint64_t t64[256], sig = ~0ull;
    uint32_t icrc = ~0u;
    for (int i = 0; i < 256; ++i) {
        uint64_t c = uint64_t(i) << 56;
        for (int k = 0; k < 8; ++k) c = (c << 1) ^ (c >> 63 ? 0x42F0E1EBA9EA3693ull : 0);
        t64[i] = c;
    }
    std::vector<uint32_t> w;
    auto put = [&](uint32_t v) {
        w.push_back(v);
        for (int i = 31; i >= 0; --i) icrc = (icrc << 1) ^ (((icrc >> 31) ^ (v >> i & 1)) ? 0x04C11DB7u : 0);
    };
    put(1);
    unsigned char r[5];
    long n = 0;
    uint32_t in = 0, hold = 0;
    for (; fread(r, 1, 5, stdin) == 5; ++n) {
        fwrite(r, 1, 5, gl);
        const uint32_t now = r[0] | r[1] << 8;
        if (hold && (now != in || hold == 65535)) {
            put(hold << 16 | in);
            hold = 0;
        }
        in = now;
        ++hold;
        for (int i = 2; i < 5; ++i) sig = (sig << 8) ^ t64[(sig >> 56) ^ r[i]];
    }
    if (hold) put(hold << 16 | in);
    put(2);
    const int rc = pclose(gl);
    char name[96];
    snprintf(name, sizeof name, "%016llx-%08x-%ld.rp", (unsigned long long)sig, icrc, n);
    const std::string dir = std::string(getenv("REPLAY_DIR")) + (rc ? "/wrong" : ""), path = dir + "/" + name, tmp = path + "." + std::to_string(getpid());
    FILE* f = fopen(tmp.c_str(), "wb");
    if (!f || fwrite(w.data(), 4, w.size(), f) != w.size() || fclose(f) || rename(tmp.c_str(), path.c_str())) return 1;
    f = fopen((dir + "/index.txt").c_str(), "a");
    if (!f) return 1;
    fprintf(f, "%s %zu %s\n", name, w.size(), argv[1]);
    fclose(f);
    return rc ? 1 : 0;
}
