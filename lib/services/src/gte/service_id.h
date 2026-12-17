// Service identities. The numbers are fixed forever: Error Codes (100 x (id +
// 1) + n), config storage and SCPI all depend on them. Add new Services at the
// end; Instruments add their own APPLICATION_x Entry (editing this enum per
// Instrument is allowed).
#pragma once
#include <cstdint>

namespace gte {

enum class ServiceId : uint8_t {
  kCore = 0,
  kNetwork = 1,
  kWeb = 2,
  kDisplay = 3,  // the Display Service (DISPLAY is an Arduino macro)
  kUi = 4,
  kThermal = 5,
  kPower = 6,
  kStorage = 7,
  kUsbDevice = 8,
  kUsbHost = 9,
  kScpi = 10,
  kHomeAssistant = 11,
  kApplicationExample = 12,
  kApplicationTest = 13,          // hardware_tests/apps/test only
  kTestAux = 14,                  // hardware_tests/apps/test only
  kTestBig = 15,                  // hardware_tests/apps/test only
  kOssLicences = 16,              // open source licences (issue #55)
  kTestParams = 17,               // hardware_tests/apps/test only
  kApplicationGnssSplitter = 18,  // GTE GPS Splitter (p0004-sw-004)
};

const char *ServiceName(ServiceId id);

// The Service's keyword in SCPI headers, e.g. "OSSlicences" in
// SYSTem:GTE:OSSlicences:STATus:LABel?. The upper-case start is the short form,
// so it must differ from every other keyword's (see scpi_parser.h). Every
// Instrument's Application is "APPLication", which is also the root of every
// SCPI command the Application registers (APPLICATION_SOFTWARE_GUIDE.md,
// "The APPLication root").
const char *ServiceKeyword(ServiceId id);

}  // namespace gte
