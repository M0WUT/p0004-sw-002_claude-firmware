// Minimal Applications for the hardware suite (never shipped), which accept
// only some Boards (issue #36). TEST_NEEDS_IO_BOARD and
// TEST_NEEDS_INSTRUMENT_BOARD choose which list isn't empty; see
// platformio.ini. With neither, it needs no Board: the minimal Application
// (issue #99), as an Instrument ships.
#include "gte/application_service.h"
#include "gte/gte.h"

namespace {

#ifdef TEST_NEEDS_IO_BOARD
constexpr gte::AcceptedIoBoard kIoBoards[] = {
    {gte::IoBoardModel::kP0004Pcb002, 1, {1, 0}}};
#endif
#ifdef TEST_NEEDS_INSTRUMENT_BOARD
// Model 65535 is for tests: no Instrument may use it.
constexpr gte::AcceptedInstrumentBoard kInstrumentBoards[] = {
    {0xFFFF, "Test Board"}};
#endif

class BoardsApp : public gte::ApplicationService {
 public:
  BoardsApp() : ApplicationService(gte::ServiceId::kApplicationTest) {}
  const char *DisplayName() const override { return "Test Application"; }
  const char *instrument_name() const override { return GTE_INSTRUMENT; }

#ifdef TEST_NEEDS_IO_BOARD
  gte::IoBoardList AcceptedIoBoards() const override { return {kIoBoards, 1}; }
#endif
#ifdef TEST_NEEDS_INSTRUMENT_BOARD
  gte::InstrumentBoardList AcceptedInstrumentBoards() const override {
    return {kInstrumentBoards, 1};
  }
#endif

 protected:
  void Initialise() override {}
};

BoardsApp g_app;

}  // namespace

gte::ApplicationService *GteApplication() { return &g_app; }
