// The Files page's part of the JSON API (issues #26, #49): the Volumes, their
// files (read only), and Format. PC Access is a Config Parameter (/api/config).
#include <cstdio>
#include <cstring>

#include "gte/storage_service.h"
#include "gte/web_service.h"

namespace gte {

namespace {

constexpr const char *kIds[kVolumeCount] = {"sd", "usb"};
constexpr const char *kPcAccessIds[kVolumeCount] = {"sdPcAccess",
                                                    "usbPcAccess"};
constexpr size_t kPathBytes = 320;  // as Volume's
// The most one directory entry takes: 255 characters, each escaped.
constexpr size_t kEntryBytes = 6 * 255 + 80;
static_assert(kEntryBytes < WebCall::kPieceBytes, "a piece holds an entry");

const char *FormatText(FormatResult r) {
  switch (r) {
    case FormatResult::kNone:
      return "idle";
    case FormatResult::kRunning:
      return "running";
    case FormatResult::kOk:
      return "ok";
    case FormatResult::kFailed:
      return "failed";
  }
  return "?";
}

const char *StateText(VolumeState s) {
  switch (s) {
    case VolumeState::kAbsent:
      return "absent";
    case VolumeState::kMounting:
      return "mounting";
    case VolumeState::kGte:
      return "gte";
    case VolumeState::kPc:
      return "pc";
    case VolumeState::kReleasing:
      return "releasing";
    case VolumeState::kFormatting:
      return "formatting";
    case VolumeState::kUnusable:
      return "unusable";
  }
  return "?";
}

// The index of the Volume named, or an error reply and -1.
int VolumeOf(WebCall *call) {
  char text[8];
  const bool given = call->is_post()
                         ? call->Field("volume", text, sizeof(text))
                         : call->Query("volume", text, sizeof(text));
  for (size_t i = 0; given && i < kVolumeCount; i++)
    if (!strcmp(text, kIds[i])) return static_cast<int>(i);
  call->Error(given ? 404 : 400, "volume: sd or usb");
  return -1;
}

void FileFailed(WebCall *call, const Volume &v, FileError e) {
  char why[96];
  switch (e) {
    case FileError::kAbsent:
      snprintf(why, sizeof(why), "The %s is not fitted", v.label());
      call->Error(409, why);
      return;
    case FileError::kPcAccess:
      snprintf(why, sizeof(why),
               "The %s isn't available while it is passed through to the PC",
               v.label());
      call->Error(409, why);
      return;
    case FileError::kFormatting:
      snprintf(why, sizeof(why), "The %s is being formatted", v.label());
      call->Error(409, why);
      return;
    case FileError::kUnusable:
      snprintf(why, sizeof(why), "The %s is unusable: %s", v.label(),
               v.reason());
      call->Error(409, why);
      return;
    case FileError::kNotFound:
      call->Error(404, "Not found");
      return;
    case FileError::kBadName:
    case FileError::kNameTooLong:
    case FileError::kRefused:
      call->Error(400, FileErrorText(e));
      return;
    case FileError::kBusy:
    case FileError::kTooManyOpen:
      call->Error(503, FileErrorText(e));
      return;
    default:
      call->Error(500, FileErrorText(e));
  }
}

// The path asked for, without a leading "/"; false (and an error reply) if it
// is missing, too long, or climbs out of the Volume.
bool PathOf(WebCall *call, bool root_allowed, char *path, size_t size) {
  char text[kPathBytes + 1];
  if (!call->Query("path", text, sizeof(text))) {
    call->Error(400, "path: a path on the Volume");
    return false;
  }
  const char *p = text + strspn(text, "/");
  bool bad = strpbrk(p, "\\:*?\"<>|") != nullptr || (!*p && !root_allowed);
  for (const char *part = p; *part;) {
    const size_t n = strcspn(part, "/");
    if ((n == 1 && part[0] == '.') ||
        (n == 2 && part[0] == '.' && part[1] == '.'))
      bad = true;
    part += n;
    if (*part) part++;
  }
  if (bad) {
    call->Error(400, "Bad path");
    return false;
  }
  snprintf(path, size, "%s", p);
  return true;
}

void GetVolumes(WebCall *call) {
  JsonWriter *w = call->BeginJson();
  w->Open('{');
  w->Member("service", static_cast<int64_t>(ServiceId::kStorage));
  w->Key("volumes");
  w->Open('[');
  for (size_t i = 0; i < kVolumeCount; i++) {
    const Volume &v = storage_service().volume(i);
    w->Open('{');
    w->Member("id", kIds[i]);
    w->Member("label", v.label());
    w->Member("state", StateText(v.state()));
    w->Member("reason", v.state() == VolumeState::kUnusable ? v.reason() : "");
    w->Member("pcAccess", v.pc_access());
    w->Member("pcAccessId", kPcAccessIds[i]);
    w->Member("bytesUsed", static_cast<int64_t>(v.bytes_used()));
    w->Member("bytesTotal", static_cast<int64_t>(v.bytes_total()));
    const bool logging = storage_service().log_files().IsDestination(i);
    w->Member("logging", logging);
    w->Member("canFormat", v.CanFormat() && !logging);
    w->Member("format", FormatText(v.format_result()));
    w->Member("formatPercent", static_cast<int64_t>(v.format_percent()));
    w->Close('}');
  }
  w->Close(']');
  w->Close('}');
  call->FinishJson();
}

// GET /api/files. cursor: 0 = the Volume, 1 = entries already sent.
struct Listing {
  JsonWriter *w;
  int32_t skip;
  bool full;
};

bool AddEntry(void *context, const DirectoryEntry &e) {
  Listing *l = static_cast<Listing *>(context);
  if (l->skip > 0) {
    l->skip--;
    return true;
  }
  if (l->w->space() < kEntryBytes) {
    l->full = true;
    return false;
  }
  l->w->Open('{');
  l->w->Member("name", e.name);
  l->w->Member("directory", e.directory);
  l->w->Member("size", static_cast<int64_t>(e.size));
  l->w->Close('}');
  l->skip--;  // counts what was added, below 0
  return true;
}

WebPiece FilesPiece(WebCall *call, JsonWriter *w) {
  char path[kPathBytes + 1];
  if (!call->Query("path", path, sizeof(path))) return WebPiece::kFailed;
  if (call->cursor[1] == 0) {
    w->Open('{');
    w->Key("entries");
    w->Open('[');
  }
  Listing l{w, call->cursor[1], false};
  const FileError e = storage_service()
                          .volume(static_cast<size_t>(call->cursor[0]))
                          .List(path + strspn(path, "/"), AddEntry, &l);
  if (e != FileError::kOk) return WebPiece::kFailed;
  if (l.full) {
    call->cursor[1] += -l.skip;
    return WebPiece::kMore;
  }
  w->Close(']');
  w->Close('}');
  return WebPiece::kDone;
}

void GetFiles(WebCall *call) {
  const int i = VolumeOf(call);
  char path[kPathBytes + 1];
  if (i < 0 || !PathOf(call, true, path, sizeof(path))) return;
  Volume &v = storage_service().volume(static_cast<size_t>(i));
  // Errors before the reply starts, while they can still be told.
  const FileError e = v.List(
      path, [](void *, const DirectoryEntry &) { return false; }, nullptr);
  if (e != FileError::kOk) {
    FileFailed(call, v, e);
    return;
  }
  call->cursor[0] = i;
  call->StreamJson(FilesPiece);
}

// GET /api/file. cursor: 0 = the Volume.
WebPiece FilePiece(WebCall *call, JsonWriter *out) {
  size_t got = 0;
  const FileError e = storage_service()
                          .volume(static_cast<size_t>(call->cursor[0]))
                          .Read(call->file, out->end(), out->space(), &got);
  if (e != FileError::kOk || !got) return WebPiece::kFailed;
  out->Advance(got);
  return WebPiece::kMore;
}

void FileEnd(WebCall *call) {
  storage_service()
      .volume(static_cast<size_t>(call->cursor[0]))
      .Close(call->file);
}

void GetFile(WebCall *call) {
  const int i = VolumeOf(call);
  char path[kPathBytes + 1];
  if (i < 0 || !PathOf(call, false, path, sizeof(path))) return;
  Volume &v = storage_service().volume(static_cast<size_t>(i));
  FileError e = v.Open(path, FileMode::kRead, &call->file);
  if (e != FileError::kOk) {
    FileFailed(call, v, e);
    return;
  }
  uint64_t size = 0;
  e = v.Size(call->file, &size);
  if (e != FileError::kOk) {
    v.Close(call->file);
    FileFailed(call, v, e);
    return;
  }
  const char *slash = strrchr(path, '/');
  call->cursor[0] = i;
  call->StreamFile(FilePiece, size, slash ? slash + 1 : path, FileEnd);
}

void PostFormat(WebCall *call) {
  const int i = VolumeOf(call);
  if (i < 0) return;
  char confirm[8];
  if (!call->Field("confirm", confirm, sizeof(confirm)) ||
      strcmp(confirm, "ERASE")) {
    call->Error(400, "confirm: must be \"ERASE\"");
    return;
  }
  char why[96] = "";
  if (storage_service().StartFormat(static_cast<size_t>(i), why, sizeof(why)))
    call->Ok();
  else
    call->Error(409, why);
}

}  // namespace

void RegisterWebStorageApi(WebRegistry *r) {
  r->Get("/api/volumes", GetVolumes, kWebProtected | kWebPolled);
  r->Get("/api/files", GetFiles, kWebProtected);
  r->Get("/api/file", GetFile, kWebProtected);
  r->Post("/api/format", PostFormat, kWebProtected);
}

}  // namespace gte
