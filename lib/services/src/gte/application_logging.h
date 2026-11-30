// What an Application declares and pushes for Application Logging (issue #30):
// the Storage Service's StartApplicationLogging() and its neighbours. Core owns
// the CSV format.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

enum class DataType : uint8_t { kInteger, kNumber, kBoolean, kText };

struct DataColumn {
  const char *name;
  const char *unit;  // "" for none
  DataType type;
  uint8_t decimals = 0;  // kNumber
};

// One value of a row, of its column's type.
struct DataValue {
  DataType type = DataType::kInteger;
  int64_t integer = 0;
  double number = 0;
  bool boolean = false;
  const char *text = "";

  static DataValue Integer(int64_t v) {
    DataValue d;
    d.integer = v;
    return d;
  }
  static DataValue Number(double v) {
    DataValue d;
    d.type = DataType::kNumber;
    d.number = v;
    return d;
  }
  static DataValue Boolean(bool v) {
    DataValue d;
    d.type = DataType::kBoolean;
    d.boolean = v;
    return d;
  }
  static DataValue Text(const char *v) {
    DataValue d;
    d.type = DataType::kText;
    d.text = v;
    return d;
  }
};

// Goes into the header of the run's files.
struct RunParameter {
  const char *key;
  const char *value;
};

constexpr size_t kMaxDataColumns = 16;

}  // namespace gte
