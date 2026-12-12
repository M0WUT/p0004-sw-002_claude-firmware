// The SCPI-99 errors the firmware raises (SCPI-99 Vol 1, 21.8), one
// GTE_SCPI_ERROR(name, code, message, when) per line. The SCPI manual
// generator (p0004-sw-003) reads these lines for the manual's SCPI errors
// table; `when` is manual text only and every expansion drops it, so it takes
// no code space.
//
// No include guard: included once per expansion, with GTE_SCPI_ERROR defined
// to suit (scpi.h for the constants, scpi_parser.cc for ScpiErrorText).
// NOLINT(build/header_guard)

// Command errors (-1xx): the message was not understood.
GTE_SCPI_ERROR(kCommandError, -100, "Command error",
               "Not raised by Core. For an Application whose command error "
               "fits none of the more specific codes.")
GTE_SCPI_ERROR(kDataTypeError, -104, "Data type error",
               "A parameter is the wrong kind of value: a number where text is "
               "expected or the other way round, a quoted string where a "
               "number is expected, or a number that is not a valid number.")
GTE_SCPI_ERROR(kParameterNotAllowed, -108, "Parameter not allowed",
               "The command was sent more parameters than it takes, or more "
               "than 8.")
GTE_SCPI_ERROR(kMissingParameter, -109, "Missing parameter",
               "The command was sent fewer parameters than it needs.")
GTE_SCPI_ERROR(kUndefinedHeader, -113, "Undefined header",
               "The command header is not one the instrument knows: misspelt, "
               "or a short form that is not the upper-case letters of the "
               "long form.")
GTE_SCPI_ERROR(kHeaderSuffixOutOfRange, -114, "Header suffix out of range",
               "A numeric suffix in the header (such as a channel number) is "
               "outside the range the command accepts.")

// Execution errors (-2xx): understood, but could not be carried out.
GTE_SCPI_ERROR(kExecutionError, -200, "Execution error",
               "The command could not be carried out, and none of the more "
               "specific codes fits: for example a long operation could not "
               "start because 8 are already pending.")
GTE_SCPI_ERROR(kCommandProtected, -203, "Command protected",
               "A protected (DIAGnostic) command was sent before "
               "DIAGnostic:UNLock.")
GTE_SCPI_ERROR(kSettingsConflict, -221, "Settings conflict",
               "Valid on its own, but not possible in the current state: for "
               "example the hardware it needs is not fitted, the operation is "
               "already running, or a write-only parameter was queried.")
GTE_SCPI_ERROR(kDataOutOfRange, -222, "Data out of range",
               "A number is outside the parameter's range, or a string is "
               "longer than the parameter holds.")
GTE_SCPI_ERROR(kIllegalParameterValue, -224, "Illegal parameter value",
               "A parameter is not one of the values the command accepts: an "
               "unknown Service, Config Parameter or Sensor name, a word that "
               "is not one of the listed choices, or a wrong key.")
GTE_SCPI_ERROR(kDataStale, -230, "Data corrupt or stale",
               "Not raised by Core. A query asked for data that isn't ready "
               "yet, such as a result before the operation that measures it "
               "has finished: it answers at once with no reply. Wait with "
               "*OPC? first.")

// Device-specific errors (-3xx).
GTE_SCPI_ERROR(kQueueOverflow, -350, "Queue overflow",
               "More than 16 errors were queued without being read. The "
               "newest entry is replaced by this one; the oldest are kept.")
GTE_SCPI_ERROR(kInputBufferOverrun, -363, "Input buffer overrun",
               "A line was longer than 255 characters. The whole line is "
               "discarded.")
