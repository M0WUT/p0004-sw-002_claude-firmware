// Error Codes for the Helpers (1-99) and the CORE Service (101-199).
#pragma once
#include "gte/error_code.h"

namespace gte::errors {

// Helpers (1-99)
GTE_ERROR_CODE(kI2cReadFailed, 1, kFatal, "I2C read failed");
GTE_ERROR_CODE(kI2cWriteFailed, 2, kFatal, "I2C write failed");
GTE_ERROR_CODE(kEepromNotDetected, 10, kFatal, "Config EEPROM not detected");
GTE_ERROR_CODE(kEepromFull, 20, kFatal, "Config EEPROM full");
GTE_ERROR_CODE(kConfigMigrationMissing, 21, kFatal,
               "No config migration (hold Soft Keys 1+4 for 5 s at power-on to "
               "Factory Reset)");
GTE_ERROR_CODE(kBoardIdentityInvalid, 30, kFatal, "Board Identity invalid");
GTE_ERROR_CODE(kIoBoardUnknown, 31, kFatal,
               "IO Board not known to this firmware");
GTE_ERROR_CODE(kIoBoardNotAccepted, 32, kFatal, "IO Board not accepted");
GTE_ERROR_CODE(kInstrumentBoardNotAccepted, 33, kFatal,
               "Instrument Board not accepted");
GTE_ERROR_CODE(kIoExpanderWrongId, 34, kFatal, "IO Expander ID wrong");
GTE_ERROR_CODE(kIoExpanderProtocol, 35, kFatal,
               "IO Expander protocol version wrong");
GTE_ERROR_CODE(kTooManyConfigParams, 40, kFatal, "Too many Config Parameters");

// CORE Service
GTE_ERROR_CODE(kTooManyWarnings, 101, kFatal, "More than 8 Warnings active");
GTE_ERROR_CODE(kStackOverflow, 102, kFatal, "Task stack overflow");
GTE_ERROR_CODE(kOutOfMemory, 103, kFatal, "Out of memory");
GTE_ERROR_CODE(kInstrumentBoardRejected, 104, kFatal,
               "Instrument Board rejected by the Application");
GTE_ERROR_CODE(kRecoveredWatchdog, 105, kWarning,
               "Recovered from a watchdog reset");
GTE_ERROR_CODE(kDiagTestWarning, 106, kWarning,
               "Engineering test Warning (DIAG:WARNing)");
GTE_ERROR_CODE(kDiagTestFatal, 107, kFatal,
               "Engineering test Fatal Error (DIAG:FATal)");
GTE_ERROR_CODE(kOperationNoTeardown, 108, kFatal,
               "Pending Operation begun with no teardown");
GTE_ERROR_CODE(kUpdateRolledBack, 109, kWarning,
               "Update failed its Trial and was rolled back");
static_assert(CodeBelongsTo(kTooManyWarnings.code, ServiceId::kCore),
              "CORE codes are 101-199");

}  // namespace gte::errors
