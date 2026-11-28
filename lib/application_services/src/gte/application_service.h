// Base class for an Instrument's Application Service.
#pragma once
#include <cstddef>

#include "gte/application_page.h"
#include "gte/base_service.h"

namespace gte {

class ApplicationService : public BaseService {
 public:
  using BaseService::BaseService;

  // Called at startup after Core has checked the Instrument Board's model
  // against the Application's list (issue #36). Override to add
  // Instrument-specific checks; false is a Fatal Error.
  virtual bool ValidateInstrumentBoard() { return true; }

  // The Application's own LCD pages, first in the carousel in the order added
  // (issue #50). None is fine: the carousel then starts at the first Service
  // page. Called once, after every Service is initialised.
  virtual void DeclarePages(PageList *pages) { (void)pages; }
};

}  // namespace gte
