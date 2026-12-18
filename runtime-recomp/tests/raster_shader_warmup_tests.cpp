#include "raster_shader_warmup.hpp"

#include <cstdlib>
#include <cstring>

using namespace dkr::runtime::raster_shader_warmup;

struct Description {
    std::uint32_t words[5];
    void maskUnusedParameters() {}
    std::uint64_t hash() const {
        for (const auto& seed : common)
            if (std::memcmp(words, seed.words.data(), sizeof(words)) == 0)
                return seed.key;
        for (const auto& seed : titleKeys)
            if (std::memcmp(words, seed.words.data(), sizeof(words)) == 0)
                return seed.key;
        return 0;
    }
};
struct BasicCache {
    unsigned submitted = 0;
    void submit(const Description&) {
        ++submitted;
    }
};
struct NativeCache : BasicCache {
    int device = 0;
    int shaderFormat = 0;
    bool enabled = false;
    unsigned native = 0;
    bool nativeWarmupEnabled(int, int) const {
        return enabled;
    }
    void submitNativeWarmup(const Description&) {
        ++native;
    }
};

static void set_warmup(const char* value) {
#ifdef _WIN32
    _putenv_s("DKR_RASTER_WARMUP", value);
#else
    setenv("DKR_RASTER_WARMUP", value, 1);
#endif
}

int main() {
    BasicCache basic;
    set_warmup("0");
    queue<Description>(basic);
    if (basic.submitted != 0)
        return 1;
    set_warmup("1");
    queue<Description>(basic);
    if (basic.submitted != common.size())
        return 2;
    NativeCache native;
    queue<Description>(native);
    if (native.submitted != common.size() || native.native != 0)
        return 3;
    native.enabled = true;
    queue<Description>(native);
    if (native.submitted != common.size() || native.native != titleKeys.size())
        return 4;
    return 0;
}
