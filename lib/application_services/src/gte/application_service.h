// Base class for an Instrument's Application Service.
#pragma once
#include <cstddef>

#include "gte/application_page.h"
#include "gte/base_service.h"
#include "gte/board_helper.h"
#include "gte/status.h"
#include "gte/web.h"

namespace gte {

class ApplicationService : public BaseService {
 public:
  using BaseService::BaseService;

  // The Instrument's name and version: the USB Product string and *IDN?'s
  // second and fourth fields (issues #15, #38).
  virtual const char *instrument_name() const = 0;
  virtual const char *instrument_version() const = 0;

  // The Boards this Application accepts (issue #36). Empty, the default: it
  // needs none, and any that is fitted is used as normal. Otherwise a Board
  // that matches an entry must be fitted, or startup is a Fatal Error.
  virtual IoBoardList AcceptedIoBoards() const { return {}; }
  virtual InstrumentBoardList AcceptedInstrumentBoards() const { return {}; }

  // Called at startup, if an Instrument Board is fitted, after Core has checked
  // its model against the Application's list and every Service has initialised
  // (issues #36, #45). Override to add Instrument-specific checks; false is a
  // Fatal Error.
  virtual bool ValidateInstrumentBoard() { return true; }

  // The Application's own LCD pages, first in the carousel in the order added
  // (issue #50). None is fine: the carousel then starts at the first Service
  // page. Called once, after every Service is initialised.
  virtual void DeclarePages(PageList *pages) { (void)pages; }

  // Add a row to the OSS_LICENCES Service for each open source library the
  // Application links that Core doesn't (issue #55), with StaticText:
  // id, "<name> <version>", "<SPDX id> (https://spdx.org/licenses/<id>.html)".
  virtual void Acknowledge(StatusList *list) { (void)list; }

  // A Volume was dropped from Application Logging (removed, full or failing).
  // `running` is false if it was the last, so Application Logging is off.
  void ApplicationLoggingVolumeLost(const char *volume, bool running) {
    Lock();
    OnApplicationLoggingVolumeLost(volume, running);
    Unlock();
  }

  // The Application's own web page and its files (issue #35), from its
  // generated/web_app_files.h (scripts/web_files.py). With no file at "/", the
  // browser is sent to /config.
  virtual WebFileList WebFiles() { return {}; }
  // Its own web endpoints, under /api/app/. kWebProtected ones need a login.
  virtual void RegisterWebEndpoints(WebRegistry *registry) { (void)registry; }

  // *RST: return to a safe remote state (issue #15). Runs under this
  // Service's lock, from the SCPI task.
  void RemoteReset() {
    Lock();
    OnRemoteReset();
    Unlock();
  }

 protected:
  virtual void OnRemoteReset() {}
  // Runs in the STORAGE Service's task.
  virtual void OnApplicationLoggingVolumeLost(const char *volume,
                                              bool running) {
    (void)volume;
    (void)running;
  }
};

}  // namespace gte
