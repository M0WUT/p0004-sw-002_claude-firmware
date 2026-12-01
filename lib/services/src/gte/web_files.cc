// Core's pages, gzipped from web/ by scripts/web_files.py.
#include "generated/web_core_files.h"
#include "gte/web_service.h"

namespace gte {

WebFileList CoreWebFiles() {
  return {kWebCoreFiles, sizeof(kWebCoreFiles) / sizeof(kWebCoreFiles[0])};
}

}  // namespace gte
