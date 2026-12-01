// The STM32H7's true random number generator, for web session tokens
// (issue #49). Polled.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

// False if the generator reports an error or doesn't deliver.
bool RandomBytes(uint8_t *buf, size_t size);

}  // namespace gte
