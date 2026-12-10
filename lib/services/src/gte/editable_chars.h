// The editable character list (issues #17 and #51): every character a text
// Config Parameter may hold, in the order the on-device text editor cycles
// through them. This is the one definition: the generic text check
// (ParseConfigValue, so the web page, SCPI, Home Assistant and the device)
// refuses anything else. IPv4 addresses are edited with kIpChars.
// hardware_tests/lcd.py mirrors both.
#pragma once
#include <cstring>

namespace gte {

constexpr char kEditableChars[] =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 "
    ".-_@!#$%&*+/"
    ":=?";
constexpr char kEditableCharsText[] =
    "A-Z a-z 0-9 space . - _ @ ! # $ % & * + / : = ?";
constexpr char kIpChars[] = "0123456789.";

inline bool IsEditableChar(char c) {
  return c && strchr(kEditableChars, c) != nullptr;
}

}  // namespace gte
