// Minimal NumPy .npy (format 1.0) writer for 1-D little-endian int64 / float64 arrays.
#pragma once

#include <bit>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <vector>

namespace orderflow {

static_assert(std::endian::native == std::endian::little, "npy writer assumes a little-endian machine");

template <typename T>
void write_npy(const std::filesystem::path& path, const std::vector<T>& v) {
    static_assert(std::is_same_v<T, std::int64_t> || std::is_same_v<T, double>);
    const char* descr = std::is_same_v<T, double> ? "<f8" : "<i8";
    std::string dict = std::string("{'descr': '") + descr + "', 'fortran_order': False, 'shape': (" + std::to_string(v.size()) + ",), }";
    // magic (6) + version (2) + header length (2) + dict + padding + '\n' must be a multiple of 64
    const std::size_t total = 10 + dict.size() + 1;
    dict.append((64 - total % 64) % 64, ' ');
    dict.push_back('\n');
    std::ofstream f(path, std::ios::binary);
    if (!f) throw std::runtime_error(path.string() + ": cannot write");
    const unsigned char head[8] = {0x93, 'N', 'U', 'M', 'P', 'Y', 1, 0};
    f.write(reinterpret_cast<const char*>(head), 8);
    const auto len = static_cast<std::uint16_t>(dict.size());
    f.write(reinterpret_cast<const char*>(&len), 2);
    f.write(dict.data(), static_cast<std::streamsize>(dict.size()));
    f.write(reinterpret_cast<const char*>(v.data()), static_cast<std::streamsize>(v.size() * sizeof(T)));
    if (!f) throw std::runtime_error(path.string() + ": write failed");
}

}  // namespace orderflow
