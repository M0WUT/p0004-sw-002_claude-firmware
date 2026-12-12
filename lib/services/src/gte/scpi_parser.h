// GTE's layer over the Vrekrer SCPI parser (pinned at d5354a0; issue #6).
// Vrekrer keeps the token table and the command hashes (long/short forms, case,
// numeric suffixes); this class replaces its Execute() to add what IEEE 488.2
// and SCPI-99 need:
//  - message units split on ';' outside quoted strings, with headers resolved
//    relative to the previous one (SCPI-99 6.2.4), or absolute after ':';
//  - parameters split on ',' outside quoted strings;
//  - -113 for any header that is not registered;
//  - a context pointer per command, and flags (e.g. DIAG protection);
//  - query responses joined with ';' and terminated once with LF;
//  - a line that stops part way while a handler waits (*WAI and *OPC?, issue
//    #72): the rest runs on Resume().
// Registration rejects a full table, hash collisions, and a keyword that one
// of another keyword's forms would also match: Vrekrer keeps one table of
// keywords for every command and takes the first that matches, so SYSTem:REMote
// would take TEST:STORage:REMove's short form REM (issue #68).
#pragma once
#include <Print.h>

#include <cstddef>
#include <cstdint>

#include "gte/scpi.h"

#ifndef GTE_SCPI_PARSER_IMPL
#define VREKRER_SCPI_PARSER_NO_IMPL
#endif
#include <Vrekrer_scpi_parser.h>

namespace gte {

class ScpiParser : protected SCPI_Parser {
 public:
  enum class AddResult : uint8_t {
    kOk,
    kFull,
    kCollision,
    kTooLong,
    kShortForm
  };

  class Sink {
   public:
    virtual void Error(int16_t code, const char *info) = 0;
    virtual bool Allowed(uint8_t flags) = 0;  // false: -203
    // After each message unit: true stops the line there, until Resume().
    virtual bool Holding() = 0;

   protected:
    ~Sink() = default;
  };

  static constexpr size_t kMaxHeader = 96;

  AddResult Add(const char *header, ScpiHandler handler, void *context,
                uint8_t flags);
  // Run the message units in `line` (changed in place, and kept by the caller
  // until the line is done). True when the line is done; false when the sink
  // is holding it.
  bool Execute(char *line, Print *out, Sink *sink);
  // Run the rest of a held line. `reply`, if not null, is the held unit's
  // response. True when the line is done; false when it is held again.
  bool Resume(const char *reply, Print *out, Sink *sink);
  // Forget a held line (the session has ended).
  void Abandon() { held_ = false; }
  bool held() const { return held_; }

  size_t count() const { return codes_size_; }
  const char *header(size_t i) const { return headers_[i]; }
  size_t token_count() const { return tokens_size_; }
  const char *token(size_t i) const { return tokens_[i]; }

 private:
  int Find(const char *path);           // registered index, or -1
  int IndexOf(scpi_hash_t code) const;  // the valid entry with this hash, or -1
  void RunUnit(char *unit, Print *out, Sink *sink);
  bool RunFrom(char *unit, Print *out, Sink *sink);

  // The line being run: what's left of it, and its state so far.
  char *next_unit_ = nullptr;
  char prefix_[kMaxHeader + 2] = {};
  bool any_output_ = false;
  bool held_ = false;

  char scratch_[kMaxHeader + 2] = {};
  const char *headers_[SCPI_MAX_COMMANDS] = {};
  ScpiHandler handlers_[SCPI_MAX_COMMANDS] = {};
  void *contexts_[SCPI_MAX_COMMANDS] = {};
  uint8_t flags_[SCPI_MAX_COMMANDS] = {};
};

}  // namespace gte
