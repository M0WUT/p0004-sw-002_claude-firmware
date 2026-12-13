#include "gte/service_id.h"

namespace gte {

const char *ServiceName(ServiceId id) {
  switch (id) {
    case ServiceId::kCore:
      return "CORE";
    case ServiceId::kNetwork:
      return "NETWORK";
    case ServiceId::kWeb:
      return "WEB";
    case ServiceId::kDisplay:
      return "DISPLAY";
    case ServiceId::kUi:
      return "UI";
    case ServiceId::kThermal:
      return "THERMAL";
    case ServiceId::kPower:
      return "POWER";
    case ServiceId::kStorage:
      return "STORAGE";
    case ServiceId::kUsbDevice:
      return "USB_DEVICE";
    case ServiceId::kUsbHost:
      return "USB_HOST";
    case ServiceId::kScpi:
      return "SCPI";
    case ServiceId::kHomeAssistant:
      return "HOME_ASSISTANT";
    case ServiceId::kApplicationExample:
      return "APPLICATION_EXAMPLE";
    case ServiceId::kApplicationTest:
      return "APPLICATION_TEST";
    case ServiceId::kTestAux:
      return "TEST_AUX";
    case ServiceId::kTestBig:
      return "TEST_BIG";
    case ServiceId::kOssLicences:
      return "OSS_LICENCES";
    case ServiceId::kTestParams:
      return "TEST_PARAMS";
    case ServiceId::kApplicationGnssSplitter:
      return "APPLICATION_GNSS_SPLITTER";
  }
  return "?";
}

const char *ServiceKeyword(ServiceId id) {
  switch (id) {
    case ServiceId::kCore:
      return "CORE";
    case ServiceId::kNetwork:
      return "NETWork";
    case ServiceId::kWeb:
      return "WEB";
    case ServiceId::kDisplay:
      return "DISPlay";
    case ServiceId::kUi:
      return "UI";
    case ServiceId::kThermal:
      return "THERmal";
    case ServiceId::kPower:
      return "POWer";
    case ServiceId::kStorage:
      return "STORage";
    case ServiceId::kUsbDevice:
      return "USBDevice";
    case ServiceId::kUsbHost:
      return "USBHost";
    case ServiceId::kScpi:
      return "SCPI";
    case ServiceId::kHomeAssistant:
      return "HOMEassistant";
    case ServiceId::kApplicationExample:
    case ServiceId::kApplicationTest:
    case ServiceId::kApplicationGnssSplitter:
      return "APPLication";
    case ServiceId::kTestAux:
      return "AUXiliary";
    case ServiceId::kTestBig:
      return "BIG";
    case ServiceId::kOssLicences:
      return "OSSlicences";
    case ServiceId::kTestParams:
      return "MANYparams";  // "PARams" would clash with PARameter
  }
  return "?";
}

}  // namespace gte
